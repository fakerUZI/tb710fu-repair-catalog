#!/usr/bin/python3
"""Handle PMIC wake-key replay while retaining Ubuntu's verified GNOME actions."""
import fcntl
import hashlib
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import time
from types import SimpleNamespace

BASE_SHA = 'd2dd8af2204fa89cd15d5cd95c3bfc05944c8c6b4451ab95de500b387e67f3ee'
BASES = {'user': Path.home() / '.local/bin/tb-power-key.py',
         'system': Path('/usr/local/libexec/tb710fu-power-key.py')}
EVENT = struct.Struct('@llHHi')
KEY_POWER = 116
GUARD_SECONDS = 3.0


def boot_time():
    return time.clock_gettime(time.CLOCK_BOOTTIME)


class WakeKey:
    def __init__(self, desktop, timers):
        self.desktop = desktop
        self.timers = timers
        self.timer = 0
        self.down = False
        self.consumed = False
        self.sleeping = False
        self.pending_wake = False
        self.ignore_through = -1.0
        self.sleep_offset = boot_time() - time.monotonic()

    def reset_press(self):
        if self.timer:
            self.timers.source_remove(self.timer)
            self.timer = 0
        self.down = self.consumed = False

    def light(self):
        try:
            if self.desktop.panel_is_off():
                self.desktop.lock()
                self.desktop.set_power_save(0)
                self.desktop.backlight_power('on')
        except (OSError, RuntimeError, subprocess.SubprocessError) as error:
            print('电源键亮屏失败：', error, flush=True)

    def prepare(self, sleeping):
        self.reset_press()
        self.sleeping = sleeping
        if sleeping:
            self.pending_wake = False
        else:
            now = boot_time()
            self.ignore_through = now + GUARD_SECONDS
            self.sleep_offset = now - time.monotonic()
            if self.pending_wake:
                self.pending_wake = False
                self.light()

    def check_resume(self):
        # Input or an expired timer can run before logind's queued resume signal.
        offset = boot_time() - time.monotonic()
        if not self.sleeping and offset - self.sleep_offset > 0.1:
            self.prepare(False)

    def long_press(self):
        self.timer = 0
        self.check_resume()
        if self.down and not self.sleeping:
            self.consumed = True
            self.desktop.shutdown_dialog()
        return False

    def key(self, value, stamp):
        if value not in (0, 1):
            return
        self.check_resume()
        if self.sleeping:
            self.pending_wake = True
            return
        if stamp <= self.ignore_through:
            self.reset_press()
            self.light()
            return
        if value == 1 and not self.down:
            self.down = True
            self.consumed = self.desktop.panel_is_off()
            if self.consumed:
                self.light()
            self.timer = self.timers.timeout_add(int(self.desktop.LONG_SECONDS * 1000), self.long_press)
        elif value == 0 and self.down:
            consumed = self.consumed
            self.reset_press()
            if not consumed:
                self.desktop.short_press()


def load_desktop(kind):
    path = BASES[kind]
    source = path.read_bytes()
    if hashlib.sha256(source).hexdigest() != BASE_SHA:
        raise RuntimeError('Ubuntu 电源键处理程序已变化，请回退本修复并重新核对基线。')
    scope = {'__name__': 'ubuntu_power_key', '__file__': str(path)}
    exec(compile(source, str(path), 'exec'), scope)
    return SimpleNamespace(**scope)


def lid_device():
    if os.environ.get('TB_LID_DEVICE'):
        return os.environ['TB_LID_DEVICE']
    if os.environ.get('TB_DISABLE_LID'):
        return None
    for name in sorted(Path('/sys/class/input').glob('event*/device/name')):
        try:
            switches = name.parent / 'capabilities/sw'
            if name.read_text().strip() == 'gpio-keys' and int(switches.read_text(), 16) & 1:
                return Path('/dev/input') / name.parents[1].name
        except (OSError, ValueError):
            continue
    return None


def main(kind):
    from gi.repository import Gio, GLib

    desktop = load_desktop(kind)
    key = WakeKey(desktop, GLib)
    loop = GLib.MainLoop()
    bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
    bus.signal_subscribe('org.freedesktop.login1', 'org.freedesktop.login1.Manager',
                         'PrepareForSleep', '/org/freedesktop/login1', None,
                         Gio.DBusSignalFlags.NONE, lambda *args: key.prepare(args[5].unpack()[0]))
    fatal = []

    def readable(fd, condition, power):
        try:
            if condition & (GLib.IOCondition.HUP | GLib.IOCondition.ERR):
                raise OSError('输入设备已断开')
            data = os.read(fd, EVENT.size * 64)
            if not data or len(data) % EVENT.size:
                raise OSError('输入设备没有完整事件')
        except BlockingIOError:
            return True
        except OSError as error:
            fatal.append(error)
            loop.quit()
            return False
        for sec, usec, event, code, value in EVENT.iter_unpack(data):
            if power and event == 1 and code == KEY_POWER:
                key.key(value, sec + usec / 1_000_000)
            elif power and (event, code) == (0, 3):  # SYN_DROPPED
                key.reset_press()
            elif not power and (event, code, value) == (5, 0, 1):
                try:
                    desktop.lock()
                except (OSError, RuntimeError, subprocess.SubprocessError) as error:
                    print('合盖锁屏失败：', error, flush=True)
        return True

    for device, power in ((desktop.find_power_key(), True), (lid_device(), False)):
        if not device:
            continue
        try:
            fd = os.open(device, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        except OSError:
            if power or os.environ.get('TB_LID_DEVICE'):
                raise
            continue
        if power:
            # Linux EVIOCSCLOCKID, _IOW('E', 0xa0, int) on arm64.
            fcntl.ioctl(fd, 0x400445a0, struct.pack('i', time.CLOCK_BOOTTIME))
        GLib.io_add_watch(fd, GLib.PRIORITY_DEFAULT + 10,
                          GLib.IOCondition.IN | GLib.IOCondition.ERR | GLib.IOCondition.HUP,
                          readable, power)
    address = os.environ['NOTIFY_SOCKET']
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as notify:
        notify.sendto(b'READY=1', ('\0' + address[1:]) if address.startswith('@') else address)
    loop.run()
    if fatal:
        raise fatal[0]


if __name__ == '__main__':
    main(sys.argv[1])
