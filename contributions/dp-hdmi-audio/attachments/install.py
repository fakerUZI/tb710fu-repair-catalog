#!/usr/bin/env python3
"""Installer for TB710FU HDMI/DisplayPort audio & HBR3 display support (U-Boot, 7.2.6-tb710fu-20261124)."""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import os
import platform
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

TARGET_KERNEL = "7.2.6-tb710fu-20261124"
EXPECTED_MODULE_SHA256 = "1a9f3376fe5456e8c85d0ea1e1d3c079f15e1c61491e727ec0980794c2eecb85"
EXPECTED_TPLG_SHA256 = "89b06aa63255be86133d5b1ba524d6bb7255d84d38d1a3f4ca975745fced034a"

DP_CONTROLLER_PATH = "/soc@0/display-subsystem@ae00000/displayport-controller@af54000"
DP_ENDPOINT_PATH = f"{DP_CONTROLLER_PATH}/ports/port@1/endpoint"
HBR3_FREQS = (1620000000, 2700000000, 5400000000, 8100000000)
HBR2_FREQS = (1620000000, 2700000000, 5400000000)

ENTRY_NAME = "tb710fu-dp-audio.conf"
DTB_REL_PATH = "/boot/tb710fu-dp-audio.dtb"
FW_CLASS_PATH = "/lib/firmware/tb710fu-monitor"

ATTACHMENTS = Path(__file__).resolve().parent
TEST_ROOT_ENV = os.environ.get("TB710FU_TEST_ROOT", "").strip()
ROOT = Path(TEST_ROOT_ENV).resolve() if TEST_ROOT_ENV else Path("/")
BACKUP_DIR = ROOT / "var/backups/tb710fu-dp-audio"
STATE_FILE = BACKUP_DIR / "state.json"

# Flattened Device Tree (DTB v17) constants.
FDT_MAGIC = 0xD00DFEED
FDT_BEGIN_NODE = 1
FDT_END_NODE = 2
FDT_PROP = 3
FDT_NOP = 4
FDT_END = 9


@dataclass
class FdtNode:
    name: str
    props: list[tuple[str, bytes]] = field(default_factory=list)
    children: list["FdtNode"] = field(default_factory=list)

    def get_prop(self, name: str) -> bytes | None:
        for k, v in self.props:
            if k == name:
                return v
        return None

    def set_prop(self, name: str, value: bytes) -> None:
        for idx, (k, _) in enumerate(self.props):
            if k == name:
                self.props[idx] = (name, value)
                return
        self.props.append((name, value))

    def get_child(self, name: str) -> "FdtNode | None":
        for child in self.children:
            if child.name == name:
                return child
        return None

    def find_path(self, path: str) -> "FdtNode | None":
        parts = [p for p in path.split("/") if p]
        cur: FdtNode | None = self
        for part in parts:
            if cur is None:
                return None
            cur = cur.get_child(part)
        return cur


def _align4(offset: int) -> int:
    return (offset + 3) & ~3


