package dev.nxnative.android;

import android.content.Context;
import android.graphics.*;
import android.os.*;
import android.view.MotionEvent;
import android.view.Surface;
import org.json.*;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.*;

/** One serial worker for all generations of the other display. No module calls on the game thread. */
final class DuoRuntime {
    private static final Handler worker;
    static {
        HandlerThread thread = new HandlerThread("Companion");
        thread.start();
        worker = new Handler(thread.getLooper());
    }
    private static native String build();
    private native boolean open(long title, String path, String config);
    private native void sample();
    private static native void stop();
    private static native boolean action(String name, long arg);
    private static native void button(long bits);
    static native int[] image(String key);
    static native byte[] file(String key);
    private static native long read(long addr, int size, boolean relative);

    private final Context app;
    private final String title;
    private final Surface surface;
    private final Messenger feedback;
    private final Map<String, Double> values = new HashMap<>();
    private final Map<String, String> strings = new HashMap<>();
    private final Map<String, JSONObject> pages = new LinkedHashMap<>();
    private final List<JSONObject> derived = new ArrayList<>();
    private final Map<String, JSONObject> points = new LinkedHashMap<>();
    private final Runnable frame = this::run;
    private volatile boolean closed;
    private boolean ready, dirty = true;
    private JSONObject manifest, page;
    private String bound;
    private boolean failed;
    private DuoCanvas renderer;
    private int release;
    private long nextDraw;

    DuoRuntime(Context app, String title, Surface surface, Messenger feedback) {
        this.app = app;
        this.title = title;
        this.surface = surface;
        this.feedback = feedback;
        worker.post(frame);
    }

    void close() {
        closed = true;
        worker.removeCallbacks(frame);
        worker.post(() -> {
            if (ready) stop();
            surface.release();
        });
    }

    private static String text(DuoPackage p, String path) throws IOException {
        byte[] bytes = p.entries.get(path);
        if (bytes == null) throw new IOException(path);
        return new String(bytes, StandardCharsets.UTF_8);
    }

    private void start(String build) throws Exception {
        DuoPackage p;
        try (InputStream in = new FileInputStream(DuoUi.file(app, title))) { p = new DuoPackage(in, title, DuoUi.profile(app, title)); }
        if (!p.matches(build)) throw new IOException("Unknown build " + build);
        String key = build.substring(0, 16).toUpperCase(Locale.ROOT);
        String json = text(p, "dualscreen/" + key + ".json");
        JSONObject data = new JSONObject(json);
        manifest = new JSONObject(text(p, "dualscreen/manifest.json"));
        JSONObject pkg = new JSONObject(text(p, "package.json"));
        for (JSONObject info : new JSONObject[]{pkg, manifest}) {
            if (info.getInt("format") != 1 || !title.equals(info.getString("title_id"))
                    || info.optInt("min_runtime") > 13 || info.optBoolean("requires_module") != (p.module() != null)
                    || (p.module() != null && info.getJSONObject("module").getInt("abi") != 1))
                throw new IOException("Unsupported package");
        }
        if (!pkg.getString("type").equals("dual-screen-mod") || !p.version.equals(pkg.getString("version")))
            throw new IOException("Package metadata");
        if (p.module() != null) {
            JSONObject mod = pkg.getJSONObject("module");
            String digest = mod.getJSONObject("libraries").getJSONObject("android-arm64-v8a").getString("sha256");
            if (!digest.equals(DuoPackage.hash(p.module()))) throw new IOException("Module checksum");
            JSONArray allowed = mod.getJSONArray("build_ids");
            boolean found = false;
            for (int i = 0; i < allowed.length(); i++) found |= key.equals(allowed.getString(i));
            if (!found) throw new IOException("Unknown module build");
        }
        JSONObject flags = manifest.getJSONObject("flags");
        for (Iterator<String> it = flags.keys(); it.hasNext();) {
            String name = it.next();
            values.put("@flag:" + name, flags.getDouble(name));
        }
        JSONObject sources = data.optJSONObject("points");
        if (sources != null) for (Iterator<String> it = sources.keys(); it.hasNext();) {
            String name = it.next();
            points.put(name, sources.getJSONObject(name));
        }
        for (JSONObject source : new JSONObject[]{data, manifest}) {
            JSONArray a = source.optJSONArray("derived");
            if (a != null) for (int i = 0; i < a.length(); i++) derived.add(a.getJSONObject(i));
        }
        JSONArray list = manifest.getJSONArray("pages");
        for (int i = 0; i < list.length(); i++) {
            JSONObject item = list.getJSONObject(i);
            pages.put(item.getString("id"), item);
        }
        page = list.getJSONObject(0);
        renderer = new DuoCanvas(this, manifest);
        File lib = null;
        try {
            if (p.module() != null) {
                lib = File.createTempFile("duo", ".so", app.getCodeCacheDir());
                try (FileOutputStream stream = new FileOutputStream(lib)) {
                    if (!lib.setReadOnly()) throw new IOException("module permissions");
                    stream.write(p.module());
                }
            }
            if (!open(Long.parseLong(title, 16), lib == null ? null : lib.getPath(), json))
                throw new IOException("Module ABI, capabilities or build");
            ready = true;
            Native.note("companion: " + title + " " + p.version + " main " + key);
        } finally { if (lib != null) lib.delete(); }
    }

