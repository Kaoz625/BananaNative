# Xenoblade Chronicles 3 - Nintendo Switch 2 Edition (040074F013262001): observation gates for this game's own main build (dm/tools/patch_nso.py).
#
# v786432 (3.0.0) main (d93b70bcb9347c11c815f29b6f18bda0): the 3D scene cameras and 2D layout viewports follow the picture's shape (Game settings > Aspect ratio / Screen shape;
# dm/host/android/xc3_wide.c). The site kind sits in the parameter's bits from 5 up:
#   0  ml::ScnRenderCam::update (main+0xfccfb4, ldr s31,[x19]): right after it computes aspect = w / h into s4 and fovy_rad = [fw::Camera + 0x1f8] * pi/180 into s6, before the
#      dirty check and projection matrix / frustum / shader-uniform build (gProj, gInvProj, gViewProj, gScreenToViewPos, gViewFovTan, culling frustum 0xfcb6c0).
#   1  Secondary render camera snapshot (main+0xfdaf18, str s0,[x0,#0x3cc]): right after it computes aspect = w / h into s8 (stored at [x0,#0x3c8]) and loads fovy_rad into s0.
#   2  ml::ScnObjCam hardcoded 16:9 aspect store (main+0x127a780, str w8,[sp,#0x28]).
#   3  ml::ScnObjCam Vert+ fovy_rad store (main+0x127a7a8, str s0,[sp,#0x24]).
#   4  ml::LayoutRenderer screen-target SetViewport sites with x19 = LayoutRenderer (main+0x1174f40, 0x117502c, 0x117523c, 0x1175468; stp s0,s1,[sp,#0x10], x0 = sp+8):
#      keeps the 1920x1080 2D UI layer centered in the middle 16:9 of the picture (both full-screen and sub-viewports), so 2D UI keeps 1:1 proportions and 3D-to-HUD markers
#      projected by the unchanged 16:9 fw::Camera align with the Hor+ / Vert+ 3D scene.
#   5  ml::LayoutRenderer screen-target SetViewport site without x19 (main+0x1174fb0; stp s0,s1,[sp,#0x10], x0 = sp+8): same centered 16:9 viewport when (s0, s1) is a 16:9 screen target.
#   6  ml::LayoutRenderer::bindTarget entry (main+0x1175060, ldr x8,[x0,#0x540]): marks this thread as binding a LayoutRenderer screen target so the SetViewport inside
#      SetRenderTargets (0xfac580..0xfac750 -> 0xfbbaa0) keeps the centered 16:9 viewport instead of resetting it to full width.
#   7  ml::LayoutRenderer::bindTarget exits (five str wzr,[x19,#0x77c] sites): clears the thread-local bindTarget flag.
#   8  SetViewport (main+0xfbbabc, ldp s0,s1,[x0]): when the thread-local bindTarget flag is set, squeezes the {x, y, w, h} viewport/scissor struct at [x0] into the middle 16:9.
#   9  ml::LayoutRenderer::bindMainTarget tail-call (main+0x1175b60, ldr x9,[x0,#0x438]): one-shot bind flag when [x0,#0x438]==0 so SetRenderTargets's SetViewport keeps the centered 16:9 viewport.
# Every original word is position independent and checked by the rewriter. The callback does nothing unless DM_VK_PICTURE_ASPECT is set to a shape other than 16:9.
_XC3_WIDE = 45   # OBS_XC3_WIDE in dm/host/dm.h
_xc3_scn = _XC3_WIDE | 0 << 13
_xc3_snap = _XC3_WIDE | 1 << 13
_xc3_obj_asp = _XC3_WIDE | 2 << 13
_xc3_obj_fov = _XC3_WIDE | 3 << 13
_xc3_ui_vp = _XC3_WIDE | 4 << 13
_xc3_ui_vp0 = _XC3_WIDE | 5 << 13
_xc3_ui_bind_in = _XC3_WIDE | 6 << 13
_xc3_ui_bind_out = _XC3_WIDE | 7 << 13
_xc3_set_vp = _XC3_WIDE | 8 << 13
_xc3_ui_bind_tail = _XC3_WIDE | 9 << 13

