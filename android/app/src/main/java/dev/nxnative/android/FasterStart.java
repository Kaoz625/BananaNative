package dev.nxnative.android;

import android.content.Context;
import android.widget.LinearLayout;

import java.io.File;
import java.io.IOException;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

/**
 * Faster starts: whether a .nup game's large files stay unpacked between starts (Unpacked, DM_NUP_KEEP). One switch for all games in Settings &#8250; Storage, one on each
 * game's page and in its setup, which wins (Prefs.fasterStart). Each shows the most space the files can take (after Prepare, or once the game has opened them all), read from the .nup itself (Nup.largeFiles). Off deletes the
 * unpacked files once the player agrees; the game then unpacks into a temporary file at every start, which goes when it ends. Only .nup games have such files: no
 * row for the others.
 */
final class FasterStart {
    private FasterStart() {}

    private static final long MIN = 64L << 20;   // DM_NUP_DISK_MB's default
    private static final long RESERVE = 4L << 30;   // what the host leaves free (nup_image.h NUP_KEEP_FREE)
    private static final Map<String, Long> sizes = new HashMap<>();   // the game's file and the ones beside it with their identities, and the title ID -> bytes

    /** The space a game's large files take unpacked, 0 when it has none or cannot be read. Reads the .nup: off the main thread */
    static long size(File game, String titleId) {
        if (!Nup.isNup(game)) return 0;
        try {
            String key = Nup.largeFilesKey(game) + "|" + titleId;
            synchronized (sizes) { Long v = sizes.get(key); if (v != null) return v; }
            long n = Nup.largeFiles(game, Profile.program(titleId), MIN);
            synchronized (sizes) { sizes.put(key, n); }
            return n;
        } catch (IOException | RuntimeException e) {
            return 0;   // the game's own checks say why
        }
    }

    /** The program a card plays: its Switch 2 Edition's title ID with the switch on, else its own */
    private static String playedId(Context c, Game g) {
        return Edition.on(c, g.titleId) && Edition.offered(g) ? Edition.program1(new File(g.gameDir)) : g.titleId;
    }

    /** The line under the switch */
    private static String text(boolean on, long size) { return Tx.s(on ? R.string.faster_on : R.string.faster_off, StorageScan.bytes(size)); }

    /** What is missing for size bytes to stay unpacked, of which held are there already; null when they fit */
    private static String room(Context c, long size, long held) {
        File d = Unpacked.root(c);
        while (d != null && !d.isDirectory()) d = d.getParentFile();
        long more = d == null || size <= held ? 0 : size - held + RESERVE - d.getUsableSpace();
        return more > 0 ? Tx.s(R.string.faster_room, StorageScan.bytes(more)) : null;
    }

    /** The unpacked files there are now: one game's, or with titleId null those of every game without a choice of its own */
    private static List<StorageScan.Item> held(StorageScan.Roots r, Context c, String titleId) {
        List<StorageScan.Item> out = new ArrayList<>();
        for (StorageScan.Item it : StorageScan.unpackedIn(r, Unpacked.root(c))) {
            String id = it.file.getName();
            if (titleId != null ? id.equalsIgnoreCase(titleId) : !Prefs.ownFasterStart(c, id)) out.add(it);
        }
        return out;
    }

    /** The game's page: its switch, in a card of its own once the size is read */
    static void gameRow(MainActivity a, LinearLayout content, Game g) {
        if (!Nup.isNup(new File(g.gameDir))) return;
        LinearLayout card = Ui.add(content, Ui.listCard(a), 12);
        card.setVisibility(android.view.View.GONE);
        fill(a, card, g);
    }

    /** Settings &#8250; Storage: the switch for all games */
    static void globalRow(MainActivity a, LinearLayout holder) { fill(a, holder, null); }

