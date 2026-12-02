# 电源键唤醒后保持锁屏亮起

适用于 Lenovo TB710FU Ubuntu GNOME。症状是按电源键恢复后刚亮就黑，或必须再按一次才能看到锁屏。本项在电源键按下时点亮已经关闭的内屏，保留 GNOME 锁定。恢复时排队的按下、重复及松开事件只用于亮屏。正常亮屏时，短按仍由原程序先确认锁定再熄屏，长按仍打开原电源菜单。

在修复助手首页单独打开此项，点击「下载并运行」，以当前 GNOME 桌面账号执行。安装会重启本账号的电源键服务。检测到另一电源键服务、GNOME 已分配电源键动作或原程序版本不匹配时，会显示具体原因。保留其他作者对同名配置文件的修改。

## 适用基线与实现

Ubuntu 1118／1124 系列存在两种已核对的服务布局。安装时读取当前用户的 `tb-gnome-power-button.service` 主进程，确认它实际执行 `~/.local/bin/tb-power-key.py` 或 `/usr/local/libexec/tb710fu-power-key.py`。两者对应的锁屏 ver 3 脚本 SHA-256 都是 `d2dd8af2204fa89cd15d5cd95c3bfc05944c8c6b4451ab95de500b387e67f3ee`。用户覆盖只替换该单元的启动命令，并在每次启动时校验、复用 Ubuntu 原程序的锁屏确认、DSI/背光检测、长按菜单及合盖锁定动作。[Ubuntu 处理程序与验证记录](https://github.com/fakerUZI/tb710fu-ubuntu-adaptation/tree/main/ubuntu-tb710fu/offline-prep/overnight-repair-20261117) · [发行布局与哈希](../../kernel-offline-upgrade/attachments/release-profile.json)

电源键恢复保护参考 deinthoedoka 的 TB710FU Arch Linux 提交。Ubuntu 实现在系统总线上订阅 logind 的 `PrepareForSleep`，恢复后保护三秒。电源键事件和窗口使用包含睡眠时间的同一内核时钟，延迟送达的旧事件仍可识别。提前抵达的输入或长按定时器也会检查系统是否刚从睡眠返回。本项处理内核恢复后送给用户态的 PMIC 电源键事件，触屏和开盖唤醒可按需分别安装。[参考提交](https://github.com/Rayalexs/TB710FU-Archlinux/commit/110fbccb59ed3ea3bc323fc05601ad6fd442f02d)

## 检查、回退与验证

退出助手后，可在终端启动指定模式，再打开本项并运行。

```sh
TB710FU_FIX_ACTION=check tb710fu-repair-assistant
TB710FU_FIX_ACTION=rollback tb710fu-repair-assistant
```

覆盖位于用户 systemd 配置目录的 `tb-gnome-power-button.service.d/99-tb710fu-power-key-resume.conf`，程序位于 `~/.local/share/tb710fu-power-key-resume/`。回退时去掉本项覆盖、重新加载用户服务并恢复原处理程序。可用 `journalctl --user -u tb-gnome-power-button.service -b` 查看本次启动日志。

已在隔离 Linux 环境测试暗屏短按、正常长按、挂起期间按下与恢复后松开、延迟重放、纯 RTC 恢复、安装重试、冲突及回退。另用私有 D-Bus 总线发送真实 Gio 信号，并向管道注入 Linux 输入事件结构，确认恢复时只执行锁定和亮屏。此次验证使用模拟按键与背光，尚待平板实测三类场景：亮屏短按锁屏、暗屏长按打开菜单，以及挂起后短按一次点亮并停留在锁屏。未测量物理唤醒耗时。
