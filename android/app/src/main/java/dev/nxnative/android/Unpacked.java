package dev.nxnative.android;

import android.content.Context;
import android.widget.LinearLayout;
import android.widget.TextView;

import java.io.File;
import java.util.ArrayList;
import java.util.List;

/**
 * The folder of the large files unpacked from .nup games (DM_NUP_DIR, dm/host/nup_image.h; Prepare's last step writes them, dm/tools/nup_unpack.py, else the game's
 * first start): the app's unpacked/, or one folder for all games the player picks in Settings &#8250; Folders (a card, say). In it one folder a title ID. A picked folder gets
 * a folder of its own name inside ({@link #OWN}), so nothing of the player's is ever listed or deleted with the unpacked files. The files can go at any time
 * (Settings &#8250; Storage): a game unpacks what it misses.
 */
final class Unpacked {
    static final String PREF = "unpacked_root", OWN = "BananaNative-unpacked";

    private Unpacked() {}

    /** The picked folder (its own one inside), null for the app's */
    static File picked(Context c) { String p = Prefs.folder(c, PREF); return p == null ? null : new File(p); }

    static File root(Context c) { File p = picked(c); return p != null ? p : new File(AppStorage.root(c), StorageScan.UNPACKED_DIR); }

    /** A game's folder, given to the host and to Prepare, which make it; the app's own parent folder is made here, a picked one that is gone never is */
    static File dir(Context c, String titleId) {
        if (picked(c) == null) root(c).mkdirs();
        return new File(root(c), titleId);
    }

    /** Settings &#8250; Folders: where the files go, Pick and Default */
    static void card(MainActivity a, LinearLayout box, android.app.AlertDialog[] d) {
        LinearLayout c = Ui.inner(a, R.color.bn_tint);
        c.addView(Ui.text(a, Tx.s(R.string.unpacked_title), 16, R.color.bn_text, 700));
        File p = picked(a);
        TextView v = Ui.small(a, root(a).getPath() + Tx.s(p != null ? R.string.prepare_picked_paren : R.string.prepare_default_in_app_paren));
        Ui.copyOnHold(v);
        Ui.add(c, v, 4);
        Ui.add(c, Ui.small(a, Tx.s(p != null && !p.isDirectory() ? R.string.unpacked_gone : R.string.unpacked_hint)), 6);
        LinearLayout r = Ui.row(a);
        r.addView(Ui.button(a, Tx.s(R.string.prepare_pick), Ui.Kind.PRIMARY, x -> { d[0].dismiss(); pick(a); }));
        if (p != null) {
            LinearLayout.LayoutParams lp = Ui.wrap();
            lp.setMarginStart(Ui.dp(a, 10));
            r.addView(Ui.button(a, Tx.s(R.string.home_default), Ui.Kind.QUIET, x -> { d[0].dismiss(); change(a, null); }), lp);
        }
        Ui.add(c, r, 10);
        Ui.add(box, c, 16);
    }

    private static void pick(MainActivity a) {
        if (busy(a) || a.needAccess()) return;
        a.pickFolder(Folders.PICK_UNPACKED, Tx.s(R.string.unpacked_pick));
    }

    private static boolean busy(MainActivity a) {
        String why = StorageUi.busy(a, Game.load(a));
        if (why != null) a.error(why);
        return why != null;
    }

    static void folderPicked(MainActivity a, File dir) {
        if (busy(a)) return;
        List<Game> games = Game.load(a);
        List<String> gameDirs = new ArrayList<>();
        for (Game g : games) gameDirs.add(g.gameDir);
        SavesRoot.Validation v = SavesRoot.validateCandidate(dir, AppStorage.root(a), gameDirs);
        if (v == SavesRoot.Validation.IS_APP_SAVES) { a.error(Tx.s(R.string.unpacked_err_saves, dir.getPath())); return; }
        if (v != SavesRoot.Validation.OK) { a.error(Folders.validationError(v, dir)); return; }
        File own = dir.getName().equals(OWN) ? dir : new File(dir, OWN);
        // the guard that keeps saves from being removed would keep files here from being removed too
        StorageScan.Roots r = StorageUi.roots(a, games).unpacked(own);
        if (StorageScan.refuse(r, new File(own, "0000000000000000")) != null) { a.error(Tx.s(R.string.unpacked_err_saves, dir.getPath())); return; }
        if (!own.isDirectory() && !own.mkdir()) { a.error(Folders.validationError(SavesRoot.Validation.NOT_WRITABLE, dir)); return; }
        change(a, own);
    }

    /** The new folder (null: the app's) from now on. What the old one holds is deleted once the player agrees: no game would read it again */
    private static void change(MainActivity a, File to) {
        if (busy(a)) return;
        File from = root(a);
        if (to != null && SaveStore.same(from, to)) { GamesFolders.sheet(a); return; }
        StorageScan.Roots r = StorageUi.roots(a, Game.load(a));
        List<StorageScan.Item> old = StorageScan.unpackedIn(r, from);
        if (old.isEmpty()) { set(a, to); return; }
        Ui.confirmDanger(a, Tx.s(R.string.unpacked_title), Tx.s(R.string.unpacked_change_question, StorageScan.bytes(StorageScan.total(old)), from.getPath()),
                Tx.s(R.string.unpacked_change_yes), () -> {
                    if (busy(a)) return;
                    set(a, to);
                    new Thread(() -> {
                        StorageScan.Result res = StorageScan.delete(r, old);
                        if (!res.problems.isEmpty()) a.runOnUiThread(() -> { if (!a.isFinishing() && !a.isDestroyed()) a.error(String.join("\n", res.problems)); });
                    }, "nxunpacked-remove").start();
                });
    }

    private static void set(MainActivity a, File to) {
        Prefs.folder(a, PREF, to == null ? null : to.getPath());
        a.refreshSettings();
        GamesFolders.sheet(a);
    }
}