def parse_dtb(blob: bytes) -> tuple[FdtNode, list[tuple[int, int]], int]:
    if len(blob) < 40:
        raise ValueError("DTB 文件过小。")
    (
        magic,
        totalsize,
        off_struct,
        off_strings,
        off_rsvmap,
        version,
        last_comp,
        boot_cpu,
        size_strings,
        size_struct,
    ) = struct.unpack_from(">10I", blob, 0)
    if magic != FDT_MAGIC:
        raise ValueError("无效的 DTB 魔数。")
    if version < 17 or last_comp > 16:
        raise ValueError(f"不支持的 DTB 版本：{version}（兼容版本 {last_comp}）。")
    if totalsize > len(blob) or off_struct + size_struct > totalsize or off_strings + size_strings > totalsize:
        raise ValueError("DTB 头部偏移或长度越界。")

    rsvmap: list[tuple[int, int]] = []
    pos = off_rsvmap
    while pos + 16 <= totalsize:
        addr, size = struct.unpack_from(">QQ", blob, pos)
        pos += 16
        if addr == 0 and size == 0:
            break
        rsvmap.append((addr, size))

    strings = blob[off_strings : off_strings + size_strings]

    def read_str(off: int) -> str:
        end = strings.find(b"\x00", off)
        if end < 0:
            raise ValueError("DTB 字符串表缺少 NUL 终止符。")
        return strings[off:end].decode("ascii")

    struct_end = off_struct + size_struct
    pos = off_struct
    stack: list[FdtNode] = []
    root: FdtNode | None = None

    while pos < struct_end:
        (token,) = struct.unpack_from(">I", blob, pos)
        pos += 4
        if token == FDT_NOP:
            continue
        if token == FDT_BEGIN_NODE:
            end = blob.find(b"\x00", pos, struct_end)
            if end < 0:
                raise ValueError("DTB 节点名缺少 NUL 终止符。")
            name = blob[pos:end].decode("ascii")
            pos = _align4(end + 1)
            node = FdtNode(name=name)
            if stack:
                stack[-1].children.append(node)
            else:
                if root is not None:
                    raise ValueError("DTB 包含多个根节点。")
                root = node
            stack.append(node)
        elif token == FDT_END_NODE:
            if not stack:
                raise ValueError("DTB END_NODE 嵌套不匹配。")
            stack.pop()
        elif token == FDT_PROP:
            if not stack:
                raise ValueError("DTB PROP 出现在根节点外部。")
            prop_len, nameoff = struct.unpack_from(">II", blob, pos)
            pos += 8
            val = blob[pos : pos + prop_len]
            pos = _align4(pos + prop_len)
            stack[-1].props.append((read_str(nameoff), val))
        elif token == FDT_END:
            break
        else:
            raise ValueError(f"未知的 DTB 令牌：0x{token:x}")

    if root is None or stack:
        raise ValueError("DTB 结构不完整。")
    return root, rsvmap, boot_cpu


def serialize_dtb(root: FdtNode, rsvmap: list[tuple[int, int]], boot_cpu: int) -> bytes:
    strings_buf = bytearray()
    string_offsets: dict[str, int] = {}

    def intern(name: str) -> int:
        if name not in string_offsets:
            string_offsets[name] = len(strings_buf)
            strings_buf.extend(name.encode("ascii") + b"\x00")
        return string_offsets[name]

    struct_buf = bytearray()

    def emit(node: FdtNode) -> None:
        struct_buf.extend(struct.pack(">I", FDT_BEGIN_NODE))
        raw_name = node.name.encode("ascii") + b"\x00"
        struct_buf.extend(raw_name)
        pad = _align4(len(raw_name)) - len(raw_name)
        if pad:
            struct_buf.extend(b"\x00" * pad)
        for prop_name, val in node.props:
            struct_buf.extend(struct.pack(">III", FDT_PROP, len(val), intern(prop_name)))
            struct_buf.extend(val)
            vpad = _align4(len(val)) - len(val)
            if vpad:
                struct_buf.extend(b"\x00" * vpad)
        for child in node.children:
            emit(child)
        struct_buf.extend(struct.pack(">I", FDT_END_NODE))

    emit(root)
    struct_buf.extend(struct.pack(">I", FDT_END))

    rsv_buf = bytearray()
    for addr, size in rsvmap:
        rsv_buf.extend(struct.pack(">QQ", addr, size))
    rsv_buf.extend(struct.pack(">QQ", 0, 0))

    header_size = 40
    off_rsvmap = (header_size + 7) & ~7  # 40 is already 8-byte aligned
    off_struct = off_rsvmap + len(rsv_buf)
    off_strings = off_struct + len(struct_buf)
    totalsize = off_strings + len(strings_buf)

    header = struct.pack(
        ">10I",
        FDT_MAGIC,
        totalsize,
        off_struct,
        off_strings,
        off_rsvmap,
        17,
        16,
        boot_cpu,
        len(strings_buf),
        len(struct_buf),
    )
    return header + bytes(rsv_buf) + bytes(struct_buf) + bytes(strings_buf)


