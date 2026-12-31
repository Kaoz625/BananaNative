# The rewriter's engine-wide function patches: fixes of middleware code (Unity, Unreal, ...) that hold for every game shipping that engine code, matched by function
# (dm/tools/nso_match.py) in every game's module of the named kind, whatever the profile and with no build ID. dm/tools/patch_nso.py applies them as it does
# sdk_patches.py's MATCH_CUTS: to a module whose build has no CUTS, with a plain line (no red) where nothing matches, as most games ship other engines. A game's own
# patches.py holds what only that game needs; sdk_patches.py holds Nintendo's SDK. Each rule names the engine versions it was checked on.

# KIDS read-ahead adapted from seedds and Rob Young, nxnative 678b7ebe1.
# Copyright (c) 2026 nxnative contributors (MIT, see LICENSE).
_ktgl_read_ahead_reserve = 0x1000000  # up to 16 MiB (capped at heap total / 3) left free for texture upload buffers

def _locate_ktgl_kids_read_ahead(module):
    """Locate KIDS resource scheduler's async read-ahead buffer allocation structurally."""
    from nso_match import MatchError, _signed, locator_searches
    ws = module.text
    fn_of, _ = locator_searches(module)
    hits = []
    seen_fns = set()

    for idx_abs, w in enumerate(ws):
        # Bit-26+ flag test guarding async read-ahead: `lsr wD, wN, #0x1a` or `tst wN, #0xfc000000`.
        if (w & 0xfffffc00) != 0x531a7c00 and (w & 0xfffffc1f) != 0x7206141f:
            continue
        bounds = fn_of(idx_abs * 4)
        if bounds is None:
            continue
        fn_s, fn_e = bounds
        if fn_s in seen_fns:
            continue
        fws = ws[fn_s // 4:fn_e // 4]
        i0 = idx_abs - fn_s // 4
        if i0 + 18 >= len(fws):
            continue

        # Must branch out on flag != 0 within 4 instructions (`cbnz wD` or `tbnz wD, #0`).
        branch_k = None
        for k in range(i0 + 1, min(len(fws), i0 + 5)):
            uk = fws[k]
            if (uk & 0xff000000) == 0x35000000 or (uk & 0xfff80000) == 0x37000000:
                branch_k = k
                break
        if branch_k is None:
            continue

        # Adjacent 4-byte atomic fields on the scheduler object: in-flight count (+off) and limit (+off+4).
        adds = []
        for k in range(branch_k + 1, min(len(fws), branch_k + 15)):
            uk = fws[k]
            if (uk & 0xffc00000) == 0x91000000:
                rd, rn, imm = uk & 31, (uk >> 5) & 31, (uk >> 10) & 0xfff
                if rd != 31 and rn != 31 and imm >= 0x40:
                    adds.append((k, rd, rn, imm))
        pair = None
        for a_i, (ka, ra, base_a, off_a) in enumerate(adds):
            for kb, rb, base_b, off_b in adds[a_i + 1:]:
                if base_a == base_b and off_b == off_a + 4 and ra != rb:
                    pair = (ka, ra, kb, rb)
                    break
            if pair:
                break
        if pair is None:
            continue
        ka, r_cnt, kb, r_lim = pair

        # Atomic increment of [r_cnt] and atomic load of [r_lim] (LL/SC on Switch 1, LSE on Switch 2).
        seg_atom = fws[ka + 1:min(len(fws), kb + 14)]
        has_inc_llsc = (
            any((u & 0xffffffe0) == (0x885ffc00 | (r_cnt << 5)) for u in seg_atom)
            and any((u & 0xffe0ffe0) == (0x8800fc00 | (r_cnt << 5)) for u in seg_atom)
        )
        has_inc_lse = any((u & 0xffe0ffe0) == (0xb8e00000 | (r_cnt << 5)) for u in seg_atom)
        has_lim_llsc = any((u & 0xffffffe0) == (0x885ffc00 | (r_lim << 5)) for u in seg_atom)
        has_lim_lse = any((u & 0xffe0ffe0) == (0x88e0fc00 | (r_lim << 5)) for u in seg_atom)
        if not ((has_inc_llsc or has_inc_lse) and (has_lim_llsc or has_lim_lse)):
            continue

        # Limit comparison `cmp w*, w*` + `b.gt` / `b.le`.
        cmp_k = None
        for k in range(kb + 1, min(len(fws) - 1, kb + 16)):
            u = fws[k]
            if (u & 0xffe0fc1f) == 0x6b00001f and (fws[k + 1] & 0xff00001f) in (0x5400000c, 0x5400000d):
                cmp_k = k
                break
        if cmp_k is None:
            continue

        # Read-ahead buffer allocation: `ldr xV, [x0]` ... `ldr xF, [xV, #0x30]` ... `blr xF; cbz x0, dec_tgt`.
        alloc_k = alloc_reg = dec_idx = None
        for k in range(cmp_k + 2, min(len(fws) - 2, cmp_k + 32)):
            uk = fws[k]
            if (uk & 0xfffffc00) != 0xf9401800:
                continue
            r_fn, r_vt = uk & 31, (uk >> 5) & 31
            if r_fn in (0, 1, 2, 31):
                continue
            if not any(fws[j] == (0xf9400000 | r_vt) for j in range(max(cmp_k + 2, k - 8), k)):
                continue
            for b_k in range(k + 1, min(len(fws) - 1, k + 3)):
                if fws[b_k] == (0xd63f0000 | (r_fn << 5)):
                    w_cbz = fws[b_k + 1]
                    if (w_cbz & 0xff00001f) == 0xb4000000:
                        tgt = b_k + 1 + _signed((w_cbz >> 5) & 0x7ffff, 19)
                        if 0 <= tgt < len(fws):
                            alloc_k, alloc_reg, dec_idx = b_k, r_fn, tgt
                    break
            if alloc_k is not None:
                break
        if alloc_k is None or alloc_reg is None or dec_idx is None:
            continue

        # Failure path at dec_idx atomically decrements [r_cnt] before taking the direct-read fallback.
        dec_seg = fws[dec_idx:min(len(fws), dec_idx + 8)]
        has_dec_llsc = (
            any((u & 0xffffffe0) == (0x885ffc00 | (r_cnt << 5)) for u in dec_seg)
            and any((u & 0xfffffc00) == 0x51000400 for u in dec_seg)
        )
        has_dec_lse = any((u & 0xffe0ffe0) == (0xb8e00000 | (r_cnt << 5)) for u in dec_seg)
        if not (has_dec_llsc or has_dec_lse):
            continue

        seen_fns.add(fn_s)
        hits.append((fn_s, {'call_off': alloc_k * 4, 'alloc_reg': alloc_reg}))

    if len(hits) != 1:
        raise MatchError(f'expected 1 KIDS read-ahead buffer allocation, found {len(hits)}')
    return hits[0]


# Koei Tecmo's KIDS resource scheduler reads compressed files ahead into a KTGL heap
# with no file-count cap in titles like Age of Calamity (limit = 2^31 - 1). On fast
# host storage, read-ahead fills a shared graphics heap faster than KIDSTaskScheduler
# workers unpack textures, leaving no room for KTGL's temporary upload buffers; texture
# creation then fails without re-queuing and BackReadThread waits forever (#4663).
# Query the KTGL allocator's read-only GetTotalSize (+0x28) and GetMaxAllocatableSize
# (+0x10) before allocating and return NULL (taking KIDS's built-in direct-read path)
# when less than min(16 MiB, total / 3) contiguous room would remain.
def ktgl_kids_read_ahead_reserve(ctx):
    import struct
    import nso_asm
    f = ctx.found
    alloc_reg = f['alloc_reg']
    call = ctx.base + f['call_off']
    orig_blr = 0xd63f0000 | (alloc_reg << 5)
    ctx.site(call, struct.pack('<I', orig_blr).hex())

    here, emit = ctx.here, ctx.emit
    start = here()
    for w in (
        0xa9bc7bfd,                           # stp x29, x30, [sp, #-0x40]!
        0x910003fd,                           # mov x29, sp
        0xa90107e0,                           # stp x0, x1, [sp, #0x10]      heap, size
        0xa90203e2 | (alloc_reg << 10),       # stp x2, xAlloc, [sp, #0x20]  &param, Allocate
        0xf9400008,                           # ldr x8, [x0]                 vtable
        0xf9401508,                           # ldr x8, [x8, #0x28]          heap->GetTotalSize
        0xd63f0100,                           # blr x8
        0xb4000000 | (17 << 5),               # cbz x0, do_alloc (+17)       unbounded/0 total: skip check
        0x52800069,                           # mov w9, #3
        0x9ac90809,                           # udiv x9, x0, x9              total / 3
        0xd2a0000a | ((_ktgl_read_ahead_reserve >> 16) << 5),  # movz x10, #0x100, lsl #16 (16 MiB)
        0xeb0a013f,                           # cmp x9, x10
        0x9a898149,                           # csel x9, x10, x9, hi         reserve = min(total / 3, 16 MiB)
        0xf9400fea,                           # ldr x10, [sp, #0x18]         size
        0xab09014a,                           # adds x10, x10, x9            need = size + reserve
        0x54000002 | (14 << 5),               # b.cs ret_null (+14)          overflow -> no room
        0xf9001bea,                           # str x10, [sp, #0x30]         save need
        0xf9400be0,                           # ldr x0, [sp, #0x10]          heap
        0xf9400008,                           # ldr x8, [x0]                 vtable
        0xf9400908,                           # ldr x8, [x8, #0x10]          heap->GetMaxAllocatableSize
        0xd63f0100,                           # blr x8
        0xf9401be9,                           # ldr x9, [sp, #0x30]          need
        0xeb09001f,                           # cmp x0, x9
        0x54000003 | (6 << 5),                # b.lo ret_null (+6)           max_free < size + reserve
        # do_alloc:
        0xa94107e0,                           # ldp x0, x1, [sp, #0x10]      heap, size
        0xa94223e2,                           # ldp x2, x8, [sp, #0x20]      &param, Allocate
        0xd63f0100,                           # blr x8
        0xa8c47bfd,                           # ldp x29, x30, [sp], #0x40
        0xd65f03c0,                           # ret
        # ret_null:
        0xaa1f03e0,                           # mov x0, xzr
        0xa8c47bfd,                           # ldp x29, x30, [sp], #0x40
        0xd65f03c0,                           # ret
    ):
        emit(w)
    ctx.put(call, [nso_asm.BL(call, start)],
            f'KIDS read-ahead: leave up to {_ktgl_read_ahead_reserve >> 20} MiB (total / 3) contiguous room in heap')


MATCH_CUTS = {'main': [
    # Unity 2018's ThreadedStreamBuffer, the ring buffer every Unity worker thread is fed through (UnityGfxDeviceWorker, BatchDeleteObjects, ...), wakes a sleeping side with a Dekker
    # handshake on two words. The reader that finds nothing to read sets its "reader sleeping" flag (+0x118) with a store-release and loads the write position (+0x80) again before
    # sleeping on its semaphore; a writer stores the write position with a store-release and then checks that flag. The mirror pair: a writer short of space sets "writer sleeping"
    # (+0xd8) and loads the read position (+0x40) again, and the reader stores the read position and checks that flag. The second access of each side is a plain ldr, and AArch64
    # lets a plain load complete before an earlier store-release is visible (store → load order needs a load-acquire or a barrier), so both sides can read the old value and neither
    # wakes the other. The Switch's Cortex-A57 did not show it; on Apple cores it happened within seconds in 3 of 5 Mac runs of FINAL FANTASY CRYSTAL CHRONICLES Remastered Edition:
    # the main thread posts a command to UnityGfxDeviceWorker and waits on that command's semaphore while the worker sleeps on its own with the command in the buffer, every other
    # thread then waits on the main thread and the game never presents a frame. Each of those plain loads becomes a load-acquire (ldar), which a store-release before it orders after
    # the store: 14 of 14 runs booted and kept presenting (the game's note). The cause is in the engine's code, which the rewriter changes deliberately.
    # Checked 2026-11-09: FINAL FANTASY CRYSTAL CHRONICLES Remastered Edition 1.0.3 (Unity 2018.4.2f1, the registered cuts until then; rewritten byte-identical) and 1.0.0 (the
    # same eight sites 0x25380 earlier, which no cut covered), and Raging Loop 1.0.0 (Unity 2018.3.10f1): the same four functions, instruction for instruction; the fourth calls a log
    # helper of another body in the other two builds, hence its three fingerprints.
    # Checked 2026-11-20: Untitled Goose Game 1.1.2 (Unity 2018.4.1f1): the first three functions match at main+0x182ed20, +0x182f310 and +0x182f650. The fourth
    # (main+0x182fa50) calls a different log helper and keeps the stlr w25 to +0xd8 and the ldr of +0x40 at +0x168. Unity 2017.4 (Cuphead, AI: THE SOMNIUM FILES) has other code there, not reviewed.
    {'name': 'Unity 2018 ThreadedStreamBuffer: load-acquires after its store-releases', 'functions': [
        # the reader going to sleep (FINAL FANTASY CRYSTAL CHRONICLES 1.0.3 main+0x1e67930)
        {'size': 528, 'fingerprints': ['6b48e9a19281a61d041d534127efd9514bcfd37c971463d342ed1ffe3bde0630'], 'cuts': [
            (0x120, '080140b9', '08fddf88', 'stream reader going to sleep: ldr w8,[x8] → ldar (write position after the store-release of "reader sleeping")')]},
        # the reader (main+0x1e67f20)
        {'size': 824, 'fingerprints': ['ee4b0475ad2c62eb78283eaac6b27c094b08fe8542f906fe02ad25c68944204b'], 'cuts': [
            (0x13c, '080140b9', '08fddf88', 'stream reader: ldr w8,[x8] → ldar ("writer sleeping" after the store-release of the read position)'),
            (0x234, '080140b9', '08fddf88', 'stream reader: ldr w8,[x8] → ldar ("writer sleeping" after the store-release of the read position)'),
            (0x2b8, '080140b9', '08fddf88', 'stream reader: ldr w8,[x8] → ldar ("writer sleeping" after the store-release of the read position)')]},
        # the writer (main+0x1e68260)
        {'size': 828, 'fingerprints': ['e2c1c6cb95191a9a2a7694e03f0f6304a9b54058d92795c5a25b3e56d7da0a2e'], 'cuts': [
            (0x148, '080140b9', '08fddf88', 'stream writer: ldr w8,[x8] → ldar ("reader sleeping" after the store-release of the write position)'),
            (0x238, '080140b9', '08fddf88', 'stream writer: ldr w8,[x8] → ldar ("reader sleeping" after the store-release of the write position)'),
            (0x2bc, '080140b9', '08fddf88', 'stream writer: ldr w8,[x8] → ldar ("reader sleeping" after the store-release of the write position)')]},
        # the writer going to sleep (main+0x1e68660; Raging Loop's and FINAL FANTASY CRYSTAL CHRONICLES 1.0.0's call a log helper of another body)
        {'size': 576, 'fingerprints': ['aa8a3dc16b30ea6c510161b632162019a41a95b81a71ccf909d439a08691b1b6', '57a283d159be07dc3178d4158ddecd7c4ebb34e6631a7965111c38c02724b2f2',
                                     'eb41f41ceeffc7e1428740e81625bc7b8aa12aa6823cf1fd4152e50e752e2d4f',
                                     '1ef244e58a3747e8662a00de83267f6eb3add6bdc8bb0f93639f08eada3e74bb'], 'cuts': [
            (0x168, '290140b9', '29fddf88', 'stream writer going to sleep: ldr w9,[x9] → ldar (read position after the store-release of "writer sleeping")')]},
    ]},
]}
