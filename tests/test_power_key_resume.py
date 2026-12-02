import hashlib
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch, call

ATTACH = Path(__file__).resolve().parents[1] / 'contributions/power-key-resume/attachments'


def load(name):
    spec = importlib.util.spec_from_file_location(name, ATTACH / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


handler = load('handler')
installer = load('install')


class KeyEvents(unittest.TestCase):
    def setUp(self):
        self.now = 10.0
        self.mono = 8.0
        self.enterContext(patch.object(handler, 'boot_time', side_effect=lambda: self.now))
        self.enterContext(patch.object(handler.time, 'monotonic', side_effect=lambda: self.mono))
        self.desktop = Mock(LONG_SECONDS=1)
        self.desktop.panel_is_off.return_value = False
        self.timers = Mock()
        self.timers.timeout_add.return_value = 1
        self.key = handler.WakeKey(self.desktop, self.timers)

    def test_dark_down_lights_locked_panel_and_release_does_not_blank_it(self):
        self.desktop.panel_is_off.return_value = True
        self.key.key(1, 10)
        self.desktop.assert_has_calls([call.lock(), call.set_power_save(0), call.backlight_power('on')])
        self.desktop.panel_is_off.return_value = False
        self.key.key(0, 10.5)
        self.desktop.short_press.assert_not_called()

    def test_awake_lit_short_press_and_dark_long_press(self):
        self.key.key(1, 10)
        self.key.key(2, 10.1)
        self.key.key(0, 10.2)
        self.desktop.short_press.assert_called_once()
        self.desktop.panel_is_off.return_value = True
        self.key.key(1, 11)
        self.key.long_press()
        self.key.key(0, 12)
        self.desktop.shutdown_dialog.assert_called_once()
        self.desktop.short_press.assert_called_once()

    def test_events_arriving_between_logind_signals_and_delayed_release(self):
        self.key.key(1, 9.9)
        self.key.prepare(True)
        self.desktop.panel_is_off.return_value = True
        self.key.key(0, 10)
        self.timers.source_remove.assert_called_once_with(1)
        self.desktop.backlight_power.assert_not_called()
        self.now += 70
        self.key.prepare(False)
        self.desktop.backlight_power.assert_called_once_with('on')
        self.desktop.panel_is_off.return_value = False
        self.key.key(1, 79.99)
        self.key.key(2, 81)
        self.key.key(0, 86)
        self.desktop.short_press.assert_not_called()
        self.desktop.shutdown_dialog.assert_not_called()
        self.key.key(1, 87)
        self.key.key(0, 87.2)
        self.desktop.short_press.assert_called_once()

    def test_input_or_timer_processed_before_resume_signal(self):
        self.key.key(1, 10)
        self.now += 20  # CLOCK_BOOTTIME includes time asleep; CLOCK_MONOTONIC does not.
        self.key.long_press()
        self.desktop.shutdown_dialog.assert_not_called()
        self.desktop.panel_is_off.return_value = True
        self.key.key(0, 30)
        self.desktop.backlight_power.assert_called_once_with('on')
        self.key.key(1, 31)
        self.key.key(0, 35)
        self.desktop.short_press.assert_not_called()

    def test_delayed_event_with_old_timestamp_survives_window(self):
        self.key.prepare(False)
        self.now += 10
        self.mono += 10
        self.key.key(1, 11.5)
        self.key.key(0, 20)
        self.timers.timeout_add.assert_not_called()
        self.desktop.short_press.assert_not_called()

    def test_rtc_resume_without_power_key_does_not_light_screen(self):
        self.desktop.panel_is_off.return_value = True
        self.key.prepare(True)
        self.key.prepare(False)
        self.desktop.backlight_power.assert_not_called()

    def test_lock_failure_leaves_display_controls_untouched(self):
        self.desktop.panel_is_off.return_value = True
        self.desktop.lock.side_effect = RuntimeError('not locked')
        self.key.key(1, 10)
        self.key.key(0, 10.1)
        self.desktop.set_power_save.assert_not_called()
        self.desktop.backlight_power.assert_not_called()
        self.desktop.short_press.assert_not_called()


class Installation(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.base = self.root / 'original'
        self.base.write_bytes(b'known Ubuntu baseline for this test')
        self.data = self.root / 'share'
        self.drop = self.root / 'service.d/99-test.conf'
        self.enterContext(patch.multiple(installer, DROP=self.drop, DATA=self.data,
                                        BASES={'user': self.base},
                                        BASE_SHA=hashlib.sha256(self.base.read_bytes()).hexdigest()))
        self.enterContext(patch.object(installer.platform, 'freedesktop_os_release', return_value={'ID': 'ubuntu'}))
        rd = Path.read_bytes
        self.enterContext(patch.object(Path, 'read_bytes', lambda path:
                                      b'lenovo,tb710fu\0qcom\0' if path == Path('/proc/device-tree/compatible') else rd(path)))
        self.enterContext(patch.object(installer.subprocess, 'check_output', return_value="'nothing'"))
        self.ctl = self.enterContext(patch.object(installer, 'ctl', return_value='inactive'))
        def process():
            if self.drop.is_file():
                kind, helper = installer.owned(self.drop.read_bytes())
                return ['/usr/bin/python3', '-IB', str(helper), kind]
            return ['/usr/bin/python3', str(self.base)]
        self.enterContext(patch.object(installer, 'process_args', side_effect=process))

    def test_apply_reapply_check_and_rollback(self):
        installer.execute('check')
        self.assertFalse(self.drop.exists())
        installer.execute('apply')
        installer.execute('apply')
        installer.execute('check')
        self.assertEqual(self.ctl.call_args_list.count(call('restart', installer.UNIT)), 1)
        installer.execute('rollback')
        installer.execute('rollback')
        self.assertEqual(self.ctl.call_args_list.count(call('restart', installer.UNIT)), 2)
        self.assertFalse(self.drop.exists())
        self.assertEqual(list(self.data.iterdir()), [])
        self.assertEqual(self.base.read_bytes(), b'known Ubuntu baseline for this test')

    def test_author_owned_files_are_preserved_and_other_services_conflict(self):
        self.drop.parent.mkdir()
        self.drop.write_bytes(b'# personal override')
        with self.assertRaisesRegex(ValueError, '覆盖文件'):
            installer.execute('apply')
        self.assertEqual(self.drop.read_bytes(), b'# personal override')
        self.drop.unlink()
        self.ctl.return_value = 'active'
        with self.assertRaisesRegex(ValueError, '另一个'):
            installer.execute('apply')
        self.assertFalse(self.drop.exists())

    def test_changed_baseline_is_rejected_and_service_failure_is_undone(self):
        self.base.write_bytes(b'custom')
        with self.assertRaisesRegex(ValueError, 'ver 3'):
            installer.execute('apply')
        self.base.write_bytes(b'known Ubuntu baseline for this test')
        with patch.object(installer, 'reload_service', side_effect=[OSError('failed'), None]), \
                self.assertRaisesRegex(OSError, 'failed'):
            installer.execute('apply')
        self.assertFalse(self.drop.exists())
        self.assertEqual(list(self.data.iterdir()), [])

    def test_runtime_refuses_to_load_modified_desktop_actions(self):
        with patch.dict(handler.BASES, user=self.base), self.assertRaisesRegex(RuntimeError, '基线'):
            handler.load_desktop('user')


if __name__ == '__main__':
    unittest.main()