def collect_phandles(node: FdtNode, out: set[int]) -> None:
    for prop_name in ("phandle", "linux,phandle"):
        raw = node.get_prop(prop_name)
        if raw is not None and len(raw) == 4:
            out.add(struct.unpack(">I", raw)[0])
    for child in node.children:
        collect_phandles(child, out)


def patch_tb710fu_dtb(base_blob: bytes, max_link_rate: str) -> tuple[bytes, dict]:
    root, rsvmap, boot_cpu = parse_dtb(base_blob)

    dp_node = root.find_path(DP_CONTROLLER_PATH)
    if dp_node is None:
        raise ValueError(f"基线设备树缺少 DP 控制器节点：{DP_CONTROLLER_PATH}")
    sound_node = root.find_path("/sound")
    if sound_node is None:
        raise ValueError("基线设备树缺少 /sound 节点。")
    spk_cpu = root.find_path("/sound/aw-spk-dai-link/cpu")
    spk_plat = root.find_path("/sound/aw-spk-dai-link/platform")
    if spk_cpu is None or spk_plat is None:
        raise ValueError("基线设备树缺少 /sound/aw-spk-dai-link，无法自动解析 AudioReach phandle。")

    cpu_dai = spk_cpu.get_prop("sound-dai")
    plat_dai = spk_plat.get_prop("sound-dai")
    if cpu_dai is None or len(cpu_dai) < 8 or plat_dai is None or len(plat_dai) != 4:
        raise ValueError("基线设备树的 aw-spk-dai-link sound-dai 格式异常。")

    q6apmbedai_phandle = struct.unpack_from(">I", cpu_dai, 0)[0]
    q6apm_phandle = struct.unpack_from(">I", plat_dai, 0)[0]

    used_phandles: set[int] = set()
    collect_phandles(root, used_phandles)

    dp_phandle_raw = dp_node.get_prop("phandle")
    if dp_phandle_raw is not None and len(dp_phandle_raw) == 4:
        dp_phandle = struct.unpack(">I", dp_phandle_raw)[0]
    else:
        dp_phandle = max(used_phandles, default=0) + 1
        dp_node.set_prop("phandle", struct.pack(">I", dp_phandle))

    endpoint = root.find_path(DP_ENDPOINT_PATH)
    if endpoint is None:
        raise ValueError(f"基线设备树缺少 DP endpoint 节点：{DP_ENDPOINT_PATH}")

    existing_freqs = endpoint.get_prop("link-frequencies")
    if max_link_rate == "hbr2":
        endpoint.set_prop(
            "link-frequencies",
            b"".join(struct.pack(">Q", f) for f in HBR2_FREQS),
        )
        link_rate_note = "HBR2 (5.4 Gbps 上限)"
    elif existing_freqs is None:
        endpoint.set_prop(
            "link-frequencies",
            b"".join(struct.pack(">Q", f) for f in HBR3_FREQS),
        )
        link_rate_note = "HBR3 (8.1 Gbps)"
    else:
        link_rate_note = "沿用基线 link-frequencies"

    dp_link = sound_node.get_child("dp0-dai-link")
    if dp_link is None:
        dp_link = FdtNode(name="dp0-dai-link")
        sound_node.children.append(dp_link)
    dp_link.set_prop("link-name", b"DisplayPort0 Playback\x00")
    dp_link.children = [
        FdtNode(name="codec", props=[("sound-dai", struct.pack(">I", dp_phandle))]),
        FdtNode(
            name="cpu",
            props=[("sound-dai", struct.pack(">II", q6apmbedai_phandle, 104))],
        ),
        FdtNode(
            name="platform", props=[("sound-dai", struct.pack(">I", q6apm_phandle))]
        ),
    ]

    patched = serialize_dtb(root, rsvmap, boot_cpu)
    # Round-trip self-check.
    check_root, _, _ = parse_dtb(patched)
    check_cpu = check_root.find_path("/sound/dp0-dai-link/cpu")
    check_codec = check_root.find_path("/sound/dp0-dai-link/codec")
    if (
        check_cpu is None
        or check_codec is None
        or check_cpu.get_prop("sound-dai") != struct.pack(">II", q6apmbedai_phandle, 104)
        or check_codec.get_prop("sound-dai") != struct.pack(">I", dp_phandle)
    ):
        raise ValueError("生成的设备树自检失败。")

    meta = {
        "q6apmbedai_phandle": hex(q6apmbedai_phandle),
        "q6apm_phandle": hex(q6apm_phandle),
        "dp_phandle": hex(dp_phandle),
        "link_rate": link_rate_note,
    }
    return patched, meta


