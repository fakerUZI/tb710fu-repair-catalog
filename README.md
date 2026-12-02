# TB710FU 修复目录

此目录供修复助手读取。`catalog.json` 中每条问题包括标题、说明、设备、状态、脚本相对路径、SHA-256、是否需要管理员权限及风险。`contributions/` 中的社区修复须按各自适用范围、验证边界和风险单独审核。

在修复助手 0.10.21 中点击「更新仓库」，首页即会列出新收录的独立修复。选中标有「单独安装」的项目，再点「下载并运行」，即可查看说明并确认执行。

| 挂起后的表现 | 单独安装的条目 |
| --- | --- |
| 按电源键刚亮又黑，或需要再按一次 | [电源键唤醒后黑屏或需要再按一次](contributions/power-key-resume/attachments/README.md) |
| 掀开磁吸皮套后平板仍在 s2idle | [皮套开盖唤醒](contributions/cover-open-wake/attachments/README.md) |
| 开启双击亮屏，双击后锁屏仍暗 | [双击触屏唤醒后黑屏或亮屏慢](contributions/gesture-wake-retry/attachments/README.md) |

三项可按使用习惯分别安装、分别回退，均已在隔离环境验证。平板实际唤醒成功率和亮屏耗时仍待测量。

需要批量安装时，打开「Ubuntu 一次安装」并选择功能。首次安装会先按本机 GPT 和固件核对 A 槽，再升级 1118 内核至 1124。将本机原启动镜像另存到电脑并手动重启，登录同一桌面账号后自动继续。已经运行 1124 的平板直接安装所选修复。失败后可继续安装，已完成的子项沿用原安装记录。「单项维护」可用于逐项检查、回退，以及可选的 U-Boot 或 Droidloom 版本切换。

客户端接入前应固定可信仓库及修订版本，对清单进行格式校验，限制相对路径，验证脚本哈希，展示完整脚本及风险，并在用户确认后执行。哈希仅保证与所取清单一致，不能证明清单本身可信；远程内容不得自动执行。

提交真实修复应说明适用设备、系统版本、问题症状、依赖、风险、验证证据和回退方式，并经人工审核。不得提交设备备份、凭据、设备唯一标识、私人资料或已退役的前摄实验。涉及设备写入时必须先核实当前固件和 GPT；历史分区坐标不能直接使用。保留已工作的后摄适配。

## 2026-11-16 代码审核

