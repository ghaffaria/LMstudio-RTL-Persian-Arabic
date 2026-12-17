"""Transaction tests against disposable mock .app bundles; never mutate real LM Studio."""
import importlib.util
import json
from pathlib import Path
import plistlib
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('rtl_manager', Path(__file__).with_name('manager.py'))
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)


class ManagerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.app = Path(self.tmp.name) / 'LM Studio.app'
        self.state = Path(self.tmp.name) / 'state'
        self.root = self.app / 'Contents/Resources/app'
        self.renderer = self.root / '.webpack/renderer'
        self.renderer.mkdir(parents=True)
        self.info = {'CFBundleIdentifier': 'ai.elementlabs.lmstudio', 'CFBundleShortVersionString': '0.4.99', 'CFBundleVersion': '1'}
        self.write_info()
        (self.root / 'package.json').write_text(json.dumps({'name': 'lm-studio', 'main': './.webpack/main/index.js'}))
        self.html = b'<!doctype html><html><head><title>New version</title></head><body><div id="root"></div><script src="main_window.js"></script></body></html>'
        (self.renderer / 'index.html').write_bytes(self.html)
        (self.renderer / 'main_window.js').write_text('// markdown-body data-message-index aria-label Chat input')
        mock = patch.object(tool, 'running', return_value=[])
        self.running = mock.start()
        self.addCleanup(mock.stop)

    def write_info(self):
        (self.app / 'Contents/Info.plist').write_bytes(plistlib.dumps(self.info))

    def snapshot(self):
        return {p.name: p.read_bytes() for p in self.renderer.iterdir()}

    def install(self):
        return tool.install(self.app, self.state)

    def test_roundtrip_exact_and_no_duplicate(self):
        before = self.snapshot()
        result = self.install()
        self.assertTrue(tool.check(self.app, self.state)['patch_present'])
        self.assertEqual(self.install()['result'], 'already_installed')
        self.assertEqual(len(tool.manifests(self.state)), 1)
        self.assertEqual((self.renderer / 'index.html').read_text().count(tool.TAG), 1)
        self.assertEqual(tool.restore(self.app, self.state)['result'], 'restored')
        self.assertEqual(before, self.snapshot())
        self.assertTrue(Path(result['backup']).exists())

    def test_running_blocks_all_writes(self):
        before = self.snapshot()
        self.running.return_value = [123]
        with self.assertRaises(tool.Refused):
            self.install()
        self.assertEqual(before, self.snapshot())
        self.assertFalse(self.state.exists())
        self.running.return_value = []
        self.install()
        before = self.snapshot()
        self.running.return_value = [123]
        with self.assertRaises(tool.Refused):
            tool.restore(self.app, self.state)
        self.assertEqual(before, self.snapshot())

    def test_incompatible_and_unknown_asset_do_not_mutate(self):
        (self.renderer / 'main_window.js').write_text('// new unknown UI')
        before = self.snapshot()
        with self.assertRaises(tool.Refused):
            self.install()
        self.assertEqual(before, self.snapshot())
        (self.renderer / 'main_window.js').write_text('// markdown-body data-message-index aria-label Chat input')
        (self.renderer / tool.ASSETS[0]).write_text('other patch')
        before = self.snapshot()
        with self.assertRaises(tool.Refused):
            self.install()
        self.assertEqual(before, self.snapshot())

    def test_updated_app_cannot_restore_old_index(self):
        self.install()
        self.info['CFBundleShortVersionString'] = '0.5.0'
        self.write_info()
        new_html = self.html.replace(b'New version', b'Upgraded version')
        (self.renderer / 'index.html').write_bytes(new_html)
        before = self.snapshot()
        with self.assertRaises(tool.Refused):
            tool.restore(self.app, self.state)
        self.assertEqual(before, self.snapshot())
        self.install()
        self.assertEqual(len(tool.manifests(self.state)), 2)
        tool.restore(self.app, self.state)
        self.assertEqual((self.renderer / 'index.html').read_bytes(), new_html)

    def test_same_version_renderer_change_blocks_restore(self):
        self.install()
        p = self.renderer / 'main_window.js'
        p.write_text(p.read_text() + '// changed build')
        with self.assertRaises(tool.Refused):
            tool.restore(self.app, self.state)

    def test_tampering_and_corrupt_backup_block_before_any_restore(self):
        result = self.install()
        p = self.renderer / 'index.html'
        data = p.read_bytes()
        p.write_bytes(data + b'<!-- user change -->')
        before = self.snapshot()
        with self.assertRaises(tool.Refused):
            tool.restore(self.app, self.state)
        self.assertEqual(before, self.snapshot())
        p.write_bytes(data)
        (Path(result['backup']) / 'restore-index.html').write_text('corrupt')
        before = self.snapshot()
        with self.assertRaises(tool.Refused):
            tool.restore(self.app, self.state)
        self.assertEqual(before, self.snapshot())

    def test_write_failure_rolls_back(self):
        before = self.snapshot()
        atomic = tool.atomic
        def fail_html(path, data, mode=0o644):
            if path.resolve() == (self.renderer / 'index.html').resolve():
                raise OSError('simulated write error')
            return atomic(path, data, mode)
        with patch.object(tool, 'atomic', side_effect=fail_html):
            with self.assertRaises(OSError):
                self.install()
        self.assertEqual(before, self.snapshot())
        self.assertEqual(tool.read_json(tool.manifests(self.state)[0])['status'], 'rolled_back')

    def test_app_start_during_preparation_has_no_application_writes(self):
        before = self.snapshot()
        self.running.side_effect = [[], [123]]
        with self.assertRaises(tool.Refused):
            self.install()
        self.assertEqual(before, self.snapshot())

    def test_existing_patch_adoption_restores_clean_index(self):
        self.info['CFBundleShortVersionString'] = '0.4.31+1'
        self.write_info()
        original = self.html
        (self.renderer / 'index.html').write_bytes(original.replace(b'</head>', tool.TAG.encode() + b'</head>'))
        for n, data in tool.package().items():
            (self.renderer / n).write_bytes(data)
        result = self.install()
        self.assertTrue(result['existing_patch_adopted'])
        tool.restore(self.app, self.state)
        self.assertEqual((self.renderer / 'index.html').read_bytes(), original)
        self.assertTrue(all(not (self.renderer / n).exists() for n in tool.ASSETS))

    def test_readonly_check_creates_no_state(self):
        before = self.snapshot()
        self.assertFalse(tool.check(self.app, self.state)['patch_present'])
        self.assertEqual(before, self.snapshot())
        self.assertFalse(self.state.exists())

    def test_partial_restore_can_resume(self):
        self.install()
        atomic = tool.atomic
        first = True
        def interrupt(path, data, mode=0o644):
            nonlocal first
            if path.resolve() == (self.renderer / 'index.html').resolve() and first:
                first = False
                atomic(path, data, mode)
                raise OSError('simulated interruption after replace')
            return atomic(path, data, mode)
        with patch.object(tool, 'atomic', side_effect=interrupt):
            with self.assertRaises(OSError):
                tool.restore(self.app, self.state)
        tool.restore(self.app, self.state)
        self.assertEqual((self.renderer / 'index.html').read_bytes(), self.html)
        self.assertTrue(all(not (self.renderer / n).exists() for n in tool.ASSETS))

    def test_pending_install_recovers_actual_before_files(self):
        result = self.install()
        mp = Path(result['backup']) / 'manifest.json'
        m = tool.read_json(mp)
        m['status'] = 'pending'
        tool.save(mp, m)
        tool.restore(self.app, self.state)
        self.assertEqual((self.renderer / 'index.html').read_bytes(), self.html)


if __name__ == '__main__':
    unittest.main(verbosity=2)
