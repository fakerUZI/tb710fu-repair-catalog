#!/usr/bin/env python3
"""Installer for TB710FU Adreno 750 GPU & Qualcomm Iris VA-API optimization."""
from __future__ import annotations

import hashlib
import json
import os
import platform
import pwd
import shutil
import stat
import sys
import tempfile
from pathlib import Path

EXPECTED_VA_SHA256 = "f76412b60d76cb70610fe60de08a949d03b0ea5300f03df2aa81bf857387f9d2"
REQUIRED_LIBS = (
    "libdrm.so.2",
    "libEGL.so.1",
    "libGLESv2.so.2",
    "libgbm.so.1",
    "libva.so.2",
)

ATTACHMENTS = Path(__file__).resolve().parent
TEST_ROOT_ENV = os.environ.get("TB710FU_TEST_ROOT", "").strip()
ROOT = Path(TEST_ROOT_ENV).resolve() if TEST_ROOT_ENV else Path("/")
BACKUP_DIR = ROOT / "var/backups/tb710fu-gpu-vaapi-optimization"
STATE_FILE = BACKUP_DIR / "state.json"


def die(message: str, code: int = 1) -> None:
    print(f"错误：{message}", file=sys.stderr)
    raise SystemExit(code)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def rel_to_root(path: Path) -> str:
    return "/" + path.relative_to(ROOT).as_posix()


def check_platform() -> None:
    if TEST_ROOT_ENV:
        return
    if platform.system() != "Linux" or platform.machine() != "aarch64":
        die(f"仅支持 Linux aarch64（当前：{platform.system()} {platform.machine()}）。")
    release = platform.release()
    product = ""
    for dmi in (
        Path("/sys/class/dmi/id/product_name"),
        Path("/sys/class/dmi/id/board_name"),
        Path("/sys/firmware/devicetree/base/model"),
    ):
        try:
            product += " " + dmi.read_text(errors="ignore").replace("\x00", "")
        except OSError:
            pass
    if "tb710fu" not in release.lower() and "tb710fu" not in product.lower():
        die(f"未识别到 TB710FU 设备（内核：{release}）。")


def check_attachments() -> dict[str, Path]:
    needed = {
        "env": ATTACHMENTS / "80-tb710fu-gpu.conf",
        "mpv": ATTACHMENTS / "mpv.conf",
        "chrome": ATTACHMENTS / "chrome-flags.conf",
        "va": ATTACHMENTS / "qcom_drv_video.so",
    }
    for key, path in needed.items():
        if not path.is_file():
            die(f"缺少附件：{path.name}")
    actual = sha256_file(needed["va"])
    if actual != EXPECTED_VA_SHA256:
        die(
            f"qcom_drv_video.so 校验失败：期望 {EXPECTED_VA_SHA256}，实际 {actual}。"
        )
    return needed


def check_runtime_libs() -> list[str]:
    lib_dir = ROOT / "usr/lib/aarch64-linux-gnu"
    missing = [name for name in REQUIRED_LIBS if not (lib_dir / name).exists()]
    return missing


def resolve_invoking_user() -> tuple[int, int, Path] | None:
    test_home = os.environ.get("TB710FU_TEST_USER_HOME", "").strip()
    if TEST_ROOT_ENV and test_home:
        return os.getuid(), os.getgid(), Path(test_home)
    uid_str = os.environ.get("PKEXEC_UID") or os.environ.get("SUDO_UID")
    if uid_str and uid_str.isdigit():
        uid = int(uid_str)
        if uid != 0:
            try:
                pw = pwd.getpwuid(uid)
                home = Path(pw.pw_dir)
                if home.is_dir():
                    return pw.pw_uid, pw.pw_gid, home
            except KeyError:
                return None
    if os.geteuid() != 0:
        try:
            pw = pwd.getpwuid(os.geteuid())
            home = Path(pw.pw_dir)
            if home.is_dir():
                return pw.pw_uid, pw.pw_gid, home
        except KeyError:
            return None
    return None


def describe_path(path: Path) -> dict:
    if path.is_symlink():
        return {"kind": "symlink", "target": os.readlink(path)}
    if path.is_file():
        st = path.lstat()
        return {
            "kind": "file",
            "sha256": sha256_file(path),
            "mode": stat.S_IMODE(st.st_mode),
            "uid": st.st_uid,
            "gid": st.st_gid,
        }
    if path.exists():
        die(f"目标路径不是普通文件或符号链接：{path}")
    return {"kind": "absent"}


