"""A controller through the launcher's levels (MainActivity): A goes in, B goes out to the row it came from, and Home is kept behind a page instead of built again"""
import re
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[3] / 'android/app/src/main/java/dev/nxnative/android'


def body(src, head):
    i = src.index(head)
    return src[i:src.index('\n    }\n', i)]


class Navigation(unittest.TestCase):
    def setUp(self):
        self.main = (SRC / 'MainActivity.java').read_text(encoding='utf-8')

    def test_home_is_kept(self):
        b = body(self.main, '    private void build() {')
        self.assertLess(b.index('homeKeep(frame)'), b.index('frame.removeViewAt(1)'), 'kept before its views leave the frame')
        self.assertLess(b.index('homeBack(frame)'), b.index('buildHome(content)'))
        self.assertIn('if (gameBox == null) { homeStale = true; return; }', self.main, 'a refresh while a page covers Home is not lost')
        self.assertIn('homeStale = true;', body(self.main, '    @Override public void onConfigurationChanged'))

    def test_home_signature(self):   # what a game reads when it runs does not build Home again; the order, layout, names and edition do
        p = (SRC / 'Prefs.java').read_text(encoding='utf-8')
        off = re.search(r'GAME_SETTINGS = \{(.*?)\};', p, re.S)[1] + re.search(r'addAll\(NOT_ON_HOME, (.*?)\);', p)[1]
        for k in ('fps_cap', 'gpu_driver', 'hold60', 'volume'): self.assertIn(f'"{k}"', off)
        for k in ('home_sort', 'game_order', 'edition_program1', 'env', 'layer_build', 'show_experimental'): self.assertNotIn(f'"{k}"', off)

    def test_buttons_under_the_row(self):   # Down goes to Play, Up to the selected game, and sideways never to another game
        b = body(self.main, '    private void aboutFocus(')
        for w in ('selectedTile.setNextFocusDownId(goId)', 'setNextFocusUpId(selectedTile.getId())', 'setNextFocusLeftId', 'setNextFocusRightId'): self.assertIn(w, b)

    def test_top_row(self):   # its buttons are one line, and Down goes to the selected game
        b = body(self.main, '    private void topFocus() {')
        for w in ('setNextFocusLeftId', 'setNextFocusRightId', 'setNextFocusDownId(down ? selectedTile.getId()'): self.assertIn(w, b)
        self.assertIn('topFocus();', body(self.main, '    void selectTile(View t, boolean centre) {'))

    def test_pencil(self):   # a controller reaches a player's page
        u = (SRC / 'UsersUi.java').read_text(encoding='utf-8')
        self.assertIn('f.setNextFocusDownId(pen.getId());', u)
        self.assertIn('pen.setNextFocusUpId(f.getId());', u)

    def test_dialogs_open_with_a_focus(self):   # the frame shows from the start, on the safe button when there are only buttons
        p = (SRC / 'PadFocus.java').read_text(encoding='utf-8')
        self.assertLess(p.index('onWindowFocusChanged(boolean on)'), p.index('v.post(() -> start(d, v));'))
        self.assertIn('requestFocusFromTouch()', body(p, '    private static void start('))   # the dialog's window starts in touch mode
        for h in ('    @Override public boolean dispatchKeyEvent(', '    @Override public boolean dispatchTouchEvent('): self.assertIn('PadFocus.used(e);', body(self.main, h))
        self.assertLess(body(p, '    private static void start(').index('BUTTON_NEGATIVE'), body(p, '    private static void start(').index('BUTTON_POSITIVE'))

    def test_levels(self):
        self.assertIn('!paneLeave()) onBackPressed()', self.main, 'B leaves the rows for the list before it leaves the page')
        self.assertIn('a.paneEnter(v, i2 == sel)', (SRC / 'GameSettings.java').read_text(encoding='utf-8'))
        self.assertIn('paneEnter(v, i == settingsGroup)', self.main)
        for opens, closes in (('    void openAdvanced(', '    private void closeAdvanced('), ('    void usersEdit(', '    void usersBack(')):
            i, j = self.main.index(opens), self.main.index(closes)
            self.assertIn('placePush();', self.main[i:j])
            self.assertIn('placePop();', self.main[j:j + 160])
        for page in ('    void page(boolean settings) {', '    void gameSettings(Game g) {', '    private void openUsers() {'): self.assertIn('places.clear();', body(self.main, page))


if __name__ == '__main__':
    unittest.main()
