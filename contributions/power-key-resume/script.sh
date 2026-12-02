#!/bin/sh
set -eu
assets=${TB710FU_ATTACHMENTS_DIR:-"$(dirname "$(realpath "$0")")/attachments"}
exec /usr/bin/python3 -IB "$assets/install.py" "${TB710FU_FIX_ACTION:-apply}"