def die(message: str, code: int = 1) -> None:
    print(f"错误：{message}", file=sys.stderr)
    raise SystemExit(code)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def check_platform() -> None:
    if TEST_ROOT_ENV:
        return
    if platform.system() != "Linux" or platform.machine() != "aarch64":
        die(f"仅支持 Linux aarch64（当前：{platform.system()} {platform.machine()}）。")
    release = platform.release()
    if release != TARGET_KERNEL:
        die(
            f"此条目包含与 {TARGET_KERNEL} 精确匹配的内核音频模块，"
            f"当前运行内核为 {release}，已停止操作。"
        )


def check_attachments() -> dict[str, Path]:
    needed = {
        "module": ATTACHMENTS / "snd-q6apm.ko",
        "tplg": ATTACHMENTS / "Lenovo-TB710FU-tplg.bin",
        "depmod": ATTACHMENTS / "95-tb710fu-dp-audio.conf",
        "daemon": ATTACHMENTS / "tb710fu-dp-audio.py",
        "service": ATTACHMENTS / "tb710fu-dp-audio.service",
        "wp": ATTACHMENTS / "99-tb710fu-disable-unused-pcm.conf",
    }
    for path in needed.values():
        if not path.is_file():
            die(f"缺少附件：{path.name}")
    mod_sha = sha256_file(needed["module"])
    if mod_sha != EXPECTED_MODULE_SHA256:
        die(f"snd-q6apm.ko 校验失败：期望 {EXPECTED_MODULE_SHA256}，实际 {mod_sha}。")
    tplg_sha = sha256_file(needed["tplg"])
    if tplg_sha != EXPECTED_TPLG_SHA256:
        die(f"Lenovo-TB710FU-tplg.bin 校验失败：期望 {EXPECTED_TPLG_SHA256}，实际 {tplg_sha}。")
    return needed