def atomic_write_file(
    target: Path,
    src: Path,
    mode: int,
    owner: tuple[int, int] | None = None,
) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".tb710fu-gpu-", dir=str(target.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as dst, src.open("rb") as reader:
            shutil.copyfileobj(reader, dst)
        os.chmod(tmp_path, mode)
        if owner is not None and not TEST_ROOT_ENV:
            os.chown(tmp_path, owner[0], owner[1])
        os.replace(tmp_path, target)
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def atomic_symlink(target: Path, link_target: str) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.parent / f".tb710fu-link-{os.getpid()}-{target.name}"
    if tmp_path.exists() or tmp_path.is_symlink():
        tmp_path.unlink()
    try:
        os.symlink(link_target, tmp_path)
        os.replace(tmp_path, target)
    finally:
        if tmp_path.is_symlink() or tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def plan_targets(
    files: dict[str, Path], user_info: tuple[int, int, Path] | None
) -> list[dict]:
    dri_dir = ROOT / "usr/lib/aarch64-linux-gnu/dri"
    targets = [
        {
            "key": "env_conf",
            "path": ROOT / "etc/environment.d/80-tb710fu-gpu.conf",
            "kind": "file",
            "src": files["env"],
            "mode": 0o644,
            "owner": None,
        },
        {
            "key": "va_driver",
            "path": dri_dir / "qcom_drv_video.so",
            "kind": "file",
            "src": files["va"],
            "mode": 0o755,
            "owner": None,
        },
        {
            "key": "va_link_msm",
            "path": dri_dir / "msm_drv_video.so",
            "kind": "symlink",
            "link_target": "qcom_drv_video.so",
        },
        {
            "key": "va_link_v4l2",
            "path": dri_dir / "v4l2_drv_video.so",
            "kind": "symlink",
            "link_target": "qcom_drv_video.so",
        },
        {
            "key": "mpv_conf",
            "path": ROOT / "etc/mpv/mpv.conf",
            "kind": "file",
            "src": files["mpv"],
            "mode": 0o644,
            "owner": None,
        },
    ]
    if user_info is not None:
        uid, gid, home = user_info
        targets.append(
            {
                "key": "chrome_flags",
                "path": home / ".config/chrome-flags.conf",
                "kind": "file",
                "src": files["chrome"],
                "mode": 0o644,
                "owner": (uid, gid),
            }
        )
    return targets


def is_target_applied(spec: dict) -> bool:
    path: Path = spec["path"]
    if spec["kind"] == "symlink":
        return path.is_symlink() and os.readlink(path) == spec["link_target"]
    return path.is_file() and not path.is_symlink() and sha256_file(path) == sha256_file(spec["src"])


def do_check(files: dict[str, Path], user_info: tuple[int, int, Path] | None) -> None:
    missing_libs = check_runtime_libs()
    if missing_libs:
        die(f"缺少运行库依赖：{', '.join(missing_libs)}（请先确认已安装 libva2 / Mesa）。")
    targets = plan_targets(files, user_info)
    applied_count = 0
    for spec in targets:
        state = "已匹配" if is_target_applied(spec) else (
            "已存在（内容不同，应用时将备份）" if (spec["path"].exists() or spec["path"].is_symlink()) else "未安装"
        )
        if state == "已匹配":
            applied_count += 1
        print(f"- {spec['path']}: {state}")

    if user_info is not None:
        user_env = user_info[2] / ".config/environment.d/80-tb710fu-gpu.conf"
        if user_env.exists():
            print(f"提示：检测到用户级配置 {user_env}，它会优先于 /etc/environment.d/80-tb710fu-gpu.conf。")

    if STATE_FILE.is_file():
        print(f"备份状态文件已存在：{STATE_FILE}")
    print(
        f"检查通过：{applied_count}/{len(targets)} 项已与当前优化一致，"
        f"VA-API 驱动校验通过（{EXPECTED_VA_SHA256[:12]}）。"
    )


def load_state() -> dict | None:
    if not STATE_FILE.is_file():
        return None
    return json.loads(STATE_FILE.read_text(encoding="utf-8"))


def save_state(state: dict) -> None:
    BACKUP_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, tmp_name = tempfile.mkstemp(prefix=".state-", dir=str(BACKUP_DIR))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(state, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, STATE_FILE)
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def do_apply(files: dict[str, Path], user_info: tuple[int, int, Path] | None) -> None:
    if not TEST_ROOT_ENV and os.geteuid() != 0:
        die("应用显卡与 VA-API 优化需要管理员权限（请通过修复助手或 sudo 运行）。")
    missing_libs = check_runtime_libs()
    if missing_libs:
        die(f"缺少运行库依赖：{', '.join(missing_libs)}（请先安装 libva2 及 Mesa 运行库）。")

    targets = plan_targets(files, user_info)
    state = load_state() or {"schema_version": 1, "entries": {}}
    entries: dict = state["entries"]
    BACKUP_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    backup_files_dir = BACKUP_DIR / "files"
    backup_files_dir.mkdir(parents=True, exist_ok=True, mode=0o700)

    for spec in targets:
        key = spec["key"]
        path: Path = spec["path"]
        if key not in entries:
            before = describe_path(path)
            backup_rel = None
            if before["kind"] == "file":
                backup_rel = f"files/{key}.orig"
                shutil.copy2(path, BACKUP_DIR / backup_rel)
            entries[key] = {
                "path": str(path),
                "before": before,
                "backup_rel": backup_rel,
            }

        if spec["kind"] == "file":
            if spec["owner"] is not None and not TEST_ROOT_ENV:
                path.parent.mkdir(parents=True, exist_ok=True)
                try:
                    if path.parent.stat().st_uid == 0:
                        os.chown(path.parent, spec["owner"][0], spec["owner"][1])
                except OSError:
                    pass
            atomic_write_file(path, spec["src"], spec["mode"], spec["owner"])
            entries[key]["installed"] = {
                "kind": "file",
                "sha256": sha256_file(spec["src"]),
            }
        else:
            atomic_symlink(path, spec["link_target"])
            entries[key]["installed"] = {
                "kind": "symlink",
                "target": spec["link_target"],
            }

    save_state(state)

    if user_info is not None:
        user_env = user_info[2] / ".config/environment.d/80-tb710fu-gpu.conf"
        if user_env.exists():
            print(
                f"注意：检测到用户级配置 {user_env}，它会覆盖 /etc/environment.d/80-tb710fu-gpu.conf；"
                "如需统一使用系统配置，请核对后自行移除用户级副本。"
            )

    print("已安装 TB710FU 显卡与 VA-API 硬解优化：")
    for spec in targets:
        print(f"  - {spec['path']}")
    print("请保存工作并注销重新登录（或重启），使环境变量与硬件解码生效。")
    print("验证方法：重新登录后在终端运行 vainfo（应显示 Iris V4L2 stateful VA-API backend），并用 mpv / Chrome 验证硬解。")


def do_rollback() -> None:
    if not TEST_ROOT_ENV and os.geteuid() != 0:
        die("回退显卡与 VA-API 优化需要管理员权限。")
    state = load_state()
    if state is None:
        print("未找到本条目的安装备份记录，无需回退。")
        return

    entries: dict = state.get("entries", {})
    skipped = []
    for key, rec in list(entries.items()):
        path = Path(rec["path"])
        installed = rec.get("installed", {})
        before = rec.get("before", {"kind": "absent"})

        # Check whether the installed file was modified afterwards by the user.
        if installed.get("kind") == "file":
            if path.is_symlink() or (path.is_file() and sha256_file(path) != installed.get("sha256")):
                skipped.append((key, str(path)))
                continue
        elif installed.get("kind") == "symlink":
            if path.exists() or path.is_symlink():
                if not path.is_symlink() or os.readlink(path) != installed.get("target"):
                    skipped.append((key, str(path)))
                    continue

        if before["kind"] == "absent":
            if path.is_symlink() or path.is_file():
                path.unlink()
        elif before["kind"] == "symlink":
            atomic_symlink(path, before["target"])
        elif before["kind"] == "file":
            backup_path = BACKUP_DIR / rec["backup_rel"]
            if not backup_path.is_file():
                skipped.append((key, str(path)))
                continue
            owner = (before["uid"], before["gid"]) if not TEST_ROOT_ENV else None
            atomic_write_file(path, backup_path, before["mode"], owner)
        del entries[key]

    if skipped:
        save_state(state)
        print("部分文件在安装后被手动修改或缺少备份，已保留现状未覆盖：")
        for key, path_str in skipped:
            print(f"  - {path_str}（原备份保留在 {BACKUP_DIR}）")
        die("回退未完全完成，请人工核对上述文件后重试。")

    shutil.rmtree(BACKUP_DIR, ignore_errors=True)
    print("已完整回退 TB710FU 显卡与 VA-API 硬解优化，注销重新登录后生效。")


def main() -> None:
    if len(sys.argv) != 2 or sys.argv[1] not in ("check", "apply", "rollback"):
        die("用法：install.py <check|apply|rollback>", code=2)
    action = sys.argv[1]
    check_platform()
    user_info = resolve_invoking_user()
    if action == "rollback":
        do_rollback()
        return
    files = check_attachments()
    if action == "check":
        do_check(files, user_info)
    else:
        do_apply(files, user_info)


if __name__ == "__main__":
    main()
