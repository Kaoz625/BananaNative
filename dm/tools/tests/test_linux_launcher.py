#!/usr/bin/env python3
"""linux/appimage/launcher.py's game cards without PyQt6 or a display: a Quick pack (no shader library) is ready only while pack tools for this AppImage's shader version are there.
After an update to another shader version it offers Prepare again until they are. The real AppRun starts the same pack with a host that only writes down what it was given, and must agree
with the window: what it refuses to start has no Play button. Also: the settings Prepare gives the builder, one layer folder for all of them, and stopping a Prepare."""
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[3]
if sys.platform != 'linux': raise unittest.SkipTest('a Linux tool')   # (/proc, fcntl)
sys.path.insert(0, str(REPO / 'linux/appimage'))
GAME, OLD, NEW = '0400C3F00006E000', '0123456789ab', 'ba9876543210'
A, B = 'a' * 40, 'b' * 40   # the commits of two AppImages


class Widget:
    """stands in for every Qt class: keeps its text, takes any other call"""
    def __init__(self, text='', *_): self._text = text if isinstance(text, str) else ''
    def setText(self, t): self._text = t
    def text(self): return self._text
    def __getattr__(self, name):
        if name.startswith('__'): raise AttributeError(name)
        return Widget()   # (a method or a signal: both are called or asked for more)
    def __call__(self, *a, **k): return Widget()


class Anything(type):
    def __getattr__(cls, name): return Widget()


class Qt(Widget, metaclass=Anything): pass


def load(appdir, home, conf):
    qt = {n: types.ModuleType(n) for n in ('PyQt6', 'PyQt6.QtCore', 'PyQt6.QtGui', 'PyQt6.QtWidgets')}
    for m in qt.values(): m.__getattr__ = lambda name: Qt
    env = {'NX_APPDIR': str(appdir), 'NX_CONF': str(conf), 'HOME': str(home), 'XDG_DATA_HOME': str(home / 'data')}
    spec = importlib.util.spec_from_file_location('linux_launcher', REPO / 'linux/appimage/launcher.py')
    assert spec and spec.loader
    m = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, qt), patch.dict(os.environ, env): spec.loader.exec_module(m)
    return m


