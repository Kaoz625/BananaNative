#!/usr/bin/env python3
"""linux/appimage/launcher.py's game cards without PyQt6 or a display: a Quick pack (no shader library) is ready only while pack tools for this AppImage's shader version are there.
After an update to another shader version it offers Prepare again until they are. AppRun's own search for the tools is run on the same folders and must agree with the window."""
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[3]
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
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); self.home = Path(t.name)
        self.app, self.conf, self.pe = self.home / 'app', self.home / 'conf', self.home / 'data/banananative/packer'
        self.pack, self.nup = self.home / 'pack', self.home / f'Game [{GAME}].nup'
        for d in (self.app / 'usr/share/banananative', self.conf, self.pack, self.pe): d.mkdir(parents=True)
        self.nup.touch(); self.pack_tsv()
        p = patch.dict(os.environ); p.start(); self.addCleanup(p.stop)
        for k in ('NX_LAYER', 'DM_VK_LAYER'): os.environ.pop(k, None)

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
        self.assertEqual(m.builder_ready(), self.apprun(), 'the window and AppRun disagree on the pack tools')
        return labels[1].text(), buttons

    def apprun(self):
        """whether AppRun would start the builder: its own lines, from the source's commit to the test of what it found"""
        lines = (REPO / 'linux/appimage/AppRun').read_text().split('\n')
        a = next(n for n, l in enumerate(lines) if l.startswith('  sc=$(awk')); b = next(n for n in range(a, len(lines)) if lines[n].startswith('  if [ -n "$sc" ]'))
        r = subprocess.run(['bash', '-c', '\n'.join(lines[a:b + 1]) + '\necho yes; else echo no; fi'], env={**os.environ, 'APPDIR': str(self.app), 'XDG_DATA_HOME': str(self.home / 'data')},
                           capture_output=True, text=True, check=True)
        return {'yes': True, 'no': False}[r.stdout.strip()]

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
        self.appimage(B, NEW); self.again()


if __name__ == '__main__': unittest.main()