[PR #8–#11 的修正、测试和回退边界](docs/REVIEW-20261116.md)。

## Wi-Fi 与麦克风补充审核

[PR #12、#14 的代码修正、测试及恢复边界](docs/REVIEW-20261116-network-microphone.md)。

## 当前内核覆盖范围与目录归并

已对照发布的七个分片重组包、启动镜像设备树、ath12k 模块、安装器文件清单及各独立脚本核对。以下旧入口已从当前修复目录移除。

| 已删除的旧入口 | 当前处理方式 |
| --- | --- |
| `microphone-snap1`（原第 7 项） | 当前日期版 boot 已含 WCD/SoundWire DAI 1 采集链路；不再提供旧 snap1 镜像刷写入口。 |
| `ath12k-stats-timeout-recovery`（原第 6 项） | 当前内核已含对应 vdev 计数补丁；移除旧版临时驱动重载入口，避免与正式内核修复重复。短期实测不等于全部 Wi-Fi 故障已解决。 |
| `power-key-single-press` | 20261118 已包含单次按键亮屏和短按锁屏，沿用 ROM 中启用的电源键用户服务。原独立入口已退役，已安装独立修复的用户仍可从本机用 `tb-power-key-off` 回退对应的用户级安装。 |
| `ime-preedit-backspace`（原第 02 项） | 当前 TB710FU 版本已集成中文拼音候选区与退格修复，独立条目和下载包已下架。 |

内核升级会保留现有麦克风 ALSA 初始化服务及 WirePlumber 路由，不新建这些用户态文件；不能把“镜像已含采集链路”理解为在任意原始系统上自动完成全部音频配置。

原 20261118 完整内核包已下架。Git 保留源码、验证记录及原分片的名称、大小和 SHA-256，镜像及其压缩分片由持有者在本机保存。已有匹配旧包的用户可离线校验。当前 1118 → 1124 的升级入口使用平板上已校验的 1118 boot、差分补丁和模块。U-Boot 切换另行校验所需上游包及本机 kShim。[当前清单](catalog.json) · [本地旧包核验](contributions/kernel-offline-upgrade/attachments/KERNEL-README.md)

相机和手电筒补充的安装与回退说明见 [相机与手电筒](contributions/kernel-offline-upgrade/attachments/flash-camera/README.md)。1124 升级已包含补光灯配套。

[内核日期及构建规则](contributions/kernel-offline-upgrade/attachments/KERNEL-VERSIONING.md)

## 2026-11-22 BOOTFIX 收录调整

以最新 BOOTFIX 的已校验 rootfs 为准，下架以下旧条目及独立导入包。对应功能见表中的现行条目。

| 已下架条目 | 原因 |
| --- | --- |
| `droidloom-speaker-audio` | 脚本只接受 Snap1 内核。BOOTFIX 使用 20261118，已内置 WirePlumber 播放时钟配置。 |
| `droidloom-r42-game-compat` | BOOTFIX 内置 Droidloom 49。旧脚本只识别 28、42 或全新安装，实机只读检查已确认拒绝 49。 |
| `droidloom-on-demand-launch` | 已内置按需启动器和已启用的启动器监听服务。 |
| `droidloom-window-navigation` | 包内的第 13 版扩展与该条目的四个运行文件哈希一致。 |
| `droidloom-window-memory` | 包内已安装 zram 生成器，3 GiB zram 和内存水位配置与条目逐字节一致。 |
| `full-virtual-keyboard` | 包内已内置七个扩展。旧条目会把当前账号的快捷键扩展从第 20 版换回第 18 版。 |

## USB-C 直连 SSD 测试候选（目标 SSD 尚未实测）

[Issue #19 的测试说明与恢复步骤](contributions/usb-c-ucsi-host-candidate/attachments/README.md)。提供保持 UCSI 绑定的单次 host 协商候选、只读采样和可并行的独立 UCSI tracing。已复核软件逻辑；macOS 与 Linux ARM64 隔离环境各 32 项测试、平板只读检查通过。**目标 SSD 尚未实测，真实 host/trace 管理员路径也未验证，不宣称故障已修复。**

[预发布测试包 v20261117.1](https://github.com/fakerUZI/tb710fu-repair-catalog/releases/tag/usb-c-ucsi-host-test-20261117.1)、[仓库内可导入包](packages/usb-c-ucsi-host-candidate-20261117.tbfix)及[SHA-256](packages/usb-c-ucsi-host-candidate-20261117.tbfix.sha256)。该候选通过预发布测试包提供，issue #19 保持开启，待目标硬件验收。

## TB710FU 修复助手

已安装 0.10.14 至 0.10.20 的用户可以点击「更新修复助手」，下载校验后通过系统授权安装。0.10.13 及更早的版本可下载安装包覆盖安装。[下载 0.10.21（.deb）](packages/repair-assistant/tb710fu-repair-assistant_0.10.21_all.deb) · [SHA-256 和文件大小](packages/repair-assistant/latest.json)

0.10.19 会在启动、更新仓库和运行期间每小时检查官方 Droidloom ARM64 仓库。有新版时，「Droidloom 升级到最新版（测试版）」会出现在「未安装／可更新」，显示当前与目标版本。升级后回到「已安装」。[升级与回退说明](contributions/droidloom-upgrade/attachments/README.md)


0.10.16 新增「GitHub 节点」。默认直连，可切换到本机 HTTP 代理或预设 HTTPS 下载镜像，也可添加自定义节点并测试连接。下载镜像用于脚本、附件及更新包，版本和校验清单仍通过 GitHub 官方获取。

0.10.17 改善人脸解锁等多附件修复的下载。HTTPS 镜像超时后，当前下载会自动切换到 GitHub 官方端点，并继续逐个校验文件。应用启动后会在后台检查可用更新。

刷入 BOOTFIX 后遇到 Snap 初始化冲突、anacron 缺少目录，或关机时微距服务报错，可更新仓库并运行「BOOTFIX 安装后服务修复」。

一次安装会先核对 1118 的 A 槽。需要单独维护时可运行[BOOTFIX A 槽启动确认](contributions/bootfix-slot-success/attachments/README.md)。

原版 BOOTFIX 时钟长期未同步或旧校时服务反复报错时，可单独运行[BOOTFIX 时钟同步修复](contributions/bootfix-clock-sync/attachments/README.md)。原包内置的修复助手 0.10.11 可通过「应用更新」下载安装包。

Ubuntu 电源菜单缺少「挂起」时，可更新仓库并运行[恢复系统挂起（s2idle）](contributions/suspend-restore/attachments/README.md)。

切换或连接新 Wi-Fi 时密码提示未打开，或右上角 Wi-Fi 密码框触屏键盘无法输入时，可更新仓库并运行[修复 Wi-Fi 密码提示和触屏输入](contributions/wifi-password-input/attachments/README.md)。


## 磁吸键盘背折与屏幕键盘

2026 年 11 月 25 日，背折修复已并入正式条目。旧正式版和背折测试版用户可直接从修复助手详情页更新或安装。[实测记录与目录归并](docs/REVIEW-20261125-pogo-osk.md)

## 安卓手写笔测试版归档

Droidloom 49 请在修复助手中单独安装「Droidloom 49 安卓原生手写笔与压感」。旧版将笔尖模拟为手指，已从当前清单下架。仍在使用 42–48 或需要撤销旧测试版的用户，可以从[固定版本的安装脚本与全部附件](https://github.com/fakerUZI/tb710fu-repair-catalog/tree/87b2b3fe949d6e3d4b679aa6b7111940027a52d3/contributions/droidloom-pen-compat)取回旧包。在该条目目录内，以原桌面账号运行 `TB710FU_ATTACHMENTS_DIR="$PWD/attachments" TB710FU_FIX_ACTION=rollback bash script.sh`，保存安卓工作后重启 Droidloom。清理下载缓存不会撤销已安装的修复。

Droidloom 的安卓应用无法取得摄像头或录音全为静音时，可在修复助手运行[安卓容器摄像头与麦克风修复](contributions/droidloom-camera-mic/attachments/README.md)。三路摄像头预览和内置麦克风已通过真机测试，原生 JPEG 拍照补丁随条目提供。

在平板屏幕键盘用中文听写，可单独安装[屏幕键盘右 Alt 语音输入（WowType）](contributions/osk-right-alt-voice/attachments/README.md)。重新登录后长按空格右侧的右 Alt 说话，松手上屏。

## 投稿与打包

请提交可审阅的脚本、依赖补丁、构建说明和 SHA-256。系统盘、分区和 boot 镜像，以及包含它们的压缩包、分片和 LFS 指针，保存在 Git 之外。需要本机基线的修复请注明支持的版本、大小和校验值，使用时校验输入并在写入前重新核对设备布局。独立软件包、内核模块和真实差分可按条目需要保留。投稿前检查暂存文件与归档内容，再核对 `catalog.json` 中的路径和摘要。
