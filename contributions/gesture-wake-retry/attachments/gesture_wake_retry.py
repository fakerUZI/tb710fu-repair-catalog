#!/usr/bin/python3
"""Add one delayed display check to a confirmed Ubuntu double-tap event."""
import importlib.machinery
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import time


BASE = Path("/usr/local/libexec/tb710fu-double-tap-wake")
RECHECK_MS = 350


def load_base():
    loader = importlib.machinery.SourceFileLoader("tb710fu_gesture_base", str(BASE))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


class WakeRetry:
    def __init__(self, base):
        self.base = base
        self.settings = base.Gio.Settings.new(base.SCHEMA)
        self.wake = base.wake_locked_display
        self.timer = None

    def tapped(self):
        # The original WakeService only dispatches a changed kernel tap counter
        # when the current desktop user has enabled it and owns the control.
        if self.timer is not None:
            self.base.GLib.source_remove(self.timer)
            self.timer = None
        panels = list(self.base.DISPLAYS.glob("card*-DSI-*/dpms"))
        try:
            if len(panels) == 1 and panels[0].read_text().strip() == "Off":
                started = time.monotonic()
                slept = time.clock_gettime(time.CLOCK_BOOTTIME) - started
                self.timer = self.base.GLib.timeout_add(RECHECK_MS, self.recheck, started, slept)
        finally:
            self.wake()

    def recheck(self, started, slept):
        self.timer = None
        try:
            # A timer carried over a second suspend or a stalled session no
            # longer describes the screen the user originally tapped.
            now = time.monotonic()
            if (now - started <= 12
                    and time.clock_gettime(time.CLOCK_BOOTTIME) - now - slept < 0.25
                    and self.settings.get_boolean(self.base.KEY)
                    and os.access(self.base.CONTROL, os.W_OK)
                    and self.base.CONTROL.read_text().strip() == "1"):
                # This checks the DSI power state, Hall cover and GNOME lock
                # anew. A successful first wake thus performs no second write.
                self.wake()
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            print(f"双击唤醒复查失败：{exc}", file=sys.stderr, flush=True)
        return self.base.GLib.SOURCE_REMOVE


def main(check=False):
    try:
        base = load_base()
    except (OSError, ImportError) as exc:
        raise SystemExit(f"无法加载基础屏幕手势服务，请检查「屏幕手势」及其桌面依赖：{exc}")
    try:
        for name in ("wake_locked_display", "main"):
            if not callable(getattr(base, name, None)):
                raise ValueError("基础手势服务已更改")
        source = base.Gio.SettingsSchemaSource.get_default()
        schema = source.lookup(base.SCHEMA, True) if source is not None else None
        if schema is None or not schema.has_key(base.KEY):
            raise SystemExit("未安装基础屏幕手势设置或缺少双击开关。请先安装「屏幕手势」。")
        if check and not (base.TAPS.is_file() and base.CONTROL.is_file()):
            raise ValueError("运行中的触屏驱动缺少 dt2w_taps 或 dt2w_enabled")
        retry = WakeRetry(base)
    except (AttributeError, ValueError) as exc:
        if check:
            raise SystemExit(f"当前基础屏幕手势服务不适用：{exc}")
        # A later base upgrade must still get its normal startup.
        print(f"沿用基础双击服务：{exc}", file=sys.stderr, flush=True)
        os.execv(sys.executable, [sys.executable, "-I", str(BASE)])
    else:
        if check:
            return
        base.wake_locked_display = retry.tapped
    base.main()


if __name__ == "__main__":
    main(check=sys.argv[1:] == ["--check"])
