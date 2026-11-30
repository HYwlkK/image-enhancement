#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
  python3 -m venv .venv
fi
dependency_hash=$(.venv/bin/python -c "import hashlib; print(hashlib.sha256(open('backend/requirements.txt','rb').read()).hexdigest())")
installed_hash=$(cat .venv/manxiang-requirements.sha256 2>/dev/null || true)
if [ "$dependency_hash" != "$installed_hash" ]; then
  .venv/bin/python -m pip install --no-cache-dir -r backend/requirements.txt
  printf '%s\n' "$dependency_hash" > .venv/manxiang-requirements.sha256
fi
if [ ! -f frontend/dist/index.html ]; then
  (cd frontend && npm ci --no-audit --no-fund && npm run build)
fi
echo '漫像交融工作台：http://127.0.0.1:8000（Ctrl+C 停止）'
cd backend
PYTHONDONTWRITEBYTECODE=1 ../.venv/bin/python -m app.models
PYTHONDONTWRITEBYTECODE=1 ../.venv/bin/python -m app.cli "$@"