    private void run() {
        if (closed || failed) return;
        if (!surface.isValid()) {
            if (ready) { stop(); ready = false; }
            return;
        }
        long before = SystemClock.uptimeMillis();
        try {
            if (!ready) {
                String id = build();
                if (id == null) { worker.postDelayed(frame, 150); return; }
                start(id);
            }
            if (release > 0 && --release == 0) button(0);
            sample();
            for (Map.Entry<String, JSONObject> e : points.entrySet()) point(e.getKey(), e.getValue());
            for (JSONObject d : derived) set(d.optString("name"), evaluate(d));
            JSONArray rules = manifest.optJSONArray("page_binds");
            String next = "";
            for (int i = 0; rules != null && i < rules.length(); ++i) {
                JSONObject r = rules.optJSONObject(i);
                JSONObject target = r.optJSONObject(num(r.opt("point")) == r.optDouble("equals") ? "when_equal" : "when_not_equal");
                if (target != null) { next = target.optString("page"); break; }
            }
            if (!next.equals(bound)) {
                bound = next;
                change(next);
            }
            // The module's button timing runs at 60 Hz. Keep presentation and snapshot work separate.
            if (before >= nextDraw && (dirty || renderer.pending())) {
                nextDraw = before + 32;
                dirty = false;
                renderer.prepare(page);
                if (!closed && surface.isValid()) {
                    Canvas c = surface.lockHardwareCanvas();
                    try { renderer.draw(c, page); } finally { surface.unlockCanvasAndPost(c); }
                }
            }
            if (!closed) worker.postAtTime(frame, Math.max(before + 17, SystemClock.uptimeMillis() + 1));
        } catch (Exception | LinkageError | OutOfMemoryError e) {
            fail(e);
        }
    }

    private void fail(Throwable e) {
        failed = true;
        if (!closed) {
            Native.note("[RED] companion: " + android.util.Log.getStackTraceString(e));
            new Handler(Looper.getMainLooper()).post(() ->
                android.widget.Toast.makeText(app, R.string.duo_failed, android.widget.Toast.LENGTH_LONG).show());
        }
        if (ready) { stop(); ready = false; }
    }

    private void change(String name) {
        if (pages.containsKey(name) && page != pages.get(name)) {
            page = pages.get(name);
            Native.note("companion: page " + name);
            dirty = true;
        }
    }

    private void publish(String key, double n, String s) {
        if (s == null) set(key, n);
        else if (!s.equals(strings.put(key, s))) dirty = true;
    }

    void set(String key, double n) {
        Double old = values.get(key);
        if (old == null || old != n) {
            values.put(key, n);
            dirty = true;
        }
    }
    double num(Object key) {
        if (key instanceof Number) return ((Number)key).doubleValue();
        Double value = values.get(key);
        return value == null ? 0 : value;
    }
    String string(String key) { return strings.getOrDefault(key, ""); }

