#!/usr/bin/python3 -I
"""Install the optional Hall s2idle hook, or load it before systemd suspend."""
import fcntl
import hashlib
import os
from pathlib import Path
import platform
import shutil
import struct
import subprocess
import sys
import tempfile


ROOT = Path('/usr/local/lib/tb710fu-cover-open-wake')
HOOK = Path('/usr/lib/systemd/system-sleep/tb710fu-cover-open-wake')
MODULE = Path('/sys/module/tb_cover_wake')
BUILDS = {
    '7.2.6-tb710fu-20261118': {'68a0c833e69b37fb2a03ad6bdf9eb45a9f6ac6e6'},
    '7.2.6-tb710fu-20261124': {'32ce81861c701721853e2cff7f4cd9694b87d747',
                               '92bf2fe7e92dded6afd3f8eab777e9538a0f1745'},
}
MODULE_IDS = {
    '7.2.6-tb710fu-20261118': 'b18903ac4c0173467b9b09497c6be268238c497c',
    '7.2.6-tb710fu-20261124': 'd1ca463ed1c712c7060b1f3969c6d9039d0acc31',
}
FILES = ('cover.py', 'tb_cover_wake-20261118.ko', 'tb_cover_wake-20261124.ko')


def build_id(notes):
    data = notes.read_bytes()
    pos = 0
    while pos + 12 <= len(data):
        name_len, size, kind = struct.unpack_from('<III', data, pos)
        pos += 12
        name = data[pos:pos + name_len]
        pos += (name_len + 3) & ~3
        if pos + size > len(data):
            break
        if kind == 3 and name == b'GNU\x00':
            return data[pos:pos + size].hex()
        pos += (size + 3) & ~3
    raise ValueError('无法识别当前内核或模块的 GNU build ID。')


def check_system():
    release = platform.release()
    board = Path('/sys/firmware/devicetree/base/compatible').read_bytes().split(b'\0')
    if b'lenovo,tb710fu' not in board or release not in BUILDS:
        raise ValueError('仅支持 TB710FU Ubuntu 的 1118 / 1124 内核。')
    if build_id(Path('/sys/kernel/notes')) not in BUILDS[release]:
        raise ValueError('当前内核构建与配套模块不一致。')
    if 's2idle' not in Path('/sys/power/mem_sleep').read_text().replace('[', '').replace(']', '').split():
        raise ValueError('当前内核未提供 s2idle。')
    subprocess.run(['systemctl', 'is-active', '--quiet', 'tb-hall-cover.service'], check=True)
    return release


def ensure_loaded(release):
    if MODULE.exists():
        if build_id(MODULE / 'notes/.note.gnu.build-id') != MODULE_IDS[release]:
            raise ValueError('已有其他版本的开盖唤醒模块。')
        return False
    subprocess.run(['insmod', ROOT / ('tb_cover_wake-' + release.rsplit('-', 1)[1] + '.ko')], check=True)
    return True


def present(path):
    return path.exists() or path.is_symlink()


def digest(path):
    return hashlib.sha256(path.read_bytes()).digest()


def installed(source):
    if present(HOOK) and (not HOOK.is_symlink() or HOOK.readlink() != ROOT / 'cover.py'):
        raise ValueError('同名挂起钩子已被其他程序使用。')
    if not present(ROOT):
        if present(HOOK):
            raise ValueError('开盖唤醒钩子的目录缺失。')
        return False
    if ROOT.is_symlink() or not ROOT.is_dir() or {p.name for p in ROOT.iterdir()} != set(FILES):
        raise ValueError('开盖唤醒安装目录存在其他内容。')
    for name in FILES:
        path = ROOT / name
        if path.is_symlink() or not path.is_file() or digest(path) != digest(source / name):
            raise ValueError('开盖唤醒文件已变动，请核对 ' + str(path))
    return True


def remove_files():
    for name in FILES:
        (ROOT / name).unlink()
    ROOT.rmdir()


def install(source, release):
    existing = installed(source)
    if not existing and MODULE.exists():
        raise ValueError('已有外部加载的同名模块，请先核对。')
    if not existing:
        with tempfile.TemporaryDirectory(dir=ROOT.parent) as stage:
            target = Path(stage) / 'files'
            target.mkdir(mode=0o755)
            for name in FILES:
                dest = target / name
                shutil.copyfile(source / name, dest)
                dest.chmod(0o755 if name == 'cover.py' else 0o644)
            target.rename(ROOT)
    linked = False
    try:
        if not present(HOOK):
            HOOK.symlink_to(ROOT / 'cover.py')
            linked = True
        ensure_loaded(release)
    except (ValueError, OSError, subprocess.CalledProcessError):
        if linked:
            HOOK.unlink()
        if not existing:
            remove_files()
        raise


def rollback(source):
    if not installed(source):
        return
    if MODULE.exists():
        release = platform.release()
        if release not in BUILDS or build_id(MODULE / 'notes/.note.gnu.build-id') != MODULE_IDS[release]:
            raise ValueError('当前运行的是其他版本的同名模块，已保留文件。')
        subprocess.run(['rmmod', 'tb_cover_wake'], check=True)
    HOOK.unlink(missing_ok=True)
    remove_files()


def main(args):
    if len(args) == 2 and args[0] in ('pre', 'post'):
        if args == ['pre', 'suspend']:
            fd = os.open(HOOK.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                # A desktop installer may already be frozen by systemd-sleep.
                # Skip this cycle if it is changing the hook.
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    return
                if HOOK.is_symlink() and HOOK.readlink() == ROOT / 'cover.py':
                    ensure_loaded(check_system())
            finally:
                os.close(fd)
        return
    if len(args) != 1 or args[0] not in ('check', 'apply', 'rollback'):
        raise ValueError('请选择 check、apply 或 rollback。')
    action = args[0]
    source = Path(__file__).resolve().parent
    if action == 'check':
        release = check_system()
        print(f'{release} / s2idle。' + ('已安装开盖唤醒钩子。' if installed(source) and present(HOOK)
                                      else '可单独安装。安装时会核对 GPIO66 的占用和中断。'))
        return
    if os.geteuid() != 0:
        raise PermissionError('安装或回退需要管理员权限。')
    fd = os.open(HOOK.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        if action == 'apply':
            install(source, check_system())
            print('开盖唤醒已单独安装。请保存工作后从电源菜单挂起，再开盖测试。')
        else:
            rollback(source)
            print('已撤销开盖唤醒。')
    finally:
        os.close(fd)


if __name__ == '__main__':
    try:
        main(sys.argv[1:])
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit('开盖唤醒未完成：' + str(error))
