package dev.nxnative.android;

import android.app.AlertDialog;
import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import android.widget.Toast;
import java.io.*;

final class DuoUi {
    static final int PICK = 3071;

    static String profile(Context c, String id) {
        if (id == null || !id.matches("[0-9A-F]{16}")) return "";
        try (BufferedReader r = new BufferedReader(new InputStreamReader(
                c.getAssets().open("games/" + id + "/companion.tsv"), java.nio.charset.StandardCharsets.UTF_8))) {
            String line = r.readLine();
            if (line != null && line.startsWith(id + "\t") && line.split("\t").length == 4) return line;
        } catch (IOException ignored) { }
        return "";
    }

    static File file(Context c, String id) {
        return new File(c.getFilesDir(), "companions/" + id + ".zip");
    }

    static boolean enabled(Context c, String id) {
        return id != null && id.matches("[0-9A-F]{16}") && file(c, id).isFile() &&
                !new File(file(c, id) + ".off").exists();
    }

    private static boolean compatible(Game g, DuoPackage p) throws IOException {
        return g.packDir != null && p.matches(BuildCheck.builds(Pack.read(new File(g.packDir))).get("main"));
    }

    static Ui.Setting row(MainActivity a, Game g, Runnable again) {
        return new Ui.Setting(a, "🖥", Tx.s(R.string.duo_title), v -> show(a, g, again))
                .value(Tx.s(enabled(a, g.titleId) ? R.string.game_on : R.string.game_off)).chevron(a);
    }

    private static void show(MainActivity a, Game g, Runnable again) {
        File f = file(a, g.titleId), off = new File(f + ".off");
        AlertDialog.Builder b = new AlertDialog.Builder(a).setTitle(R.string.duo_title);
        String pin = profile(a, g.titleId);
        if (pin.isEmpty()) { toast(a, R.string.duo_error); return; }
        String message = Tx.s(R.string.duo_note, g.name + " " + pin.split("\t")[1]);
        if (f.isFile()) {
            boolean compatible = false;
            try (InputStream in = new FileInputStream(f)) {
                DuoPackage p = new DuoPackage(in, g.titleId, profile(a, g.titleId));
                message = Tx.s(R.string.duo_installed) + " · " + p.version + "\n\n" + message;
                compatible = compatible(g, p);
            } catch (IOException ignored) { }
            if (!compatible) message += "\n" + Tx.s(R.string.duo_build);
            if (compatible || !off.exists()) b.setNeutralButton(off.exists() ? R.string.game_on : R.string.game_off, (d, i) -> {
                try {
                    if (!(off.exists() ? off.delete() : off.createNewFile())) throw new IOException();
                } catch (IOException e) { toast(a, R.string.duo_error); }
                again.run();
            });
            b.setNegativeButton(R.string.common_remove, (d, i) -> {
                if (f.delete()) off.delete(); else toast(a, R.string.duo_error);
                again.run();
            });
        }
        b.setMessage(message).setPositiveButton(R.string.duo_install, (d, i) -> {
            a.startActivityForResult(new Intent(Intent.ACTION_OPEN_DOCUMENT)
                    .addCategory(Intent.CATEGORY_OPENABLE).setType("*/*"), PICK);
        }).show();
    }

    private static void toast(Context c, int id) { Toast.makeText(c, id, Toast.LENGTH_LONG).show(); }

    static void result(MainActivity a, Game g, Runnable again, Uri uri) {
        if (uri == null || g == null) return;
        new Thread(() -> {
            int status;
            try (InputStream in = a.getContentResolver().openInputStream(uri)) {
                if (in == null) throw new IOException();
                DuoPackage p = new DuoPackage(in, g.titleId, profile(a, g.titleId));
                if (!compatible(g, p)) status = R.string.duo_build;
                else {
                    p.install(file(a, g.titleId));
                    status = R.string.duo_installed;
                }
            } catch (IOException | RuntimeException e) { status = R.string.duo_error; }
            int result = status;
            a.runOnUiThread(() -> {
                if (a.isFinishing() || a.isDestroyed()) return;
                toast(a, result);
                again.run();
            });
        }, "Duo import").start();
    }
}
