package dev.nxnative.android;

import android.app.Activity;
import android.content.Context;
import android.widget.CheckBox;
import android.widget.TextView;

import java.util.HashSet;
import java.util.Set;

/** Profiles without an Android readiness status. The warning follows the title actually launched. */
final class ExperimentalGames {
    private ExperimentalGames() {}
    private static final Set<String> ids = new HashSet<>();
    static {
        for (Profile p : Profile.all()) if ("experimental".equals(p.status)) ids.add(p.titleId);
    }

    static boolean available() { return !ids.isEmpty(); }
    static boolean contains(String id) { return ids.contains(id); }

    static TextView badge(Context c) {
        TextView label = Ui.text(c, Tx.s(R.string.game_experimental), 11, R.color.bn_on_banana, 700);
        label.setBackground(Ui.round(Ui.col(c, R.color.bn_banana), Ui.dp(c, 9), 0, 0));
        label.setPadding(Ui.dp(c, 7), Ui.dp(c, 2), Ui.dp(c, 7), Ui.dp(c, 2));
        return label;
    }

    static void confirm(Activity a, Game g, Runnable play, Runnable cancel) {
        if (!contains(g.titleId)) { play.run(); return; }
        String key = Prefs.gameKey("experimental_ack", g.titleId);
        if (Prefs.of(a).getBoolean(key, false)) { play.run(); return; }
        CheckBox remember = new CheckBox(a);
        remember.setText(Tx.s(R.string.experimental_remember));
        new PadFocus.Builder(a).setTitle(Tx.s(R.string.game_experimental))
                .setMessage(g.name + "\n\n" + Tx.s(R.string.experimental_warning))
                .setView(remember)
                .setNegativeButton(R.string.common_cancel, (d, w) -> cancel.run())
                .setOnCancelListener(d -> cancel.run())
                .setPositiveButton(R.string.home_play_anyway, (d, w) -> {
                    if (remember.isChecked()) Prefs.of(a).edit().putBoolean(key, true).apply();
                    play.run();
                }).show();
    }
}
