#!/bin/sh
set -eu
exec /usr/bin/python3 -I "${TB710FU_ATTACHMENTS_DIR:?}/cover.py" "${TB710FU_FIX_ACTION:-check}"
