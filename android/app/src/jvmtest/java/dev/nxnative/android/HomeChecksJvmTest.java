package dev.nxnative.android;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

/** Home's checks without Android (dm/tools/tests/test_android_home_checks.py): which app updates keep a kept verdict (RewriteKey.judge), and the order of the checks (CheckLine) */
public final class HomeChecksJvmTest {
    private static int n;
    static void check(boolean ok, String what) { if (!ok) throw new AssertionError(what); n++; }

    private static final String GAME = "dm/games/01/";
    private static Map<String, byte[]> tools() {
        Map<String, byte[]> t = new HashMap<>();
        for (String f : new String[] {"dm/tools/patch_nso.py", "dm/tools/ue_ui_aspect.py", RewriteKey.EQUIV + "patch_nso.py.aa", GAME + "patches.py", GAME + "game.tsv"}) t.put(f, f.getBytes());
        return t;
    }
    private static String judge(Map<String, byte[]> t) throws Exception { return RewriteKey.judge(t, new String[] {"patch_nso.py"}, GAME); }

    public static void main(String[] a) throws Exception {
        String base = judge(tools());
        Map<String, byte[]> t = tools();
        t.put("dm/games/02/game.tsv", new byte[] {1});
        t.put("dm/tools/other.py", new byte[] {1});
        check(judge(t).equals(base), "another game or a tool the check does not read: the verdict stands");
        for (String f : tools().keySet()) {
            t = tools(); t.put(f, new byte[] {1});
            check(!judge(t).equals(base), f + " changed: checked again");
            t = tools(); t.remove(f);
            check(!judge(t).equals(base), f + " gone: checked again");
        }
        t = tools(); t.put(RewriteKey.EQUIV + "patch_nso.py.bb", new byte[] {1});
        check(!judge(t).equals(base), "a new equivalent rewriter: a stale verdict may be current now");
        check(!RewriteKey.judge(tools(), new String[] {"patch_nso.py", "nso_code.py"}, GAME).equals(base), "another list of rewriter files");

        List<Runnable> turns = new ArrayList<>();
        CheckLine l = new CheckLine(turns::add);
        StringBuilder ran = new StringBuilder();
        for (String k : new String[] {"a", "b", "c", "d"}) l.add(k, () -> ran.append(k));
        turns.get(0).run();
        l.prefer("c");
        turns.get(1).run();
        turns.get(2).run();
        check(ran.toString().equals("acb"), "the preferred one goes before the others, the rest in order: " + ran);
        l.clear();
        turns.get(3).run();
        check(ran.toString().equals("acb"), "a dropped check does not run");
        l.add("e", () -> ran.append("e"));
        turns.get(4).run();
        check(ran.toString().equals("acbe"), "a check after a clear runs");
        System.out.println("ok " + n);
    }
}