OBS = {
    'd93b70bcb9347c11c815f29b6f18bda0': [   # v786432 (3.0.0)
        (0xfccfb4, _xc3_scn, 'bd40027f', 'ml::ScnRenderCam::update (ldr s31,[x19]): s4 freshly computed aspect (w/h), s6 freshly computed fovy in radians'),
        (0xfdaf18, _xc3_snap, 'bd03cc00', 'secondary render camera snapshot (str s0,[x0,#0x3cc]): s8 aspect (already at [x0,#0x3c8]), s0 fovy in radians'),
        (0x127a780, _xc3_obj_asp, 'b9002be8', 'ml::ScnObjCam setup (str w8,[sp,#0x28]): w8 hardcoded 16:9 (0x3fe38e39)'),
        (0x127a7a8, _xc3_obj_fov, 'bd0027e0', 'ml::ScnObjCam setup (str s0,[sp,#0x24]): s0 fovy_rad for Vert+'),
        (0x1174f40, _xc3_ui_vp, '2d0207e0', 'ml::LayoutRenderer SetViewport #1 (stp s0,s1,[sp,#0x10]): x0=sp+8 viewport rect, x19=LayoutRenderer'),
        (0x1174fb0, _xc3_ui_vp0, '2d0207e0', 'ml::LayoutRenderer SetViewport #2 (stp s0,s1,[sp,#0x10]): x0=sp+8 viewport rect'),
        (0x117502c, _xc3_ui_vp, '2d0207e0', 'ml::LayoutRenderer SetViewport #3 (stp s0,s1,[sp,#0x10]): x0=sp+8 viewport rect, x19=LayoutRenderer'),
        (0x117523c, _xc3_ui_vp, '2d0207e0', 'ml::LayoutRenderer SetViewport #4 sub-viewport (stp s0,s1,[sp,#0x10]): x0=sp+8 viewport rect, x19=LayoutRenderer'),
        (0x1175468, _xc3_ui_vp, '2d0207e0', 'ml::LayoutRenderer SetViewport #5 (stp s0,s1,[sp,#0x10]): x0=sp+8 viewport rect, x19=LayoutRenderer'),
        (0x1175060, _xc3_ui_bind_in, 'f942a008', 'ml::LayoutRenderer::bindTarget entry (ldr x8,[x0,#0x540]): marks screen-target bind on this thread'),
        (0x117508c, _xc3_ui_bind_out, 'b9077e7f', 'ml::LayoutRenderer::bindTarget exit #1 (str wzr,[x19,#0x77c]): clears screen-target bind flag'),
        (0x11750b0, _xc3_ui_bind_out, 'b9077e7f', 'ml::LayoutRenderer::bindTarget exit #2 (str wzr,[x19,#0x77c]): clears screen-target bind flag'),
        (0x11750d4, _xc3_ui_bind_out, 'b9077e7f', 'ml::LayoutRenderer::bindTarget exit #3 (str wzr,[x19,#0x77c]): clears screen-target bind flag'),
        (0x11750e8, _xc3_ui_bind_out, 'b9077e7f', 'ml::LayoutRenderer::bindTarget exit #4 (str wzr,[x19,#0x77c]): clears screen-target bind flag'),
        (0x1175100, _xc3_ui_bind_out, 'b9077e7f', 'ml::LayoutRenderer::bindTarget exit #5 (str wzr,[x19,#0x77c]): clears screen-target bind flag'),
        (0x1175b60, _xc3_ui_bind_tail, 'f9421c09', 'ml::LayoutRenderer::bindMainTarget tail-call (ldr x9,[x0,#0x438]): one-shot screen-target bind flag when [x0,#0x438]==0'),
        (0xfbbabc, _xc3_set_vp, '2d400400', 'SetViewport (ldp s0,s1,[x0]): centers the {x,y,w,h} viewport/scissor at [x0] while inside LayoutRenderer target bind'),
    ],
}

# How general each patch is and could be (dm/tools/docs_patches.py "Binding", listed in docs/agents/game-patches.md)
BINDING = [
    {'what': 'camera aspect and 2D layout viewports: 3D scene cameras follow the picture shape (Hor+ wider, Vert+ narrower) and 2D UI stays centered in the middle 16:9 (Game settings > Aspect ratio / Screen shape)',
     'now': 'build', 'goal': 'game', 'purpose': 'rendering',
     'why': 'Monolith engine ml::ScnRenderCam, ml::ScnObjCam and ml::LayoutRenderer are game-linked code at fixed offsets of this build',
     'blocked': 'one build on hand (v786432 / 3.0.0); the camera update and LayoutRenderer SetViewport sites are plain code a function fingerprint could find',
     'checked': 'v786432 by disassembly and phone runs, 2026-12-21: every original word read from main (d93b70bc); ml::ScnRenderCam::update (main+0xfccf00) recomputes aspect from viewport w/h and feeds gProj/gScreenToViewPos/culling, and ml::LayoutRenderer sets its GPU viewport and scissor through five bl #0xfbbaa0 sites'},
]
