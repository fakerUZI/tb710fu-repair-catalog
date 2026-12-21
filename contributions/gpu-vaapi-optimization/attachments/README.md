# TB710FU 显卡与 VA-API 视频硬解优化

适用于联想小新 Pad Pro GT（TB710FU，Snapdragon 8 Gen 3 / Adreno 750 / Qualcomm Iris）Ubuntu 26.04 ARM64。

## 包含的优化项

1. **Adreno 750 Mesa / GTK / Electron / GStreamer 环境变量**（`/etc/environment.d/80-tb710fu-gpu.conf`）
   - `FD_MESA_DEBUG=noubwc,nolrz,nolrzfc,notile,noblit,noscis`：规避 Freedreno OpenGL 在 Adreno 750 上的 UBWC/LRZ/macrotiling/2D blitter 渲染花屏与白块问题（不使用 `sysmem`，避免触发 GPU 复位）。
   - `GSK_RENDERER=vulkan`：GTK4 使用 Turnip Vulkan 1.4 后端（保持完整 UBWC/LRZ 以降低功耗与提升流畅度）。
   - `ELECTRON_OZONE_PLATFORM_HINT=auto`：Electron 应用在 Wayland 会话下自动使用原生 Wayland。
   - `GST_VA_ALL_DRIVERS=1`：允许 GStreamer 加载 VA-API 后端。
2. **Qualcomm Iris V4L2 VA-API 视频硬解驱动**（`/usr/lib/aarch64-linux-gnu/dri/qcom_drv_video.so` 及 `msm_drv_video.so`、`v4l2_drv_video.so` 符号链接）
   - 基于上游 [radxa-pkg/qcom-va-driver](https://github.com/radxa-pkg/qcom-va-driver) v1.2.0 在 Ubuntu 26.04 ARM64 上构建，适配 Qualcomm Iris V4L2 stateful 编解码器。
   - 校验值（SHA-256）：`f76412b60d76cb70610fe60de08a949d03b0ea5300f03df2aa81bf857387f9d2`（528,512 字节）。
   - 依赖系统库：`libdrm2`、`libegl1`、`libgles2`、`libgbm1`、`libva2`。
3. **mpv 硬件解码配置**（`/etc/mpv/mpv.conf`）
   - 启用 `vo=gpu-next`、`gpu-context=wayland`、`hwdec=vaapi`。
4. **Chrome Wayland 与 VA-API 标志**（当前桌面用户的 `~/.config/chrome-flags.conf`）
   - 启用 Wayland Ozone、Wayland 输入法（text-input v3）、GPU 加速与 VA-API 视频解码标志，**不禁用 Chromium 安全沙箱**。

## 用法

- 只读检查：`TB710FU_FIX_ACTION=check bash script.sh`
- 安装应用（修复助手默认）：`TB710FU_FIX_ACTION=apply sudo -E bash script.sh`
- 回退还原：`TB710FU_FIX_ACTION=rollback sudo -E bash script.sh`

安装或回退后，请保存工作并**注销重新登录**（或重启）使 `environment.d` 与浏览器配置生效。

## 验证方法

1. 运行 `vainfo`，确认输出 `Iris V4L2 stateful VA-API backend` 以及 H.264 / HEVC / HEVC Main10 / VP9 / AV1 解码支持。
2. 运行 `systemctl --user show-environment | grep -E 'FD_MESA_DEBUG|GSK_RENDERER|ELECTRON_OZONE|GST_VA'` 核对环境变量。
3. 使用 `mpv` 播放视频，确认 `hwdec=vaapi` 与 Wayland 正常渲染；在 Chrome 打开 `chrome://gpu` 核对硬件加速与视频解码状态。

## 备份与回退

首次安装时，脚本会将每个目标路径的原状态（不存在、原文件内容或原符号链接）备份到 `/var/backups/tb710fu-gpu-vaapi-optimization/`。执行 `rollback` 时仅还原未被用户后续改动的文件；若某文件在安装后又被人工编辑，会保留现状并提示备份位置供人工核对。