    private static long offset(Object s) {
        if (s instanceof Number) return ((Number)s).longValue();
        String str = s.toString();
        return Long.decode(str.startsWith("main+") ? str.substring(5) : str);
    }
    private void point(String name, JSONObject p) {
        JSONArray path = p.optJSONArray("ptr");
        int count = p.optInt("count", 1);
        String type = p.optString("type");
        int bytes = type.endsWith("64") ? 8 : type.endsWith("32") ? 4 : type.endsWith("16") ? 2 : 1;
        for (int index = 0; index < count; ++index) {
            long a = offset(path.opt(0));
            boolean relative = true;
            for (int i = 1; i < path.length(); ++i) {
                a = read(a, 8, relative);
                relative = false;
                if (a == 0) break;
                JSONObject step = path.optJSONObject(i);
                a += step == null ? offset(path.opt(i)) : step.optLong("offset") + index * step.optLong("stride");
            }
            a += offset(p.opt("offset")) + index * p.optLong("stride");
            String key = count == 1 ? name : name + index;
            if (type.equals("cstring")) {
                StringBuilder s = new StringBuilder();
                for (int i = 0; i < 128; i++) {
                    long c = read(a+i, 1, relative);
                    if (c == 0) break;
                    s.append((char)c);
                }
                publish(key, 0, s.toString());
                continue;
            }
            long v = read(a, bytes, relative);
            if (p.has("bit")) v = (v >>> p.optInt("bit")) & 1;
            v >>>= p.optInt("shift");
            if (p.has("mask")) v &= offset(p.opt("mask"));
            if (p.optBoolean("popcount")) v = Long.bitCount(v);
            if (type.startsWith("s")) v = v << (64 - bytes*8) >> (64 - bytes*8);
            set(key, type.equals("f32") ? (double)Float.intBitsToFloat((int)v) : v);
        }
    }

    private double evaluate(JSONObject d) {
        if (d.has("cmp")) {
            double a = num(d.opt("a")), b = num(d.opt("b"));
            switch (d.optString("cmp")) {
                case "eq": return a == b ? 1 : 0;
                case "ne": return a != b ? 1 : 0;
                case "lt": return a < b ? 1 : 0;
                case "gt": return a > b ? 1 : 0;
                case "le": return a <= b ? 1 : 0;
                case "ge": return a >= b ? 1 : 0;
            }
        }
        if (d.has("select")) return num(d.opt(num(d.opt("select")) != 0 ? "then" : "else"));
        boolean all = d.has("all_nonzero");
        JSONArray checks = d.optJSONArray(all ? "all_nonzero" : "any_nonzero");
        if (checks != null) {
            for (int i = 0; i < checks.length(); ++i) if ((num(checks.opt(i)) != 0) != all) return all ? 0 : 1;
            return all ? 1 : 0;
        }
        if (d.has("hold_last_nonzero")) {
            double v = num(d.opt("hold_last_nonzero"));
            return v != 0 && (!d.has("hold_gate") || num(d.opt("hold_gate")) != 0) ? v : num(d.opt("name"));
        }
        JSONObject eq = d.optJSONObject("any_eq");
        if (eq != null) {
            int matches = 0;
            for (int i = 0; i < eq.optInt("count"); ++i)
                if (num(eq.optString("array") + i) == eq.optDouble("value")) ++matches;
            return matches;
        }
        double v = d.optDouble("add", 0);
        JSONArray terms = d.optJSONArray("terms");
        for (int i = 0; terms != null && i < terms.length(); i++) {
            JSONArray term = terms.optJSONArray(i);
            v += num(term.opt(0)) * term.optDouble(1, 1);
        }
        return d.optBoolean("floor") ? Math.floor(v) : v;
    }

    void touch(MotionEvent event) {
        MotionEvent copy = MotionEvent.obtain(event);
        worker.post(() -> {
            try { if (!closed && ready) { renderer.touch(copy); dirty = true; } }
            catch (RuntimeException | LinkageError | OutOfMemoryError e) { fail(e); }
            finally { copy.recycle(); }
        });
    }
    void perform(String id, int payload) {
        JSONObject a = manifest.optJSONObject("actions").optJSONObject(id);
        if (a == null || (a.has("enabled_bind") && num(a.opt("enabled_bind")) == 0)) return;
        String flag = "@flag:" + a.optString("flag");
        switch (a.optString("kind")) {
            case "page": change(a.optString("page")); break;
            case "flag": set(flag, num(flag) == 0 ? 1 : 0); break;
            case "set_value": set(flag, a.optInt("value", payload)); break;
            case "view_reset": renderer.reset(); break;
            case "module": if (!action(a.optString("action"), a.optLong("argument"))) return; break;
            case "button":
                if (!"L".equals(a.optString("button"))) return;
                button(1L << 6);
                release = Math.max(1, a.optInt("frames"));
                break;
            default: return;
        }
        try { if (feedback != null) feedback.send(Message.obtain(null, SecondScreenActivity.HAPTIC)); }
        catch (RemoteException ignored) { }
    }
}
