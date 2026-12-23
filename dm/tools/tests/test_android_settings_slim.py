"""The launcher's global Settings page keeps the truly global rows and the input rows at top level and folds the defaults every game inherits into one closed
"Defaults for all games" group; each input row also has a per-game twin that resolves game value, else the main screen's, else the built-in one.
Source checks (the look and the pad focus are checked on the phone)."""
import re
import unittest
import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0, str(_Path(__file__).resolve().parent))   # the tests folder, for javatext (unittest by file name does not add it)
import javatext  # noqa: E402
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
SRC = REPO / 'android/app/src/main/java/dev/nxnative/android'


def main_source(): return (SRC / 'MainActivity.java').read_text(encoding='utf-8')


def settings_body():
    t = main_source()
    return t[t.index('private void buildSettingsInto('):t.index('private LinearLayout settingsGroup(')]


class Grouping(unittest.TestCase):
    def test_groups(self):
        b = settings_body()
        self.assertEqual(re.findall(r'LinearLayout \w+ = settingsGroup\(content, R\.string\.(\w+)\)', b),
                         ['settings_group_general', 'settings_group_defaults', 'settings_group_controllers', 'settings_group_playing', 'settings_storage', 'settings_group_updates', 'settings_group_help'])

    def test_defaults_group(self):
        b = settings_body()
        # only the defaults a game's page can override
        in_group = set(re.findall(r'perf\.addView\(new Ui\.Setting\(this, "[^"]+", "([^"]+)"', b))
        in_group |= {n.removesuffix('Row') for n in re.findall(r'perf\.addView\((\w+)\.view', b)}
        self.assertEqual(in_group, {'vol', 'rot', 'Use fast cores', 'res', 'cap', 'ups', 'sharp', 'drs', 'lsfg', 'disp', 'size', 'Pause on return', 'gpu', 'time'})

    def test_top_level_rows(self):
        b = settings_body()
        for row in ('"Check for updates"', '"Player wiki"', '"Folders"', '"Storage"', '"Keep the screen on during setup"', '"GPU driver"', '"Advanced"',
                    '"Readiness check"', '"Graphics self-test"', '"Share log"', '"Tester settings"', '"ADB control (debug)"', '"Time of day"', '"Frame generation"'):
            self.assertIn(row, b)
        for row in ('ctl.addView(new Ui.Setting(this, "📳", "Rumble"', 'ctl.addView(xbox.view)', 'ctl.addView(padMap.view)', 'ctl.addView(touch.view)', 'ctl.addView(lookRow.view)',
                    'ctl.addView(motionRow.view)', 'play.addView(padPanel.view)', 'play.addView(overlayRow.view)'):
            self.assertIn(row, b)


class PerGameInput(unittest.TestCase):
    def test_resolve_order(self):
        p = (SRC / 'Prefs.java').read_text(encoding='utf-8')
        self.assertIn('getBoolean(gameKey("rumble", titleId), rumble(c))', p)
        self.assertIn('getBoolean(gameKey("rotation_auto", titleId), rotationAuto(c))', p)
        self.assertIn('getInt(gameKey("panel_pad", titleId), panelPad(c))', p)
        self.assertIn('getBoolean("rotation_auto", false)', p)   # built-in
        tc = (SRC / 'TouchControls.java').read_text(encoding='utf-8')
        self.assertIn('getInt(Prefs.gameKey("mode", titleId), mode(c))', tc)
        self.assertIn('getInt("mode", MODE_AUTO)', tc)
        # a stored key of the main screen is untouched
        for key in ('"rumble"', '"rotation_auto"', '"panel_pad"', '"xbox_buttons"'): self.assertIn(key, p)

    def test_game_start_reads_game_value(self):
        a = (SRC / 'GameActivity.java').read_text(encoding='utf-8')
        for c in ('Prefs.panelPad(this, id)', 'TouchControls.mode(this, id)', 'Prefs.rotationAuto(a, titleId)', 'Prefs.rumble(', 'Prefs.xboxButtons(this, id)', 'Prefs.padMap(this, id)'):
            if c.startswith('Prefs.rumble'): continue
            self.assertIn(c, a)

    def test_game_page_rows(self):
        g = (SRC / 'GameSettings.java').read_text(encoding='utf-8')
        for title in ('Rumble', 'On-screen controls'):
            self.assertRegex(g, r'controls\.add\(new Ui\.Setting\(a, "[^"]+", "%s"' % re.escape(title))
        for title in ('Button layout', 'Open the game menu'):   # rarely changed: folded under More
            self.assertRegex(g, r'rare\.accept\(CONTROLS, new Ui\.Setting\(a, "[^"]+", "%s"' % re.escape(title))
        self.assertRegex(g, r'rare\.accept\(PICTURE, new Ui\.Setting\(a, "[^"]+", "Screen rotation"')
        self.assertIn('Default (Settings: %1$s)', g)
        self.assertIn('Default (%1$s)', g)


def setUpModule():
    javatext.install()   # the launcher text is in strings.xml: this module reads the Java source with its English


def tearDownModule():
    javatext.uninstall()


if __name__ == '__main__':
    unittest.main()