    /** Reads the sizes, then puts the row in place; g null: all games */
    private static void fill(MainActivity a, LinearLayout card, Game g) {
        StorageScan.Roots r = StorageUi.roots(a, Game.load(a));
        new Thread(() -> {
            String id = g == null ? null : playedId(a, g);
            long size = 0;
            if (g != null) size = size(new File(g.gameDir), id);
            else for (Game x : Game.load(a)) {
                String p = playedId(a, x);
                if (!Prefs.ownFasterStart(a, p)) size += size(new File(x.gameDir), p);
            }
            List<StorageScan.Item> held = held(r, a, id);
            long total = size;
            boolean on = g == null ? Prefs.fasterStart(a) : Prefs.fasterStart(a, id);
            String room = on ? room(a, total, StorageScan.total(held)) : null;
            a.runOnUiThread(() -> {
                if (a.isFinishing() || a.isDestroyed()) return;
                card.removeAllViews();
                if (g != null && total == 0) return;
                Ui.Setting s = new Ui.Setting(a, "\u26A1", Tx.s(R.string.faster_title), null);
                boolean[] own = {false};   // the switch is put back until the change is made (a question may be answered with Cancel)
                s.toggle(a, on, (b, x) -> {
                    if (own[0]) return;
                    own[0] = true;
                    b.setChecked(on);
                    own[0] = false;
                    if (on && busy(a)) return;
                    change(a, r, id, !on, () -> fill(a, card, g));
                });
                s.value(total == 0 ? Tx.s(R.string.faster_none) : text(on, total)).status(room);
                if (g == null) s.note(Tx.s(R.string.faster_games));
                card.addView(s.view);
                card.setVisibility(android.view.View.VISIBLE);
            });
        }, "nx-faster-start").start();
    }

    /** The switch flipped: on, the next start unpacks; off, the files that are there go once the player agrees */
    private static void change(MainActivity a, StorageScan.Roots r, String id, boolean on, Runnable done) {
        if (on) { set(a, id, true); done.run(); return; }
        // Another game's Prepare can be running when this setup is queued.
        // Check for files before requiring exclusive access to delete them.
        new Thread(() -> {
            List<StorageScan.Item> l = held(r, a, id);
            a.runOnUiThread(() -> {
                if (a.isFinishing() || a.isDestroyed()) return;
                if (l.isEmpty()) { set(a, id, false); done.run(); return; }
                if (busy(a)) return;
                Ui.confirmDanger(a, Tx.s(R.string.faster_title), Tx.s(R.string.faster_delete, StorageScan.bytes(StorageScan.total(l))), Tx.s(R.string.faster_delete_yes), () -> {
                    if (busy(a)) return;
                    set(a, id, false);
                    new Thread(() -> {
                        StorageScan.Result res = StorageScan.delete(r, l);
                        a.runOnUiThread(() -> {
                            if (a.isFinishing() || a.isDestroyed()) return;
                            if (!res.problems.isEmpty()) a.error(String.join("\n", res.problems));
                            done.run();
                        });
                    }, "nx-faster-remove").start();
                });
            });
        }, "nx-faster-held").start();
    }

    private static void set(Context c, String id, boolean on) { if (id == null) Prefs.fasterStart(c, on); else Prefs.fasterStart(c, id, on); }

    private static boolean busy(MainActivity a) {
        String why = StorageUi.busy(a, Game.load(a));
        if (why != null) a.error(why);
        return why != null;
    }

    /** Apply a setup choice before starting Prepare. If the player cancels deletion, leave the choice and job untouched. */
    static void applySetup(MainActivity a, String id, Boolean choice, Runnable start) {
        if (choice == null || choice == Prefs.fasterStart(a, id)) start.run();
        else change(a, StorageUi.roots(a, Game.load(a)), id, choice, start);
    }

    /** A game's setup: the switch with the size, kept in choice[0] (null: not touched) until the setup starts (Prefs.fasterStart) */
    static void setupRow(MainActivity a, LinearLayout box, File dump, String titleId, Boolean[] choice) {
        if (!Nup.isNup(dump)) return;
        LinearLayout card = Ui.add(box, Ui.listCard(a), 12);
        card.setVisibility(android.view.View.GONE);
        new Thread(() -> {
            long size = size(dump, titleId);
            if (size == 0) return;
            long held = StorageScan.total(held(StorageUi.roots(a, Game.load(a)), a, titleId));
            String room = room(a, size, held);
            boolean on = Prefs.fasterStart(a, titleId);
            a.runOnUiThread(() -> {
                if (a.isFinishing() || a.isDestroyed()) return;
                Ui.Setting s = new Ui.Setting(a, "\u26A1", Tx.s(R.string.faster_title), null);
                s.toggle(a, on, (b, x) -> { choice[0] = x; s.value(text(x, size)).status(x ? room : null); });
                s.value(text(on, size)).status(on ? room : null);
                card.addView(s.view);
                card.setVisibility(android.view.View.VISIBLE);
            });
        }, "nx-faster-setup").start();
    }
}
