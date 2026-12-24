#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
export PYTHONDONTWRITEBYTECODE=1
mkdir -p dist
python3 integrations/xianniu-router/build_ipk.py
cp integrations/xianniu-router/xianniu-router_0.5.3_all.ipk dist/
python3 scripts/build-router-ipk.py dist/luci-app-starpass_0.5.1_all.ipk --version 0.5.1
python3 - <<'PY'
from pathlib import Path
import hashlib
out = Path('dist')
files = [out/'xianniu-router_0.5.3_all.ipk', out/'luci-app-starpass_0.5.1_all.ipk']
(out/'SHA256SUMS').write_text(''.join(f'{hashlib.sha256(f.read_bytes()).hexdigest()}  {f.name}\n' for f in files))
PY
