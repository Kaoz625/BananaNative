"""The start of a Prepare when Android asks for the notification permission (Ondevice.startService): the start is sent before the question, which is asked later,
and sent again once the answer comes or the launcher is back if the service never took the job (Ondevice.startAgain); a question the launcher's pause dropped
before it was asked is asked on resume. Every job whose start was sent stays outstanding until its job file is saved again (the service takes it), in a file that a launcher made again
reads (Ondevice.StartAwaited): two starts across a denied question and a recreated launcher are run on the JVM with a fake job state. Reads the sources."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
MAIN = REPO / 'android/app/src/main/java/dev/nxnative/android'
OD = REPO / 'android/app/src/ondevice/java/dev/nxnative/android'


class PrepareStart(unittest.TestCase):
    def test_the_start_comes_before_the_notification_question(self):
        od = (OD / 'Ondevice.java').read_text(encoding='utf-8')
        start = od[od.index('void startService(Job j) {'):od.index('private final Runnable ask = ')]
        self.assertLess(start.index('a.startForegroundService(startIntent(j.file.getPath()));'), start.index('askNotify();'), 'the start is sent first')
        self.assertNotIn('requestPermissions(', start)
        self.assertIn('awaited.add(j.file.getPath(), j.state(), j.updated());', start)
        ask = od[od.index('private void askNotify() {'):od.index('private Intent startIntent(String path)')]
        self.assertIn('h.postDelayed(ask, ', ask, 'the question is asked later, not in the same tick')
        self.assertIn('h.removeCallbacks(ask);', ask, 'never two questions')
        self.assertIn('private final Runnable ask = this::askNow;', od)
        self.assertRegex(od, r'void askNow\(\) \{ askPending = false;[^\n]*a\.requestPermissions\(')

    def test_a_question_pause_dropped_is_asked_on_resume(self):   # pause() empties the handler
        od = (OD / 'Ondevice.java').read_text(encoding='utf-8')
        self.assertIn('h.removeCallbacksAndMessages(null);', od[od.index('void pause() {'):])
        self.assertRegex(od, r'void resume\(\) \{[^}]*if \(askPending\) askNotify\(\);')

    def test_the_start_is_sent_again_if_the_job_did_not_start(self):
        od = (OD / 'Ondevice.java').read_text(encoding='utf-8')
        again = od[od.index('void startAgain(String why, boolean answered) {'):]
        again = again[:again.index('\n        }\n')]
        self.assertIn('awaited.again(', again, 'every outstanding job, not only the last one')
        self.assertIn('a.startForegroundService(startIntent(w.getKey())); if (answered) awaited.drop(w.getKey());', again, 'sent again after the answer: done with')
        self.assertIn('"running"', start_awaited(od), 'a job the service took is not started again')
        self.assertRegex(od, r'void resume\(\) \{[^}]*startAgain\("[^"]+", false\);', 'the launcher back (also a launcher made again): sent again, kept until taken')
        self.assertRegex(od, r'static void permissionResult\([^)]*\) \{[^\n]*panel\.startAgain\("[^"]+", true\);', 'the answer, yes or no: sent again, then done with')
        self.assertIn('awaited = new StartAwaited(new File(a.getFilesDir(), ', od, 'kept on disk, not in the activity')
        self.assertIn('Ondevice.permissionResult(this, request);', (MAIN / 'MainActivity.java').read_text(encoding='utf-8'))


def start_awaited(od):
    """Ondevice.StartAwaited's source, from its first line to its closing brace"""
    i = od.index('    static final class StartAwaited {')
    depth = 0
    for k in range(od.index('{', i), len(od)):
        depth += {'{': 1, '}': -1}.get(od[k], 0)
        if depth == 0:
            return od[i:k + 1]
    raise AssertionError('StartAwaited has no end')


