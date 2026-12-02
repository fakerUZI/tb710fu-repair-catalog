#!/usr/bin/python3
"""Install the current user's optional GNOME gesture service extension."""
import fcntl
import os
from pathlib import Path
import subprocess
import sys
import tempfile


HERE = Path(__file__).resolve().parent
UNIT = "tb710fu-double-tap-wake.service"
BASE = Path("/usr/local/libexec/tb710fu-double-tap-wake")
RELATIVE = ".local/lib/tb710fu-gesture-wake-retry/gesture_wake_retry.py"
DROP_IN = f'[Service]\nExecStart=\nExecStart=/usr/bin/python3 -I "%h/{RELATIVE}"\n'.encode()


def systemctl(*args):
    return subprocess.run(("/usr/bin/systemctl", "--user", *args), check=True,
                          text=True, stdout=subprocess.PIPE, timeout=30).stdout.strip()


def atomic_put(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        try:
            temp.write(data)
            temp.flush()
            os.fsync(temp.fileno())
            os.replace(temp.name, path)
        finally:
            Path(temp.name).unlink(missing_ok=True)


def verify_command(allowed):
    current = systemctl("show", UNIT, "--property=ExecStart", "--value")
    if current.count("argv[]=") != 1 or not any(
            f"argv[]=/usr/bin/python3 -I {path} ;" in current for path in allowed):
        raise RuntimeError("双击服务的启动命令与屏幕手势条目不同，请先检查已有的服务覆盖配置。")


def refresh():
    systemctl("daemon-reload")
    if systemctl("show", UNIT, "--property=LoadState", "--value") == "loaded":
        systemctl("try-restart", UNIT)


def repair(action, home, config):
    program = home / RELATIVE
    override = config / "systemd/user" / f"{UNIT}.d/70-tb710fu-gesture-wake-retry.conf"
    files = {program: (HERE / "gesture_wake_retry.py").read_bytes(), override: DROP_IN}
    original = {}
    for path, expected in files.items():
        if path.is_symlink() or path.exists() and (not path.is_file() or path.read_bytes() != expected):
            raise RuntimeError(f"已有其他内容，已保留：{path}")
        original[path] = path.exists()

    if action != "rollback":
        if not BASE.is_file():
            raise RuntimeError("缺少基础双击服务。请先单独安装「屏幕手势」并按其提示重启。")
        subprocess.run(("/usr/bin/python3", "-I", str(HERE / "gesture_wake_retry.py"), "--check"),
                       check=True, timeout=15)
        verify_command([BASE, program] if original[override] else [BASE])
    if action == "check":
        print("已安装双击唤醒复查。" if all(original.values()) else "可安装双击唤醒复查。")
        return

    try:
        if action == "apply":
            for path, data in files.items():
                if not original[path]:
                    atomic_put(path, data)
            systemctl("daemon-reload")
            verify_command([program])
            systemctl("try-restart", UNIT)
        else:
            # Remove the referring drop-in before the program. Missing files
            # from a previous interrupted install or rollback are harmless.
            for path in (override, program):
                path.unlink(missing_ok=True)
            refresh()
    except Exception:
        for path, data in files.items():
            if original[path] and not path.exists():
                atomic_put(path, data)
            elif not original[path]:
                path.unlink(missing_ok=True)
        refresh()
        raise
    print("已启用双击唤醒复查。" if action == "apply" else "已移除双击唤醒复查。")


def main():
    if os.geteuid() == 0:
        raise SystemExit("请用当前 GNOME 桌面账号执行此项。")
    if len(sys.argv) != 2 or sys.argv[1] not in ("check", "apply", "rollback"):
        raise SystemExit("支持 check、apply 和 rollback。")
    home = Path.home()
    config = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config")
    if sys.argv[1] == "check":
        repair("check", home, config)
        return
    runtime = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
    with (runtime / "tb710fu-gesture-wake-retry.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        repair(sys.argv[1], home, config)


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        raise SystemExit(str(exc))
