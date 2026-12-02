# 皮套开盖唤醒（s2idle）

适用于有霍尔磁铁皮套的 TB710FU Ubuntu。已有的 `tb-hall-cover.service` 会在桌面运行时读 GPIO66 并控制锁屏、背光。本项让开盖的同一条上升沿也能叫醒处于 s2idle 的系统。GPIO66 低电平对应合盖，高电平对应开盖。

11 月 29 日麦克风更新包携带的设备树比 11 月 24 日 Pogo 包多出 `gpio-keys-cover/lid-cover`。它把 TLMM GPIO66 声明为低电平有效的盖子开关，并指定 `wakeup-source` 与 `wakeup-event-action = <2>`，即开盖才唤醒。两个包的 SHA-256 分别为 `517451d35d99b0810c9ba54278dc706e0b846d733488f0c1186ff4497d93f661` 和 `923fc0fedfd3efec0b9cb33fd404a4d807a46fe43d966bae078344361aeb8665`。[上游滚动源](https://github.com/deinthoedoka/tb710fu-update/releases/tag/repo-aarch64)

Ubuntu 的霍尔服务独占 GPIO66。配套模块在挂起前检查该服务是否持有这条双边沿中断，符合时才临时将其设为上升沿唤醒。恢复后重新启用双边沿，开合事件继续由原服务处理。进入睡眠期间若检测到原先合上的盖子已打开，会中止这次挂起。设备充电时或定时唤醒后如需亮屏，原有桌面策略仍然适用。

## 单项使用

在助手首页选择本项并点击「下载并运行」。首次安装需要管理员权限，会核对内核构建 ID、设备树与 GPIO 中断，并由内核加载对应的小模块。它在内存中工作，下次重新开机后由 systemd 睡眠钩子按需加载。模块加载失败会撤销本次新建的文件。

先保存工作，确认开机状态下开合皮套能熄屏和恢复，然后合盖挂起并开盖。建议分别在接 USB 和电池供电时观察开盖到锁屏可操作的时间，并确认再次合盖仍能锁屏。内核日志可用 `journalctl -k -b --grep='tb-cover-wake|PM: suspend'` 查看。已验证两版模块构建及挂起、恢复和错误分支。真实开盖能否唤醒，以及亮屏耗时，仍待平板验证。

退出助手后在终端运行下列命令，再选中本项并运行，即可移除钩子、卸载模块并删除本项文件。只读检查可将 `rollback` 换成 `check`。

```sh
TB710FU_FIX_ACTION=rollback tb710fu-repair-assistant
```

## 对应构建

| Ubuntu 内核 | 配套内核 GNU build ID |
| --- | --- |
| 7.2.6-tb710fu-20261118 | `68a0c833e69b37fb2a03ad6bdf9eb45a9f6ac6e6` |
| 7.2.6-tb710fu-20261124 | `32ce81861c701721853e2cff7f4cd9694b87d747` |
| 7.2.6-tb710fu-20261124（11/27 userdata、12/01 通用包） | `92bf2fe7e92dded6afd3f8eab777e9538a0f1745` |

已从 11/27 和 12/01 发布归档的根分区核对实际引导的内核。使用 userdata 版的完整内核配置重新生成构建头文件后，编译得到的开盖模块与原 1124 配置生成的文件逐字节一致。

模块按 GPL-2.0-only 分发。在对应的已构建 ARM64 内核源码树上运行 `make -C "$KDIR" M="$PWD" LOCALVERSION= modules`，工作目录为本条目的 `source/`；再运行 `strip --strip-debug tb_cover_wake.ko`。此次使用 GCC 15 与 GNU binutils 2.46。[模块源码、Makefile 与许可证](../source/)