LOG = '''package android.util;
public final class Log { public static int w(String t, String m) { return 0; } public static int w(String t, String m, Throwable e) { return 0; } }
'''
DRIVER = '''package dev.nxnative.android;
import java.io.File;
import java.util.*;
public final class Driver {
    static int n;
    static void check(boolean ok, String what) { if (!ok) throw new AssertionError(what); n++; }
    static Map<String, String> job = new HashMap<>();   // the fake job files: path -> key(state, updated); absent = gone
    static long clock = 1000;
    static void save(String path, String state) { job.put(path, Holder.StartAwaited.key(state, ++clock)); }   // Job.save: a new save time each time
    static void sent(Holder.StartAwaited w, String path) { String k = job.get(path); w.add(path, k.substring(0, k.indexOf('\\t')), Long.parseLong(k.substring(k.indexOf('\\t') + 1))); }
    public static void main(String[] args) throws Exception {
        File store = new File(args[0], "prepare_start_awaited.tsv");
        String a = new File(args[0], "a/job.json").getPath(), b = new File(args[0], "b/job.json").getPath();
        // Prepare A, then Prepare B before the notification question's answer; A's start was lost, B's too
        Holder.StartAwaited w = new Holder.StartAwaited(store);
        save(a, "pending"); sent(w, a);
        save(b, "pending"); sent(w, b);
        // the answer: no (denied). Both are sent again: B did not replace A
        check(w.again(job::get).keySet().equals(new LinkedHashSet<>(List.of(a, b))), "denied: A and B both sent again");
        check(w.again(job::get).size() == 2, "and again on the next resume, until the service takes them");
        // the launcher made again (a rotation): the new one reads the file and sends both again
        w = new Holder.StartAwaited(store);
        check(w.paths().equals(new LinkedHashSet<>(List.of(a, b))), "a launcher made again still has A and B");
        check(w.again(job::get).size() == 2, "and sends both again");
        // the service takes B (queued): B is done with, A still goes out
        save(b, "queued");
        check(w.again(job::get).keySet().equals(Set.of(a)), "B taken: only A sent again");
        w = new Holder.StartAwaited(store);
        check(w.paths().equals(Set.of(a)), "B dropped on disk too");
        // the service takes A (running): nothing left, the file goes
        save(a, "running");
        check(w.again(job::get).isEmpty() && !store.exists(), "A taken: nothing outstanding, no file");
        // a job saved again in the same state (Retry of a failed job that fails again, a pause): taken, never started again
        String c = new File(args[0], "c/job.json").getPath(), d = new File(args[0], "d/job.json").getPath(), e = new File(args[0], "e/job.json").getPath(),
               f = new File(args[0], "f/job.json").getPath();
        save(c, "failed"); save(d, "paused"); save(e, "pending"); save(f, "pending");
        sent(w, c); sent(w, d); sent(w, e); sent(w, f); sent(w, e);
        check(w.paths().size() == 4, "one entry a job");
        check(w.again(job::get).size() == 4, "all four still as they were");
        save(c, "failed"); save(d, "paused"); save(e, "done"); job.remove(f);
        check(w.again(job::get).isEmpty() && new Holder.StartAwaited(store).paths().isEmpty(), "saved again (failed, paused), done, gone: dropped");
        // the answer came and both starts went out again (Panel.startAgain drops each one sent): a resume sends nothing more, also when the service saved no job
        // file (it had the job queued already, or its save failed), and a launcher made again has nothing either
        String g = new File(args[0], "g/job.json").getPath(), k = new File(args[0], "k/job.json").getPath();
        save(g, "pending"); save(k, "pending"); sent(w, g); sent(w, k);
        Map<String, String> answer = w.again(job::get);
        check(answer.keySet().equals(new LinkedHashSet<>(List.of(g, k))), "the answer: both sent again");
        for (String p : answer.keySet()) w.drop(p);
        check(w.again(job::get).isEmpty() && !store.exists(), "after the answer's starts, job files unchanged: nothing sent again on a resume, no file");
        check(new Holder.StartAwaited(store).paths().isEmpty(), "a launcher made again: nothing outstanding");
        w.drop(g);
        check(!store.exists(), "a drop of a job not outstanding changes nothing");
        System.out.println("ok " + n);
    }
}
'''


@unittest.skipUnless(shutil.which('javac') and shutil.which('java'), 'no JDK')
class StartAwaitedJvm(unittest.TestCase):
    def test_two_starts_across_a_denied_question_and_a_launcher_made_again(self):
        od = (OD / 'Ondevice.java').read_text(encoding='utf-8')
        imports = ''.join(l + '\n' for l in re.findall(r'^import java\.[\w.]+;$', od, re.M))
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / 'src/android/util').mkdir(parents=True)
            (d / 'src/android/util/Log.java').write_text(LOG, encoding='utf-8')
            (d / 'src/Holder.java').write_text('package dev.nxnative.android;\n' + imports + 'final class Holder {\n' + start_awaited(od) + '\n}\n', encoding='utf-8')
            (d / 'src/Driver.java').write_text(DRIVER, encoding='utf-8')
            (d / 'run').mkdir()
            subprocess.run(['javac', '-Xlint:all', '-Werror', '-d', str(d / 'classes'), str(d / 'src/android/util/Log.java'), str(d / 'src/Holder.java'), str(d / 'src/Driver.java')],
                           check=True, capture_output=True, text=True)
            r = subprocess.run(['java', '-cp', str(d / 'classes'), 'dev.nxnative.android.Driver', str(d / 'run')], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertTrue(r.stdout.startswith('ok '), r.stdout)


if __name__ == '__main__':
    unittest.main()
