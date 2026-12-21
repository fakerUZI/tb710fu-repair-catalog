#!/usr/bin/env bash
# TB710FU Adreno 750 GPU & Iris VA-API video decode optimization.
set -euo pipefail

attachments=${TB710FU_ATTACHMENTS_DIR:-"$(dirname -- "$(realpath -- "${BASH_SOURCE[0]}")")/attachments"}
action=${1:-${TB710FU_FIX_ACTION:-apply}}

case "$action" in
    check|apply|rollback) ;;
    *)
        printf '错误：TB710FU_FIX_ACTION 只接受 check、apply 或 rollback（收到：%s）。\n' "$action" >&2
        exit 2
        ;;
esac

if [[ ! -r "$attachments/install.py" ]]; then
    printf '错误：缺少安装脚本附件：%s/install.py\n' "$attachments" >&2
    exit 1
fi

exec /usr/bin/python3 -I "$attachments/install.py" "$action"