class Cards(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(prefix='nx test '); self.addCleanup(t.cleanup); self.home = Path(t.name)   # (a path with a space)
        self.app, self.conf, self.pe = self.home / 'app', self.home / 'cfg/banananative', self.home / 'data/banananative/packer'
        self.pack, self.nup = self.home / 'pack', self.home / f'Game [{GAME}].nup'
        for d in (self.app / 'usr/share/banananative', self.app / 'usr/bin', self.conf, self.pack, self.pe): d.mkdir(parents=True)
        self.nup.touch(); self.pack_tsv(); shutil.copy(REPO / 'linux/appimage/layer_watch.py', self.app / 'usr/share/banananative')
        host = self.app / f'usr/bin/nxhost_{GAME}'; host.write_text(f'#!/bin/sh\necho "$DM_VK_LAYER_DIR" > "{self.home}/started"\n'); host.chmod(0o755)
        p = patch.dict(os.environ); p.start(); self.addCleanup(p.stop)
        for k in [k for k in os.environ if k.startswith(('NX_', 'DM_'))] + ['DISPLAY', 'WAYLAND_DISPLAY', 'APPIMAGE']: os.environ.pop(k, None)

    def pack_tsv(self, library=None):
        (self.pack / 'pack.tsv').write_text(f'title_id\t{GAME}\nname\tGame\n' + (f'shaders\tshaders/v-{library}/dmsh_vk.lib\n' if library else ''))

    def appimage(self, commit, chain):
        (self.app / 'usr/share/banananative/source').write_text(f'commit {commit}\nurl https://example.invalid\nversion 1\nchain {chain}\n')

    def tools(self, commit, chain, suffix=''):
        d = self.pe / f'src-{commit[:12]}{suffix}'
        for f, text in (('dm/gfx/tools/shader_layer.py', ''), ('dm/gfx/nvn/dmsh_chain_vk.h', f'#define DMSH_VK_CHAIN "{chain}"\n')):
            (d / f).parent.mkdir(parents=True, exist_ok=True); (d / f).write_text(text)
        for f in ('venv/bin/python', 'dotnet/dotnet'):
            (self.pe / f).parent.mkdir(parents=True, exist_ok=True); (self.pe / f).touch(); (self.pe / f).chmod(0o755)
        return d

    def card(self):
        """(the card's state, its buttons)"""
        m = load(self.app, self.home, self.conf); labels, buttons = [], []
        def label(t=''): w = Widget(t); labels.append(w); return w
        def button(t): buttons.append(t); return Widget(t)
        with patch.object(m, 'QLabel', label), patch.object(m, 'QPushButton', button), patch.object(m, 'pack_dirs', lambda: [str(self.pack)]), \
             patch.object(m, 'nup_files', lambda: [str(self.nup)]):
            m.Window.card(types.SimpleNamespace(busy=None, in_steam=[]), GAME, m.games()[GAME], True, m.SRC['chain'])
        self.details = labels[2].text(); self.layer = m.layer_dir(GAME, str(self.pack)); r = self.apprun()
        self.assertEqual('Play' in buttons, (self.home / 'started').exists(), r.stderr)
        self.said = r.stderr
        return labels[1].text(), buttons

    def apprun(self):
        """the real AppRun with this pack, as Steam starts it; the host it starts notes the layer folder it was given"""
        (self.home / 'started').unlink(missing_ok=True); shutil.rmtree(self.home / 'data/banananative' / GAME, ignore_errors=True)
        return subprocess.run(['sh', str(REPO / 'linux/appimage/AppRun'), str(self.pack), str(self.nup)], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30,
                              env={**os.environ, 'APPDIR': str(self.app), 'HOME': str(self.home), 'XDG_DATA_HOME': str(self.home / 'data'), 'XDG_CONFIG_HOME': str(self.home / 'cfg'),
                                   'NX_GOVERNOR': '0', 'NX_LAYER_MIN_MB': str(1 << 30)})   # (no build starts: the watcher only ends with the host)

    def ready(self):
        state, buttons = self.card()
        self.assertTrue(state.startswith('Ready to play'), state); self.assertIn('Play', buttons)

    def again(self):
        state, buttons = self.card()
        self.assertTrue(state.startswith('Needs preparing again'), state); self.assertIn('Prepare again', buttons); self.assertNotIn('Play', buttons)

    def test_an_update_to_another_shader_version(self):
        self.appimage(A, OLD); self.tools(A, OLD); self.ready()
        self.appimage(B, NEW); self.again()   # the old AppImage's tools build the old version's shaders
        self.tools(B, NEW); self.ready()      # Prepare again downloaded the new ones

    def test_an_update_with_the_same_shader_version(self):
        self.tools(A, OLD); self.appimage(B, OLD); self.ready()

    def test_an_unfinished_download_is_no_builder(self):
        self.tools(A, OLD); self.tools(B, NEW, '.part'); self.appimage(B, NEW); self.again()

    def test_tools_that_are_not_complete(self):
        self.appimage(A, OLD); self.again()   # never downloaded
        for gone in ('venv', 'dotnet', f'src-{A[:12]}/dm/gfx/tools'):
            with self.subTest(gone=gone): self.tools(A, OLD); self.ready(); shutil.rmtree(self.pe / gone); self.again()

    def test_a_pack_with_its_shaders_needs_no_builder(self):
        self.pack_tsv(library=OLD); self.appimage(A, OLD); self.ready()
        os.environ['NX_LAYER'] = '0'; self.ready(); del os.environ['NX_LAYER']
        os.environ['NX_LAYER_MAX_MB'] = '0'; self.ready(); del os.environ['NX_LAYER_MAX_MB']

    def test_settings_that_leave_the_shaders_unbuilt(self):
        self.appimage(A, OLD); self.tools(A, OLD); self.ready()
        for line in ('NX_LAYER=0', 'DM_VK_LAYER=0', 'NX_LAYER_MAX_MB=0'):
            for f in (f'{GAME}.env', 'settings.env'):
                with self.subTest(line=line, f=f):
                    (self.conf / f).write_text(line + '\n'); state, buttons = self.card(); (self.conf / f).unlink()
                    self.assertTrue(state.startswith('Needs its shaders'), state); self.assertEqual(buttons[0], 'Build all shaders'); self.assertIn('choose Build all shaders', self.said)
        (self.conf / 'settings.env').write_bytes(b'NX_LAYER=0\r\n'); self.assertTrue(self.card()[0].startswith('Needs its shaders'))   # (a file saved on Windows)
        (self.conf / 'settings.env').write_text('NX_LAYER_MAX_MB=0\n'); (self.conf / f'{GAME}.env').write_text('NX_LAYER_MAX_MB=100\n'); self.ready()   # (the game's file wins)

    def test_a_zero_limit_with_shaders_built_before(self):
        self.appimage(A, OLD); self.tools(A, OLD); own = self.home / 'own layer'; os.environ.update(DM_VK_LAYER_DIR=str(own), NX_LAYER_MAX_MB='0')
        (own / f'lib/v-{OLD}').mkdir(parents=True); (own / f'lib/v-{OLD}/dmsh_vk.lib').touch(); self.ready(); self.assertIn('no more shaders are built', self.card()[0])

    def test_one_layer_folder_for_the_host_the_builder_and_the_window(self):
        self.appimage(A, OLD); self.tools(A, OLD); own = self.home / 'own layer'
        def same(folder): self.ready(); self.assertEqual((self.layer, (self.home / 'started').read_text().strip()), (str(folder), str(folder)))
        same(self.home / 'data/banananative' / GAME / 'temp/shader_layer')
        (self.conf / f'{GAME}.env').write_text(f'DM_VK_LAYER_DIR={own}/\n'); same(own)
        log, end = self.home / 'data/banananative/launcher.log', time.time() + 10
        while time.time() < end and f'folder {own})' not in log.read_text(): time.sleep(0.05)
        self.assertIn(f'folder {own})', log.read_text())   # the watcher AppRun started
        (own / 'req').mkdir(); (own / 'req' / ('1' * 16 + '.ctl')).touch(); self.card(); self.assertIn('1 waiting', self.details)
        (self.conf / f'{GAME}.env').write_text('DM_VK_LAYER_DIR=in-pack\n'); same(self.pack / 'in-pack')
        os.environ['DM_VK_LAYER_DIR'] = str(self.home / 'exported'); same(self.home / 'exported')

    def test_a_failed_build_is_on_the_card(self):
        self.appimage(A, OLD); self.tools(A, OLD); own = self.home / 'own'; own.mkdir(); os.environ['DM_VK_LAYER_DIR'] = str(own)
        (own / f'.failed-{OLD}').write_text('a build ended with exit 1: <x>\n'); self.ready(); self.assertIn('exit 1: &lt;x&gt;', self.details)

    def prepare(self, tool):
        """a Quick Prepare's script, with the given stand-in for layer_watch.py → (the window, the script's output)"""
        src = self.tools(A, OLD); (src / 'linux/tools').mkdir(parents=True, exist_ok=True); p = src / 'linux/tools/linux-pack.sh'
        p.write_text('#!/bin/sh\nwhile [ "$1" != --out ]; do shift; done; last=$2; mkdir -p "$last"; printf "romfs\\tbase:update/1/romfs\\n" > "$last/pack.tsv"\n'); p.chmod(0o755)
        (src / 'dm/games' / GAME).mkdir(parents=True, exist_ok=True); (src / 'dm/games' / GAME / 'shader_first.tsv').touch()
        (self.app / 'usr/share/banananative/layer_watch.py').write_text(tool); m = load(self.app, self.home, self.conf); got = []
        w = types.SimpleNamespace(src=str(src), out=str(self.home / 'out'), full=False, busy=GAME, nup=str(self.nup), log=str(self.home / 'log'), bar=Widget(), step=Widget(), pack_done=None,
                                  start=lambda script, done: got.append(script))
        m.Window.run_pack(w); return m, w, got[0]

    def test_prepare_gives_the_builder_the_settings_in_force(self):
        self.appimage(A, OLD)
        (self.conf / 'settings.env').write_text('NX_LAYER_MIN_MB=1\nNX_LAYER_STOP_MB=2\nNX_LAYER_MAX_MB=3\nDM_VK_LAYER_DIR=/every\n')
        (self.conf / f'{GAME}.env').write_text(f'NX_LAYER_STOP_MB=20\nNX_LAYER_MAX_MB=30\nDM_VK_LAYER_DIR={self.home}/it\'s mine\n'); os.environ['NX_LAYER_MAX_MB'] = '300'
        _, _, script = self.prepare("import os, sys\nprint(*(os.environ['NX_LAYER_' + k + '_MB'] for k in ('MIN', 'STOP', 'MAX')), sys.argv[sys.argv.index('--root') + 1], sep='|')\n")
        r = subprocess.run(['sh', '-c', script], capture_output=True, text=True); self.assertIn(f"1|20|300|{self.home}/it's mine\n", r.stdout, r.stderr)

    def test_a_layer_folder_inside_the_pack_outlives_a_prepare(self):
        self.appimage(A, OLD); m, w, _ = self.prepare(''); w.refresh = lambda: None; w.starter_failed = False; os.environ['NX_LAUNCHER_YES'] = '1'
        (self.home / 'link').symlink_to(self.home)
        for folder in ('a/layer', str(self.home / 'out/layer'), str(self.home / 'link/out/linked')):
            with self.subTest(folder=folder):
                os.environ['DM_VK_LAYER_DIR'] = folder; w.busy = GAME; w.logf = open(os.devnull, 'w'); lay = Path(m.layer_dir(GAME, w.out)); lay.mkdir(parents=True); (lay / 'built').touch()
                (self.home / 'out.new').mkdir(exist_ok=True); (self.home / 'out.new/pack.tsv').write_text('name\tNew\n')
                with patch.object(m, 'SELF', 'true'), patch('builtins.print'): m.Window.pack_done(w, True)
                self.assertTrue((lay / 'built').exists()); self.assertTrue((self.home / 'out/pack.tsv').exists()); self.assertFalse((self.home / 'out.old').exists())

    def test_links_in_a_pack_go_along_and_what_they_lead_to_stays(self):
        self.appimage(A, OLD); m, w, _ = self.prepare(''); w.refresh = lambda: None; w.starter_failed = False; os.environ['NX_LAUNCHER_YES'] = '1'
        for link, to, folder in (('layer', 'sd/layer', 'layer'), ('a', 'sd', 'a/layer')):
            with self.subTest(link=link):
                shutil.rmtree(self.home / 'sd', ignore_errors=True); (self.home / 'sd/layer').mkdir(parents=True); (self.home / 'sd/layer/built').touch()
                (self.home / 'out').mkdir(exist_ok=True); (self.home / 'out' / link).symlink_to(self.home / to); os.environ['DM_VK_LAYER_DIR'] = folder
                for _ in range(2):
                    (self.home / 'out.new').mkdir(exist_ok=True); (self.home / 'out.new/pack.tsv').write_text('name\tNew\n'); w.busy = GAME; w.logf = open(os.devnull, 'w')
                    with patch.object(m, 'SELF', 'true'), patch('builtins.print'): m.Window.pack_done(w, True)
                    self.assertTrue((self.home / 'out' / folder / 'built').exists()); self.assertTrue((self.home / 'out' / link).is_symlink()); self.assertTrue((self.home / 'sd/layer/built').exists())

    def test_a_linked_pack_is_prepared_where_it_leads(self):
        self.appimage(A, OLD); self.tools(A, OLD); m = load(self.app, self.home, self.conf); os.environ['NX_LAUNCHER_YES'] = '1'
        (self.home / 'sd').mkdir(); Path(m.PACKS).mkdir(parents=True); (Path(m.PACKS) / GAME).symlink_to(self.home / 'sd'); w = types.SimpleNamespace(refresh=lambda: None, run_tools=lambda: None, step=Widget(), bar=Widget())
        with patch.object(m.shutil, 'which', lambda t: t), patch.object(m.subprocess, 'run', lambda *a, **k: types.SimpleNamespace(returncode=1)): m.Window.prepare(w, str(self.nup), full=True)
        self.assertEqual(w.out, str(self.home / 'sd'))

    def test_prepare_passes_a_failure_on(self):
        self.appimage(A, OLD)
        for code, line in ((0, ''), (75, 'stage: the first shaders were not built now'), (1, 'starter shaders failed')):
            with self.subTest(code=code):
                out = subprocess.run(['sh', '-c', self.prepare(f'import sys; sys.exit({code})')[2]], capture_output=True, text=True); self.assertEqual(out.returncode, 0)
                self.assertIn(line, out.stdout); self.assertEqual('failed' in out.stdout, code == 1)

    def test_stop_and_close_end_everything_a_prepare_started(self):
        """a tool in a session of its own (as layer_watch.py and the packer start theirs), under a shell: gone when stop and closeEvent return, and the lock is free"""
        self.appimage(A, OLD); m = load(self.app, self.home, self.conf); box = types.SimpleNamespace(StandardButton=types.SimpleNamespace(Yes=1), question=lambda *a: 1)
        tool = self.home / 'tool.py'
        tool.write_text("import fcntl, os, signal, subprocess, sys, time\nl = open(sys.argv[1] + '/lock', 'w'); fcntl.flock(l, fcntl.LOCK_EX)\n"
                        "c = subprocess.Popen(['sleep', '60'], start_new_session=True)\nopen(sys.argv[1] + '/pid', 'w').write(str(c.pid))\n"
                        "def end(*a): time.sleep(0.5); c.terminate(); c.wait(); os._exit(0)\nsignal.signal(signal.SIGTERM, end)\nwhile True: time.sleep(1)\n")
        for how in ('stop', 'closeEvent'):
            with self.subTest(how=how):
                (self.home / 'pid').unlink(missing_ok=True); (self.home / 'out.new').mkdir()
                p = subprocess.Popen(['setsid', '-w', 'sh', '-c', f'"{sys.executable}" "{tool}" "{self.home}"; true'])
                end = time.time() + 10
                while time.time() < end and not ((self.home / 'pid').exists() and (self.home / 'pid').read_text()): time.sleep(0.02)
                child = int((self.home / 'pid').read_text())
                def wait(ms, p=p):
                    try: p.wait(ms / 1000)
                    except subprocess.TimeoutExpired: pass
                w = types.SimpleNamespace(out=str(self.home / 'out'), busy=GAME, refresh=lambda: None, starter=True, proc=types.SimpleNamespace(finished=Widget(), processId=lambda p=p: p.pid, waitForFinished=wait))
                w.stop_now = lambda w=w: m.Window.stop_now(w)
                with patch.object(m, 'QMessageBox', box): getattr(m.Window, how)(*([w] if how == 'stop' else [w, Widget()]))
                self.assertIsNone(w.proc); self.assertFalse(m.groups_alive({child, p.pid})); self.assertFalse((self.home / 'out.new').exists())
                with open(self.home / 'lock', 'w') as f:
                    import fcntl
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_stop_waits_long_only_for_the_first_shaders(self):
        self.appimage(A, OLD); m = load(self.app, self.home, self.conf)
        p = subprocess.Popen(['setsid', '-w', 'sh', '-c', f'trap "" TERM; echo > "{self.home}/up"; while :; do sleep 0.1; done'])
        while not (self.home / 'up').exists(): time.sleep(0.02)
        w = types.SimpleNamespace(out=str(self.home / 'out'), starter=False, proc=types.SimpleNamespace(finished=Widget(), processId=lambda: p.pid, waitForFinished=lambda ms: p.poll()))
        t = time.monotonic(); m.Window.stop_now(w); self.assertLess(time.monotonic() - t, 5); p.wait(5); self.assertFalse(m.groups_alive({p.pid}))

    def test_a_library_of_an_older_version(self):
        self.pack_tsv(library=OLD); self.appimage(B, NEW); m = load(self.app, self.home, self.conf)
        self.assertFalse(m.kept_library(GAME, {'pack': str(self.pack), 'shaders': 'x'}, NEW))


if __name__ == '__main__': unittest.main()
