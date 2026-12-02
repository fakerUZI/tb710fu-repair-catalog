import importlib.util
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
from unittest import mock


ENTRY = Path(__file__).resolve().parents[1] / 'contributions/cover-open-wake/attachments'
spec = importlib.util.spec_from_file_location('cover', ENTRY / 'cover.py')
cover = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cover)


class CoverInstallTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        for attr, name in [('ROOT', 'root'), ('HOOK', 'hook'), ('MODULE', 'module')]:
            patch = mock.patch.object(cover, attr, root / name)
            patch.start()
            self.addCleanup(patch.stop)
        self.release = '7.2.6-tb710fu-20261124'
        self.load = mock.patch.object(cover, 'ensure_loaded').start()
        self.addCleanup(mock.patch.stopall)

    def test_apply_twice_and_rollback_twice(self):
        for _ in range(2):
            cover.install(ENTRY, self.release)
        self.assertTrue(cover.installed(ENTRY))
        self.assertEqual(cover.HOOK.readlink(), cover.ROOT / 'cover.py')
        for _ in range(2):
            cover.rollback(ENTRY)
        self.assertFalse(cover.present(cover.ROOT))
        self.assertFalse(cover.present(cover.HOOK))

    def test_failed_module_load_restores_first_install(self):
        self.load.side_effect = subprocess.CalledProcessError(1, 'insmod')
        with self.assertRaises(subprocess.CalledProcessError):
            cover.install(ENTRY, self.release)
        self.assertFalse(cover.present(cover.ROOT))
        self.assertFalse(cover.present(cover.HOOK))

    def test_external_hook_and_changed_payload_survive(self):
        cover.HOOK.symlink_to('/missing/external-hook')
        with self.assertRaises(ValueError):
            cover.install(ENTRY, self.release)
        self.assertEqual(cover.HOOK.readlink(), Path('/missing/external-hook'))
        cover.HOOK.unlink()
        cover.install(ENTRY, self.release)
        (cover.ROOT / 'cover.py').write_text('local modification')
        with self.assertRaises(ValueError):
            cover.rollback(ENTRY)
        self.assertTrue(cover.HOOK.is_symlink())

    def test_removed_or_changing_hook_skips_load(self):
        with mock.patch.object(cover, 'check_system') as check:
            cover.main(['pre', 'suspend'])
            cover.HOOK.symlink_to(cover.ROOT / 'cover.py')
            with mock.patch.object(cover.fcntl, 'flock', side_effect=BlockingIOError):
                cover.main(['pre', 'suspend'])
            cover.main(['post', 'suspend'])
            cover.main(['pre', 'hibernate'])
            check.assert_not_called()
            cover.main(['pre', 'suspend'])
            check.assert_called_once()

    def test_elf_notes_use_gnu_id_and_detect_truncation(self):
        notes = cover.ROOT.parent / 'notes'
        notes.write_bytes(struct.pack('<III', 6, 1, 1) + b'Linux\0\0\0' + b'a\0\0\0' +
                          struct.pack('<III', 4, 4, 3) + b'GNU\0' + bytes.fromhex('abcde123'))
        self.assertEqual(cover.build_id(notes), 'abcde123')
        notes.write_bytes(notes.read_bytes()[:-1])
        with self.assertRaises(ValueError):
            cover.build_id(notes)


if __name__ == '__main__':
    unittest.main()
