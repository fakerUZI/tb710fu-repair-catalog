#!/usr/bin/python3
"""Install/restore one drop-in for the running user's Ubuntu power-key service."""
import fcntl
import hashlib
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile

UNIT = 'tb-gnome-power-button.service'
OTHER = 'tb-power-key.service'
SOURCE = Path(__file__).with_name('handler.py')
BASE_SHA = 'd2dd8af2204fa89cd15d5cd95c3bfc05944c8c6b4451ab95de500b387e67f3ee'
REL = '.local/share/tb710fu-power-key-resume'
DATA = Path.home() / REL
CONFIG = Path(os.environ.get('XDG_CONFIG_HOME', Path.home() / '.config'))
DROP = CONFIG / 'systemd/user' / (UNIT + '.d') / '99-tb710fu-power-key-resume.conf'
BASES = {'user': Path.home() / '.local/bin/tb-power-key.py',
         'system': Path('/usr/local/libexec/tb710fu-power-key.py')}


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def ctl(*args, check=True):
    return subprocess.run(['systemctl', '--user', *args], check=check,
                          capture_output=True, text=True, timeout=35).stdout.strip()


def process_args():
    pid = ctl('show', UNIT, '-p', 'MainPID', '--value')
    require(pid.isdecimal() and int(pid) > 1, '当前桌面的 Ubuntu 电源键服务未运行。')
    return [os.fsdecode(arg) for arg in Path('/proc', pid, 'cmdline').read_bytes().split(b'\0') if arg]


def drop_in(kind, digest):
    return (f'# TB710FU power-key-resume {kind} {digest}\n'
            '[Service]\nType=notify\nNotifyAccess=main\nTimeoutStartSec=10s\nExecStart=\n'
            f'ExecStart=/usr/bin/python3 -IB "%h/{REL}/{digest}.py" {kind}\n').encode()


def read_file(path):
    require(not path.is_symlink(), f'路径已被符号链接占用：{path}')
    return path.read_bytes() if path.exists() else None


def replace(path, data):
    if data is None:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        tmp = Path(out.name)
        try:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def owned(drop):
    if drop is None:
        return None
    head = drop.partition(b'\n')[0].split()
    if len(head) == 5:
        kind, digest = (s.decode('ascii') for s in head[-2:])
        if (kind in BASES and len(digest) == 64 and all(c in '0123456789abcdef' for c in digest)
                and drop == drop_in(kind, digest)):
            helper = DATA / (digest + '.py')
            data = read_file(helper)
            require(data is not None and hashlib.sha256(data).hexdigest() == digest,
                    '安装的助手程序已变更，请核对本地文件。')
            return kind, helper
    raise ValueError('电源键覆盖文件已被修改，请先核对冲突。')


def baseline(installed):
    require(b'lenovo,tb710fu' in Path('/proc/device-tree/compatible').read_bytes().split(b'\0'),
            '此项仅适用于 Lenovo TB710FU。')
    require(platform.freedesktop_os_release().get('ID') == 'ubuntu', '此项需要 Ubuntu 桌面。')
    require(ctl('is-active', OTHER, check=False) not in ('active', 'activating') and
            ctl('is-enabled', OTHER, check=False) not in ('enabled', 'enabled-runtime'),
            '检测到另一个电源键服务 tb-power-key.service，请先解决冲突。')
    require(subprocess.check_output(['gsettings', 'get', 'org.gnome.settings-daemon.plugins.power',
                                     'power-button-action'], text=True, timeout=5).strip() == "'nothing'",
            'GNOME 正在另行处理电源键，请先核对桌面电源设置。')
    args = process_args()
    using_override = bool(installed and args[-2:] == [str(installed[1]), installed[0]])
    if using_override:
        kind = installed[0]
    else:
        kind = next((name for name, path in BASES.items() if args[-1:] == [str(path)]), None)
        require(kind and Path(args[0]).name.startswith('python3') and
                all(arg in ('-u', '-B', '-I', '-IB') for arg in args[1:-1]) and
                (not installed or installed[0] == kind),
                '当前电源键服务没有运行受支持的 Ubuntu 处理程序。')
    require(hashlib.sha256(BASES[kind].read_bytes()).hexdigest() == BASE_SHA,
            '当前 Ubuntu 处理程序不是已审核的锁屏 ver 3，保留原服务。')
    return kind, using_override


def reload_service():
    ctl('daemon-reload')
    ctl('restart', UNIT)


def execute(action):
    drop = read_file(DROP)
    installed = owned(drop)
    if action == 'rollback':
        if installed:
            replace(DROP, None)
            try:
                reload_service()
            except Exception:
                replace(DROP, drop)
                reload_service()
                raise
            replace(installed[1], None)
        print('已恢复原有用户服务。' if installed else '此项尚未安装。')
        return
    kind, using_override = baseline(installed)
    if action == 'check':
        status = '已生效' if using_override else ('待重新应用' if installed else '尚未安装')
        print(f'已确认 Ubuntu 电源键服务基线：{BASES[kind]}；单项修复{status}。')
        return
    payload = SOURCE.read_bytes()
    digest = hashlib.sha256(payload).hexdigest()
    target = DATA / (digest + '.py')
    existing = read_file(target)
    require(existing in (None, payload), '安装目录存在不同内容的同名文件。')
    desired = drop_in(kind, digest)
    if drop != desired or not using_override:
        try:
            if existing is None:
                replace(target, payload)
            replace(DROP, desired)
            reload_service()
            require(process_args()[-2:] == [str(target), kind], '有其他覆盖生效，已撤销本次安装。')
        except Exception:
            replace(DROP, drop if using_override else None)
            if existing is None:
                replace(target, None)
            reload_service()
            raise
        if installed and target != installed[1]:
            replace(installed[1], None)
    print('电源键唤醒单项修复已安装，用户服务已运行。')


def main(action):
    require(action in ('check', 'apply', 'rollback'), '支持 check、apply、rollback。')
    require(os.getuid() != 0, '请使用当前 GNOME 桌面账号运行，无需管理员权限。')
    if action == 'check':
        execute(action)
        return
    runtime = Path(os.environ['XDG_RUNTIME_DIR'])
    require(runtime.is_dir() and runtime.stat().st_uid == os.getuid(), '当前桌面运行目录无效。')
    with (runtime / 'tb710fu-power-key-resume.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        execute(action)


if __name__ == '__main__':
    try:
        main(sys.argv[1])
    except (KeyError, OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f'电源键唤醒修复：{error}')
