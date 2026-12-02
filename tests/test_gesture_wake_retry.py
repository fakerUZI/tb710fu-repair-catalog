import importlib.util
from pathlib import Path
import subprocess
import tempfile
import types
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[1] / "contributions"
ADDON = ROOT / "gesture-wake-retry/attachments"
BASE_SCRIPT = ROOT / "screen-gestures/attachments/double-tap-wake.py"


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


install = load("gesture_install", ADDON / "install.py")
wake = load("gesture_addon", ADDON / "gesture_wake_retry.py")


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        gi = mock.MagicMock()
        with mock.patch.dict("sys.modules", {"gi": gi, "gi.repository": gi.repository}):
            self.base = load("base_double_tap", BASE_SCRIPT)
        self.base.DISPLAYS = root
        self.dpms = root / "card1-DSI-1/dpms"
        self.dpms.parent.mkdir()
        self.dpms.write_text("Off")
        self.base.CONTROL = root / "dt2w_enabled"
        self.base.CONTROL.write_text("1")
        self.timer = mock.Mock(return_value=77)
        self.base.GLib.timeout_add = self.timer
        self.clock = self.enterContext(mock.patch.object(wake, "time", autospec=False))
        self.clock.clock_gettime.return_value = 10
        self.clock.monotonic.return_value = 10
        self.mode = mock.Mock()
        self.base.set_display_power = self.mode
        self.lid = self.enterContext(mock.patch.object(
            self.base.subprocess, "run", return_value=types.SimpleNamespace(
                returncode=0, stderr="", stdout="cover opened")))
        self.locked = "b true"

        def command(*args):
            if args[-1] == "GetActive":
                return self.locked
            return "i 3"

        self.base.run = mock.Mock(side_effect=command)
        self.retry = wake.WakeRetry(self.base)

    def fire(self):
        delay, callback, started, slept = self.timer.call_args.args
        self.assertEqual(350, delay)
        callback(started, slept)

    def test_first_request_and_one_retry_if_still_dark(self):
        self.retry.tapped()
        self.mode.assert_called_once_with(0)
        self.fire()
        self.assertEqual(self.mode.call_args_list, [mock.call(0), mock.call(0)])
        self.assertIsNone(self.retry.timer)
        self.assertEqual(self.timer.call_count, 1)

    def test_fresh_lock_hall_and_dsi_checks(self):
        for state in ("lit", "closed", "unlocked", "disabled", "suspended", "expired"):
            with self.subTest(state=state):
                self.dpms.write_text("Off")
                self.base.CONTROL.write_text("1")
                self.lid.return_value.stdout = "cover opened"
                self.locked = "b true"
                self.clock.clock_gettime.return_value = 10
                self.clock.monotonic.return_value = 10
                self.retry.tapped()
                self.mode.reset_mock()
                if state == "lit":
                    self.dpms.write_text("On")
                elif state == "closed":
                    self.lid.return_value.stdout = "cover closed"
                elif state == "unlocked":
                    self.locked = "b false"
                elif state == "disabled":
                    self.base.CONTROL.write_text("0")
                elif state == "suspended":
                    self.clock.clock_gettime.return_value = 40
                else:
                    self.clock.monotonic.return_value = self.clock.clock_gettime.return_value = 40
                self.fire()
                self.mode.assert_not_called()

    def test_initial_lit_screen_and_baseline_failure(self):
        self.dpms.write_text("On")
        self.retry.tapped()
        self.timer.assert_not_called()
        self.dpms.write_text("Off")
        self.base.run.side_effect = subprocess.TimeoutExpired("busctl", 1)
        with self.assertRaises(subprocess.TimeoutExpired):
            self.retry.tapped()
        self.timer.assert_called_once()
        self.base.run.side_effect = None
        self.base.run.return_value = "b true"
        self.clock.monotonic.return_value = self.clock.clock_gettime.return_value = 15
        self.fire()  # a 5s D-Bus timeout can still recover after the session responds
        self.mode.assert_called_once_with(0)

    def test_missing_schema_and_service_errors_are_readable(self):
        with mock.patch.object(wake, "load_base", return_value=self.base):
            self.base.Gio.SettingsSchemaSource.get_default.return_value = None
            for check in (True, False):
                with self.assertRaisesRegex(SystemExit, "未安装基础屏幕手势设置"):
                    wake.main(check)
            self.base.Gio.Settings.new.reset_mock()
            self.base.Gio.SettingsSchemaSource.get_default.return_value = mock.Mock()
            self.base.Gio.SettingsSchemaSource.get_default().lookup.return_value.has_key.return_value = False
            with self.assertRaisesRegex(SystemExit, "缺少双击开关"):
                wake.main(check=True)
            self.base.Gio.Settings.new.assert_not_called()
        with mock.patch.object(wake, "load_base", side_effect=FileNotFoundError(str(wake.BASE))):
            with self.assertRaisesRegex(SystemExit, "无法加载基础屏幕手势服务"):
                wake.main(check=True)


class InstallationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.home = root / "desktop user"
        self.config = self.home / ".config"
        self.program = self.home / install.RELATIVE
        self.conf = self.config / "systemd/user" / (
            install.UNIT + ".d/70-tb710fu-gesture-wake-retry.conf")
        self.enterContext(mock.patch.object(install, "BASE", BASE_SCRIPT))
        self.enterContext(mock.patch.object(install.subprocess, "run"))
        self.ctl = self.enterContext(mock.patch.object(install, "systemctl", side_effect=self.systemctl))
        self.effective = BASE_SCRIPT
        self.restart_fails = False

    def systemctl(self, *args):
        if args == ("daemon-reload",):
            self.effective = self.program if self.conf.exists() else BASE_SCRIPT
        if "--property=LoadState" in args:
            return "loaded"
        if "--property=ExecStart" in args:
            return f"{{ path=/usr/bin/python3 ; argv[]=/usr/bin/python3 -I {self.effective} ; ... }}"
        if args[0] == "try-restart" and self.restart_fails:
            self.restart_fails = False
            raise RuntimeError("restart failed")
        return ""

    def run_action(self, action):
        return install.repair(action, self.home, self.config)

    def test_apply_reapply_rollback_without_replacing_existing_service(self):
        self.run_action("check")
        self.assertFalse(self.home.exists())
        self.run_action("apply")
        self.run_action("apply")
        self.assertEqual(self.conf.read_bytes(), install.DROP_IN)
        self.assertEqual(self.program.read_bytes(), (ADDON / "gesture_wake_retry.py").read_bytes())
        self.run_action("rollback")
        self.assertFalse(self.conf.exists())
        self.assertFalse(self.program.exists())
        self.assertEqual(BASE_SCRIPT, self.effective)
        self.assertNotIn(mock.call("start", install.UNIT), self.ctl.call_args_list)

    def test_local_edits_remain_untouched(self):
        self.run_action("apply")
        self.program.write_text("custom")
        with self.assertRaisesRegex(RuntimeError, "已有其他内容"):
            self.run_action("rollback")
        self.assertEqual("custom", self.program.read_text())
        self.assertTrue(self.conf.is_file())

    def test_restart_failure_restores_original_files_and_command(self):
        self.restart_fails = True
        with self.assertRaisesRegex(RuntimeError, "restart failed"):
            self.run_action("apply")
        self.assertFalse(self.program.exists())
        self.assertFalse(self.conf.exists())
        self.assertEqual(BASE_SCRIPT, self.effective)

    def test_custom_execstart_preserved(self):
        self.effective = Path("/usr/local/bin/my-gesture-service")
        with self.assertRaisesRegex(RuntimeError, "启动命令"):
            self.run_action("apply")
        self.assertFalse(self.home.exists())


if __name__ == "__main__":
    unittest.main()
