"""The start of a Prepare when Android asks for the notification permission (Ondevice.startService): the start is sent before the question, which is asked later,
and sent again once the answer comes or the launcher is back if the service never took the job (Ondevice.startAgain); a question the launcher's pause dropped
before it was asked is asked on resume. Reads the sources."""
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
MAIN = REPO / 'android/app/src/main/java/dev/nxnative/android'
OD = REPO / 'android/app/src/ondevice/java/dev/nxnative/android'


class PrepareStart(unittest.TestCase):
    def test_the_start_comes_before_the_notification_question(self):
        od = (OD / 'Ondevice.java').read_text(encoding='utf-8')
        start = od[od.index('void startService(Job j) {'):od.index('private final Runnable ask = ')]
        self.assertLess(start.index('a.startForegroundService(startIntent(j));'), start.index('askNotify();'), 'the start is sent first')
        self.assertNotIn('requestPermissions(', start)
        self.assertIn('startAwaited = j.file;', start)
        ask = od[od.index('private void askNotify() {'):od.index('private Intent startIntent(Job j)')]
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
        self.assertIn('a.startForegroundService(startIntent(j))', again)
        self.assertIn('"running"', again, 'a job the service took is not started again')
        self.assertRegex(od, r'void resume\(\) \{[^}]*startAgain\("[^"]+", false\);', 'the launcher back: sent again, the answer may still come')
        self.assertRegex(od, r'static void permissionResult\([^)]*\) \{[^\n]*panel\.startAgain\("[^"]+", true\);', 'the answer: the last chance')
        self.assertIn('Ondevice.permissionResult(this, request);', (MAIN / 'MainActivity.java').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
