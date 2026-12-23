package dev.nxnative.android;

import android.app.AlertDialog;
import android.content.Context;
import android.graphics.drawable.Drawable;
import android.graphics.drawable.GradientDrawable;
import android.view.KeyEvent;
import android.view.View;
import android.view.ViewTreeObserver;
import android.view.Window;
import android.widget.EditText;
import android.widget.ListView;

import java.util.ArrayList;

/**
 * A controller in the launcher, in the style of the in-game panel (SidePanel): the D-pad moves the View focus (Android's own focus search, so the tile grid moves in
 * two dimensions), A presses what has the focus (Android's confirm), B goes back one level, to the row A was pressed on (a dialog cancels, a page's rows return to its left list, a page to the one under it: MainActivity.dispatchKeyEvent,
 * the dialogs through {@link Builder}), L1 / R1 switch a game page's tabs. The focus is drawn as a frame in the app's accent colour (not touch mode, where nothing has the
 * focus): {@link #watch} for a window, the list of a choice dialog through {@link Builder}. Touch is unchanged.
 */
final class PadFocus {
    private PadFocus() {}

    /** The focus frame: a two-tone ring (white outside, dark inside) over a faint accent fill, rounded. Two tones so it shows on anything, the yellow primary buttons
     *  and the dark and cream pages alike: a single accent ring vanished on a button of the same yellow. The same look in a row, a tile, a tab, a button and a dialog's list */
    static Drawable frame(Context c) {
        GradientDrawable outer = new GradientDrawable();
        outer.setColor((c.getColor(R.color.bn_accent) & 0x00FFFFFF) | 0x26000000);
        outer.setStroke(Ui.dp(c, 3), 0xFFFFFFFF);
        outer.setCornerRadius(Ui.dp(c, 14));
        GradientDrawable inner = new GradientDrawable();
        inner.setStroke(Ui.dp(c, 2), 0xFF1B1208);
        inner.setCornerRadius(Ui.dp(c, 12));
        android.graphics.drawable.LayerDrawable d = new android.graphics.drawable.LayerDrawable(new Drawable[] {outer, inner});
        d.setLayerInset(1, Ui.dp(c, 3), Ui.dp(c, 3), Ui.dp(c, 3), Ui.dp(c, 3));
        return d;
    }

    /** Whether a key is the controller's back button */
    static boolean isBack(int keyCode) { return keyCode == KeyEvent.KEYCODE_BUTTON_B; }

    /** The step of a tab switch for a shoulder button: -1 (L1), +1 (R1), else 0 */
    static int tabStep(int keyCode) { return keyCode == KeyEvent.KEYCODE_BUTTON_L1 ? -1 : keyCode == KeyEvent.KEYCODE_BUTTON_R1 ? 1 : 0; }

    /** Puts the frame on whatever has the focus in this window, now and from now on, and takes it off the one that lost it */
    static void watch(Window w) {
        final View decor = w.getDecorView();
        final View[] lit = new View[1];
        final Drawable[] old = new Drawable[1];
        android.view.ViewTreeObserver.OnGlobalFocusChangeListener l = (was, now) -> {
            if (lit[0] != null) { lit[0].setForeground(old[0]); lit[0] = null; old[0] = null; }
            if (now == null || now.isInTouchMode() && decor.getTag() != HELD || now instanceof EditText || now instanceof ListView) return;
            lit[0] = now;
            old[0] = now.getForeground();
            now.setForeground(still(now, frame(now.getContext())));
        };
        decor.getViewTreeObserver().addOnGlobalFocusChangeListener(l);
        View now = decor.findFocus();
        if (now != null) l.onGlobalFocusChanged(null, now);
    }

    /** A dialog's focus frame, on its buttons and content and on its choice list, from when its window appears (however it is shown: a builder's show() or create() and a later show()) */
    static void watch(android.app.Dialog d) {
        Window w = d.getWindow();
        if (w == null) return;
        w.getDecorView().addOnAttachStateChangeListener(new View.OnAttachStateChangeListener() {
            @Override public void onViewAttachedToWindow(View v) {
                v.removeOnAttachStateChangeListener(this);
                watch(w);
                v.getViewTreeObserver().addOnWindowFocusChangeListener(new android.view.ViewTreeObserver.OnWindowFocusChangeListener() {
                    @Override public void onWindowFocusChanged(boolean on) {   // a view can only end touch mode in the window that has the focus
                        if (!on) return;
                        v.getViewTreeObserver().removeOnWindowFocusChangeListener(this);
                        v.post(() -> start(d, v));
                    }
                });
                ListView l = d instanceof AlertDialog ? ((AlertDialog) d).getListView() : null;
                if (l == null) return;   // only while the list has the focus: its last row kept the frame when the focus went on to a button
                android.graphics.drawable.StateListDrawable sel = new android.graphics.drawable.StateListDrawable();
                sel.addState(new int[] {android.R.attr.state_focused}, frame(d.getContext()));
                sel.addState(new int[] {android.R.attr.state_pressed}, Ui.round(0x22FFFFFF, Ui.dp(d.getContext(), 14), 0, 0));
                sel.addState(new int[] {}, new android.graphics.drawable.ColorDrawable(0));
                l.setSelector(sel);
            }
            @Override public void onViewDetachedFromWindow(View v) {}
        });
    }

    private static boolean pad;   // the launcher's last input: a controller's (or a keyboard's) key, else a touch

