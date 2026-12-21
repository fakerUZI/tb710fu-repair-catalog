# TB710FU 外接屏 DP / HDMI 音频与 HBR3 支持

适用于联想小新 Pad Pro GT（TB710FU，SM8650）Ubuntu 26.04 ARM64，要求已运行内核 `7.2.6-tb710fu-20261124` 并已完成「Ubuntu 启动器切换到 U-Boot（`ubuntu-uboot-uefi`）」。

## 问题与原理

TB710FU 原版 1124 内核与拓扑中存在四处限制，导致 USB-C DP / HDMI 扩展坞或显示器无法输出音频：

1. **设备树缺少 DP 音频 DAI Link**：`/sound` 节点未声明 `dp0-dai-link`（将 `q6apmbedai 104` / `DISPLAY_PORT_RX_0` 连接到 `displayport-controller@af54000`），且 DP endpoint 未启用 HBR3（8.1 Gbps）链路速率。
2. **AudioReach 拓扑缺少 DP 路由**：原版 `/lib/firmware/qcom/sm8650/Lenovo-TB710FU-tplg.bin` 仅包含内置 4 扬声器与麦克风图，缺少 `device104.display_port_rx1` 与 `DISPLAY_PORT_RX_0 Audio Mixer MultiMedia2` 路由。
3. **内核 `snd-q6apm` 强制 4 声道升混**：原版 TB710FU `q6apm.c` 将所有 `MODULE_ID_MFC` / `MODULE_ID_DATA_LOGGING` 强制转为 4ch/S32（用于 4 扬声器 TDM），破坏了 `MultiMedia2`（graph 1）→ `DISPLAY_PORT_RX_0`（graph 104）的原生 2ch S16_LE 流；此外回移了上游 Linux 7.2.6 的 3 处 AudioReach 修正（24-bit 容器宽度、拓扑断开归属校验、ring wrap 硬件指针）。
4. **用户态热插拔与 PCM 隔离**：PipeWire/WirePlumber 在外屏未连接时不应占用 `hw:0,1`（MultiMedia2），连接支持 CEA-861 Basic Audio 的 DP/HDMI 显示器时再打开混音器路由并加载 `module-alsa-sink`，拔线或切换显示器时自动清理并切回内置扬声器。

## 安装内容（全部采用并列文件，不破坏原启动项与原驱动）

- **设备树**：基于当前默认 U-Boot 启动项的 `.dtb` 自动读取 `q6apmbedai` / `q6apm` phandle 并生成独立文件 `/boot/tb710fu-dp-audio.dtb`（不修改原版 `.dtb`）。
- **U-Boot 启动项**：派生独立启动项 `/loader/entries/tb710fu-dp-audio.conf`（附带 `firmware_class.path=/lib/firmware/tb710fu-monitor`），保留原 `ubuntu.conf` 等启动项不变，并确保 `/loader/loader.conf` 的 `timeout >= 3` 以便随时在开机菜单选回原项。
- **AudioReach 拓扑固件**：安装至 `/lib/firmware/tb710fu-monitor/qcom/sm8650/Lenovo-TB710FU-tplg.bin`（仅在使用上述启动参数时优先生效，不影响原启动项）。
- **内核模块覆盖**：将补丁版 `snd-q6apm.ko` 安装至 `/lib/modules/7.2.6-tb710fu-20261124/updates/tb710fu-dp-audio/` 并写入 `/etc/depmod.d/95-tb710fu-dp-audio.conf` 后运行 `depmod -a`（原版 `kernel/sound/soc/qcom/qdsp6/snd-q6apm.ko` 保持原样）。
- **用户态守护与 WirePlumber 规则**：安装 `/etc/wireplumber/wireplumber.conf.d/99-tb710fu-disable-unused-pcm.conf`、`/usr/local/libexec/tb710fu-dp-audio.py` 与 `/etc/systemd/user/tb710fu-dp-audio.service`（含 `ConditionPathExists=/sys/firmware/devicetree/base/sound/dp0-dai-link` 与模块 Build-ID 校验，未进入 DP 音频启动项时自动静默退出）。

## 随附可审阅源码与校验值

| 文件 | 用途 | SHA-256 |
| --- | --- | --- |
| `snd-q6apm.ko` | 针对 `7.2.6-tb710fu-20261124` 构建的 v4 音频模块（Build-ID `c270156e5c876af53431c58e5540ea41aac956b4`） | `1a9f3376fe5456e8c85d0ea1e1d3c079f15e1c61491e727ec0980794c2eecb85` |
| `Lenovo-TB710FU-tplg.bin` | 合并 DP 路由的 AudioReach 拓扑固件（19,112 字节） | `89b06aa63255be86133d5b1ba524d6bb7255d84d38d1a3f4ca975745fced034a` |
| `linux-7.2.6-audioreach-backport.patch` | 上游 AudioReach 3 笔回移补丁 | 见 `catalog.json` |
| `native-stereo.patch` | TB710FU `q6apm.c` MultiMedia2/DP 原生立体声补丁 | 见 `catalog.json` |
| `dp-audio.dtso` / `hbr3.dtso` | 参考设备树叠加定义 | 见 `catalog.json` |
| `topology.py` | 参考拓扑合并脚本 | 见 `catalog.json` |

## 可选环境变量

- `TB710FU_FIX_ACTION=check`：只读预检（检查内核、U-Boot 启动项、设备树结构与附件校验，不写入任何文件）。
- `TB710FU_FIX_ACTION=rollback`：完整回退并恢复 `/loader/loader.conf` 与 `depmod`。
- `TB710FU_DP_AUDIO_KEEP_DEFAULT=1`：安装新启动项但不更改 `/loader/loader.conf` 的默认项，供保守测试时在 U-Boot 菜单手动选择。
- `TB710FU_DP_MAX_LINK_RATE=hbr2`：若直连某款 4-lane USB-C DP 显示器在 HBR3 下黑屏，可将 DP endpoint 链路频率上限降为 HBR2（5.4 Gbps）。

## 验证步骤

1. 重启后确认进入 `Ubuntu (TB710FU HDMI/DP Audio)`，运行：
   - `ls /sys/firmware/devicetree/base/sound/dp0-dai-link`
   - `grep -o 'firmware_class.path=[^ ]*' /proc/cmdline`
   - `amixer -c LenovoTB710FU cget 'name=DISPLAY_PORT_RX_0 Audio Mixer MultiMedia2'`
   - `systemctl --user status tb710fu-dp-audio.service`
2. 接入带音频输出的 HDMI 扩展坞或 DP 显示器，确认 GNOME 声音设置出现 `HDMI-DP-Monitor` 并自动切换默认输出；拔线后自动恢复内置扬声器且不出现音频卡死。
