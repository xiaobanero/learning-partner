#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if [[ -x /opt/study-buddy/node-v20.20.2-linux-x64/bin/node ]]; then
    export PATH="/opt/study-buddy/node-v20.20.2-linux-x64/bin:$PATH"
fi
python3.12 --version
node -e "process.exit(process.versions.node.startsWith('20.') ? 0 : 1)" || { echo 'Node 20 required'; exit 1; }
venv="${STUDY_VENV:-.venv-linux}"
if [[ ! -x "$venv/bin/python" ]]; then python3.12 -m venv "$venv"; fi
export PIP_CONFIG_FILE="$PWD/docker/pip.conf"
export PYTHONPATH="$PWD/backend"
"$venv/bin/python" -m pip install -q -r backend/requirements.lock
if [[ ! -f backend/app/static/index.html ]]; then
    npm --prefix frontend ci
    npm --prefix frontend run build
fi
exec "$venv/bin/python" -m app