    /** An activity's input event: which of the two is in use */
    static void used(android.view.InputEvent e) { pad = e instanceof KeyEvent; }

    /**
     * Where a controller's focus starts in a dialog that did not place it: its list on the current choice, else the first row of its content, else the safe button (Cancel),
     * so that a second A does nothing that cannot be undone. A dialog's window starts in touch mode even when a controller's A opened it, and there nothing takes the
     * focus: it opened with no frame. A text field is left alone: it opens the keyboard
     */
    private static void start(android.app.Dialog d, View decor) {
        if (!d.isShowing() || !pad || decor.findFocus() != null) return;
        AlertDialog a = d instanceof AlertDialog ? (AlertDialog) d : null;
        ListView l = a == null ? null : a.getListView();
        if (l != null && l.isShown()) {
            if (l.getCheckedItemPosition() >= 0) l.setSelection(l.getCheckedItemPosition());
            l.requestFocusFromTouch();
            return;
        }
        View[] buttons = a == null ? new View[0] : new View[] {a.getButton(AlertDialog.BUTTON_NEGATIVE), a.getButton(AlertDialog.BUTTON_POSITIVE), a.getButton(AlertDialog.BUTTON_NEUTRAL)};
        java.util.List<View> bar = java.util.Arrays.asList(buttons);
        View to = null;
        for (View v : focusables(decor)) if (to == null && v.isClickable() && !(v instanceof EditText) && !bar.contains(v)) to = v;
        for (View b : buttons) if (to == null && b != null && b.isShown()) to = b;
        if (to == null) return;
        to.requestFocusFromTouch();
        if (!to.isFocused()) hold(d, to);   // where the window manager keeps touch mode
    }

    private static final Object HELD = new Object();   // a window's decor tag: a controller is in use though the window is in touch mode (hold)

    /**
     * The focus on first in a dialog opened with a controller while Android is in touch mode: a stick, a hat (the AYN Thor's D-pad) and the face buttons do not end touch
     * mode, and there no button takes the focus. The dialog's views take it in touch mode too until the screen is touched, so that a tap still presses at once (a view
     * focusable in touch mode only takes the focus on its first tap)
     */
    static void hold(android.app.Dialog d, View first) {
        Window w = d.getWindow();
        if (w == null || !first.isInTouchMode()) { first.requestFocus(); return; }
        View decor = w.getDecorView();
        ArrayList<View> made = new ArrayList<>();
        for (View v : focusables(decor)) if (!v.isFocusableInTouchMode()) { v.setFocusableInTouchMode(true); made.add(v); }
        decor.setTag(HELD);
        Window.Callback cb = w.getCallback();
        w.setCallback((Window.Callback) java.lang.reflect.Proxy.newProxyInstance(PadFocus.class.getClassLoader(), new Class<?>[] {Window.Callback.class}, (p, m, args) -> {
            if (decor.getTag() == HELD && m.getName().equals("dispatchTouchEvent")) {
                decor.setTag(null);
                View f = decor.findFocus();
                for (View v : made) v.setFocusableInTouchMode(false);
                if (f != null && f.isInTouchMode()) f.clearFocus();
            }
            try { return m.invoke(cb, args); } catch (java.lang.reflect.InvocationTargetException e) { throw e.getCause(); }
        }));
        first.requestFocus();
    }

    /**
     * d as a foreground that stays on its view. A one-line label that is centered (every Ui.button) is laid out very wide and scrolled into place, and View draws a
     * foreground in the scrolled coordinates, unlike a background: the frame was drawn far outside the button, so Play, Update and Options showed no focus
     */
    static Drawable still(View v, Drawable d) {
        return new android.graphics.drawable.LayerDrawable(new Drawable[] {d}) {
            @Override public void draw(android.graphics.Canvas c) {
                int save = c.save();
                c.translate(v.getScrollX(), v.getScrollY());
                super.draw(c);
                c.restoreToCount(save);
            }
        };
    }

    /** Every focusable view under root, in focus order */
    static ArrayList<View> focusables(View root) {
        ArrayList<View> l = new ArrayList<>();
        root.addFocusables(l, View.FOCUS_FORWARD, View.FOCUSABLES_ALL);   // getFocusables leaves out, in touch mode, every view that does not take the focus there
        return l;
    }

    /** The view a page opens its focus on: the selected one (a tab), else the first */
    static View first(ArrayList<View> l) {
        for (View v : l) if (v.isSelected()) return v;
        return l.isEmpty() ? null : l.get(0);
    }

    /** An AlertDialog builder whose dialogs work with a controller: B cancels, the focus frame shows, a choice list shows its selection */
    static class Builder extends AlertDialog.Builder {
        private boolean cancelable = true;

        Builder(Context c) { super(c); }
        Builder(Context c, int theme) { super(c, theme); }

        @Override public AlertDialog.Builder setCancelable(boolean on) { cancelable = on; return super.setCancelable(on); }

        @Override public AlertDialog create() {
            AlertDialog d = super.create();
            boolean can = cancelable;
            d.setOnKeyListener((di, k, e) -> {
                used(e);
                if (!isBack(k)) return false;
                if (can && e.getAction() == KeyEvent.ACTION_UP) di.cancel();   // cancel() closes a dialog that is not cancelable too
                return true;
            });
            watch(d);
            return d;
        }
    }
}