def parse_loader_conf(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(None, 1)
        if len(parts) == 2:
            out[parts[0]] = parts[1].strip()
    return out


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


def resolve_uboot_baseline(state: dict | None) -> tuple[Path, str, Path, Path]:
    loader_conf = ROOT / "loader/loader.conf"
    entries_dir = ROOT / "loader/entries"
    if not loader_conf.is_file() or not entries_dir.is_dir():
        die(
            "未检测到 U-Boot 启动配置（/loader/loader.conf 与 /loader/entries）。"
            "请先在修复助手中完成「Ubuntu 启动器切换到 U-Boot」并确认重启后再安装本条目。"
        )
    parsed = parse_loader_conf(loader_conf.read_text(encoding="utf-8"))
    default_entry = parsed.get("default", "").strip()
    if not default_entry:
        die("/loader/loader.conf 缺少 default 条目。")

    if default_entry == ENTRY_NAME and state and state.get("base_entry"):
        base_entry_name = state["base_entry"]
    elif default_entry == ENTRY_NAME:
        candidates = sorted(
            p.name for p in entries_dir.glob("*.conf") if p.name != ENTRY_NAME
        )
        if not candidates:
            die("未找到可用于派生设备树的原版 U-Boot 启动项。")
        base_entry_name = "ubuntu.conf" if "ubuntu.conf" in candidates else candidates[0]
    else:
        base_entry_name = default_entry

    base_entry_path = entries_dir / base_entry_name
    if not base_entry_path.is_file():
        die(f"找不到默认启动项文件：{base_entry_path}")

    dtb_rel = None
    for raw in base_entry_path.read_text(encoding="utf-8").splitlines():
        stripped = raw.strip()
        if stripped.startswith("devicetree "):
            dtb_rel = stripped.split(None, 1)[1].strip()
            break
    if not dtb_rel or not dtb_rel.startswith("/"):
        die(f"启动项 {base_entry_path} 缺少有效的 devicetree 配置。")

    base_dtb_path = ROOT / dtb_rel.lstrip("/")
    if not base_dtb_path.is_file():
        die(f"启动项指向的设备树文件不存在：{base_dtb_path}")

    return loader_conf, base_entry_name, base_entry_path, base_dtb_path


def build_entry_text(base_text: str, max_link_rate: str) -> str:
    title = (
        "Ubuntu (TB710FU HDMI/DP Audio HBR2)"
        if max_link_rate == "hbr2"
        else "Ubuntu (TB710FU HDMI/DP Audio)"
    )
    out_lines: list[str] = []
    saw_title = False
    saw_dtb = False
    saw_options = False
    for raw in base_text.splitlines():
        stripped = raw.strip()
        if stripped.startswith("title "):
            out_lines.append(f"title {title}")
            saw_title = True
        elif stripped.startswith("devicetree "):
            out_lines.append(f"devicetree {DTB_REL_PATH}")
            saw_dtb = True
        elif stripped.startswith("options "):
            tokens = [
                tok
                for tok in stripped.split()[1:]
                if not tok.startswith("firmware_class.path=")
            ]
            tokens.append(f"firmware_class.path={FW_CLASS_PATH}")
            out_lines.append("options " + " ".join(tokens))
            saw_options = True
        else:
            out_lines.append(raw)
    if not saw_title:
        out_lines.insert(0, f"title {title}")
    if not saw_dtb:
        out_lines.append(f"devicetree {DTB_REL_PATH}")
    if not saw_options:
        out_lines.append(f"options firmware_class.path={FW_CLASS_PATH}")
    return "\n".join(out_lines) + "\n"


def update_loader_conf_text(orig_text: str) -> str:
    out_lines: list[str] = []
    saw_default = False
    saw_timeout = False
    for raw in orig_text.splitlines():
        stripped = raw.strip()
        if stripped.startswith("default "):
            out_lines.append(f"default {ENTRY_NAME}")
            saw_default = True
        elif stripped.startswith("timeout "):
            val_str = stripped.split(None, 1)[1].strip()
            timeout_val = int(val_str) if val_str.isdigit() else 3
            out_lines.append(f"timeout {max(timeout_val, 3)}")
            saw_timeout = True
        else:
            out_lines.append(raw)
    if not saw_default:
        out_lines.insert(0, f"default {ENTRY_NAME}")
    if not saw_timeout:
        out_lines.append("timeout 3")
    return "\n".join(out_lines) + "\n"


def describe_path(path: Path) -> dict:
    if path.is_symlink():
        return {"kind": "symlink", "target": os.readlink(path)}
    if path.is_file():
        st = path.lstat()
        return {
            "kind": "file",
            "sha256": sha256_file(path),
            "mode": stat.S_IMODE(st.st_mode),
        }
    if path.exists():
        die(f"目标路径不是普通文件或符号链接：{path}")
    return {"kind": "absent"}


def atomic_write_bytes(target: Path, data: bytes, mode: int) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".tb710fu-dp-", dir=str(target.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.chmod(tmp_path, mode)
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


def verify_dtb_with_fdtget(dtb_bytes: bytes) -> None:
    fdtget = shutil.which("fdtget")
    if not fdtget:
        return
    with tempfile.NamedTemporaryFile(prefix="tb710fu-dtb-", suffix=".dtb", delete=False) as tf:
        tf.write(dtb_bytes)
        tmp_dtb = Path(tf.name)
    try:
        proc = subprocess.run(
            [fdtget, "-t", "x", str(tmp_dtb), "/sound/dp0-dai-link/cpu", "sound-dai"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if proc.returncode != 0 or not proc.stdout.strip().endswith(" 68"):
            die(f"fdtget 校验生成的设备树失败：{proc.stderr.strip() or proc.stdout.strip()}")
    finally:
        tmp_dtb.unlink(missing_ok=True)


def run_depmod() -> None:
    if TEST_ROOT_ENV:
        return
    depmod = shutil.which("depmod") or "/usr/sbin/depmod"
    if not os.path.exists(depmod):
        die("缺少 depmod 命令。")
    proc = subprocess.run(
        [depmod, "-a", TARGET_KERNEL],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if proc.returncode != 0:
        die(f"depmod 执行失败：{proc.stderr.strip()}")


def get_max_link_rate() -> str:
    val = os.environ.get("TB710FU_DP_MAX_LINK_RATE", "hbr3").strip().lower()
    if val not in ("hbr3", "hbr2"):
        die(f"TB710FU_DP_MAX_LINK_RATE 只支持 hbr3 或 hbr2（收到：{val}）。")
    return val


def do_check(files: dict[str, Path]) -> None:
    state = load_state()
    loader_conf, base_entry_name, base_entry_path, base_dtb_path = resolve_uboot_baseline(state)
    max_rate = get_max_link_rate()

    stock_mod = ROOT / f"lib/modules/{TARGET_KERNEL}/kernel/sound/soc/qcom/qdsp6/snd-q6apm.ko"
    usr_stock_mod = ROOT / f"usr/lib/modules/{TARGET_KERNEL}/kernel/sound/soc/qcom/qdsp6/snd-q6apm.ko"
    if not stock_mod.is_file() and not usr_stock_mod.is_file():
        die(f"未找到目标内核的 snd-q6apm.ko 基线模块（{TARGET_KERNEL}）。")

    for cmd in ("pactl", "amixer"):
        if not TEST_ROOT_ENV and not shutil.which(cmd):
            die(f"缺少运行时依赖命令：{cmd}（请安装 pulseaudio-utils / alsa-utils）。")

    try:
        patched_dtb, meta = patch_tb710fu_dtb(base_dtb_path.read_bytes(), max_rate)
    except ValueError as exc:
        die(f"基线设备树预检失败：{exc}")
    verify_dtb_with_fdtget(patched_dtb)

    print(f"U-Boot 基线启动项：{base_entry_name} -> 设备树 {base_dtb_path}")
    print(
        f"设备树预检通过：q6apmbedai={meta['q6apmbedai_phandle']}、"
        f"q6apm={meta['q6apm_phandle']}、dp={meta['dp_phandle']}、链路={meta['link_rate']}"
    )
    print(f"音频模块校验通过：snd-q6apm.ko ({EXPECTED_MODULE_SHA256[:12]})")
    print(f"拓扑固件校验通过：Lenovo-TB710FU-tplg.bin ({EXPECTED_TPLG_SHA256[:12]})")

    legacy_service = ROOT / "etc/systemd/user/tb710fu-monitor-audio.service"
    if legacy_service.exists():
        print(
            f"提示：检测到旧版服务文件 {legacy_service}；"
            "如本机已启用旧版或自定义 monitor-audio 服务，请确认避免双服务同时争抢 DP 音频节点。"
        )

    if STATE_FILE.is_file():
        print(f"本条目已安装（备份位于 {BACKUP_DIR}）。")
    else:
        print("检查通过，可以安全执行 apply 安装。")


def do_apply(files: dict[str, Path]) -> None:
    if not TEST_ROOT_ENV and os.geteuid() != 0:
        die("安装 DP / HDMI 音频优化需要管理员权限（请通过修复助手或 sudo 运行）。")

    state = load_state()
    loader_conf, base_entry_name, base_entry_path, base_dtb_path = resolve_uboot_baseline(state)
    max_rate = get_max_link_rate()
    keep_default = os.environ.get("TB710FU_DP_AUDIO_KEEP_DEFAULT", "").strip() == "1"

    mod_root = (
        ROOT / f"usr/lib/modules/{TARGET_KERNEL}"
        if (ROOT / f"usr/lib/modules/{TARGET_KERNEL}").is_dir()
        else ROOT / f"lib/modules/{TARGET_KERNEL}"
    )
    if not (mod_root / "kernel/sound/soc/qcom/qdsp6/snd-q6apm.ko").is_file():
        die(f"未找到目标内核的 snd-q6apm.ko 基线模块（{mod_root}）。")

    try:
        patched_dtb, meta = patch_tb710fu_dtb(base_dtb_path.read_bytes(), max_rate)
    except ValueError as exc:
        die(f"生成设备树失败：{exc}")
    verify_dtb_with_fdtget(patched_dtb)

    entry_text = build_entry_text(base_entry_path.read_text(encoding="utf-8"), max_rate)

    if state is None:
        state = {"schema_version": 1, "base_entry": base_entry_name, "entries": {}}
    entries: dict = state["entries"]
    BACKUP_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    backup_files_dir = BACKUP_DIR / "files"
    backup_files_dir.mkdir(parents=True, exist_ok=True, mode=0o700)

    plan: list[tuple[str, Path, str, bytes | str, int]] = [
        ("dtb", ROOT / DTB_REL_PATH.lstrip("/"), "file", patched_dtb, 0o644),
        ("boot_entry", ROOT / "loader/entries" / ENTRY_NAME, "file", entry_text.encode("utf-8"), 0o644),
        (
            "tplg",
            ROOT / "lib/firmware/tb710fu-monitor/qcom/sm8650/Lenovo-TB710FU-tplg.bin",
            "file",
            files["tplg"].read_bytes(),
            0o644,
        ),
        (
            "module",
            mod_root / "updates/tb710fu-dp-audio/snd-q6apm.ko",
            "file",
            files["module"].read_bytes(),
            0o644,
        ),
        (
            "depmod_conf",
            ROOT / "etc/depmod.d/95-tb710fu-dp-audio.conf",
            "file",
            files["depmod"].read_bytes(),
            0o644,
        ),
        (
            "wp_conf",
            ROOT / "etc/wireplumber/wireplumber.conf.d/99-tb710fu-disable-unused-pcm.conf",
            "file",
            files["wp"].read_bytes(),
            0o644,
        ),
        (
            "daemon",
            ROOT / "usr/local/libexec/tb710fu-dp-audio.py",
            "file",
            files["daemon"].read_bytes(),
            0o755,
        ),
        (
            "service",
            ROOT / "etc/systemd/user/tb710fu-dp-audio.service",
            "file",
            files["service"].read_bytes(),
            0o644,
        ),
        (
            "service_want",
            ROOT / "etc/systemd/user/graphical-session.target.wants/tb710fu-dp-audio.service",
            "symlink",
            "/etc/systemd/user/tb710fu-dp-audio.service",
            0o777,
        ),
    ]
    if not keep_default:
        new_loader = update_loader_conf_text(loader_conf.read_text(encoding="utf-8"))
        plan.append(("loader_conf", loader_conf, "file", new_loader.encode("utf-8"), 0o644))

    for key, path, kind, payload, mode in plan:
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
        if kind == "file":
            assert isinstance(payload, bytes)
            atomic_write_bytes(path, payload, mode)
            entries[key]["installed"] = {
                "kind": "file",
                "sha256": hashlib.sha256(payload).hexdigest(),
            }
        else:
            assert isinstance(payload, str)
            atomic_symlink(path, payload)
            entries[key]["installed"] = {
                "kind": "symlink",
                "target": payload,
            }

    save_state(state)
    run_depmod()

    print("已安装 TB710FU DP / HDMI 外接屏音频优化：")
    print(f"  - 新建独立设备树：{DTB_REL_PATH}（链路模式：{meta['link_rate']}）")
    print(f"  - 新建独立启动项：/loader/entries/{ENTRY_NAME}（保留原 {base_entry_name} 不变）")
    if keep_default:
        print("  - 已按 TB710FU_DP_AUDIO_KEEP_DEFAULT=1 保留原默认启动项，重启时可在 U-Boot 菜单手动选择新项。")
    else:
        print(f"  - 已将默认启动项切换为 {ENTRY_NAME}（timeout >= 3s，随时可在 U-Boot 菜单选回 {base_entry_name}）。")
    print("  - 已安装 AudioReach 拓扑固件、snd-q6apm.ko 模块覆盖、WirePlumber 规则与用户态热插拔音频服务。")
    print("请保存工作并重启平板以加载新设备树、拓扑固件与音频模块。")


def remove_empty_parents(path: Path, stop_at: Path) -> None:
    cur = path.parent
    while cur != stop_at and cur != cur.parent:
        try:
            cur.rmdir()
        except OSError:
            break
        cur = cur.parent


def do_rollback() -> None:
    if not TEST_ROOT_ENV and os.geteuid() != 0:
        die("回退 DP / HDMI 音频优化需要管理员权限。")
    state = load_state()
    if state is None:
        print("未找到本条目的安装备份记录，无需回退。")
        return

    entries: dict = state.get("entries", {})
    skipped: list[tuple[str, str]] = []
    # Restore loader_conf first so boot entry stays valid during rollback.
    ordered_keys = sorted(entries.keys(), key=lambda k: (0 if k == "loader_conf" else 1, k))

    for key in ordered_keys:
        rec = entries[key]
        path = Path(rec["path"])
        installed = rec.get("installed", {})
        before = rec.get("before", {"kind": "absent"})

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
                if key in ("tplg", "module"):
                    remove_empty_parents(path, ROOT / "lib")
        elif before["kind"] == "symlink":
            atomic_symlink(path, before["target"])
        elif before["kind"] == "file":
            backup_path = BACKUP_DIR / rec["backup_rel"]
            if not backup_path.is_file():
                skipped.append((key, str(path)))
                continue
            atomic_write_bytes(path, backup_path.read_bytes(), before["mode"])
        del entries[key]

    run_depmod()

    if skipped:
        save_state(state)
        print("部分文件在安装后被手动修改或缺少备份，已保留现状未覆盖：")
        for _, path_str in skipped:
            print(f"  - {path_str}（原备份保留在 {BACKUP_DIR}）")
        die("回退未完全完成，请人工核对上述文件后重试。")

    shutil.rmtree(BACKUP_DIR, ignore_errors=True)
    print("已完整回退 TB710FU DP / HDMI 音频优化，重启平板后恢复原有启动项与音频驱动。")


def main() -> None:
    if len(sys.argv) != 2 or sys.argv[1] not in ("check", "apply", "rollback"):
        die("用法：install.py <check|apply|rollback>", code=2)
    action = sys.argv[1]
    check_platform()
    if action == "rollback":
        do_rollback()
        return
    files = check_attachments()
    if action == "check":
        do_check(files)
    else:
        do_apply(files)


if __name__ == "__main__":
    main()
