#!/usr/bin/env bash
# Use a fresh output directory. Test the archived commit, with no imports from the checkout.
set -euo pipefail
tag=${1:?expected release tag}
python_bin=${2:?absolute path of the headless Python interpreter}
out=${3:?new output directory}
mkdir "$out"
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
git archive HEAD majestic deploy/ubuntu scripts/server_backup.py scripts/manager_helper.py \
  scripts/check_staging_rc13.py scripts/staging_rc12_fixture.sql | gzip -n > "$work/CramerHelper-Ubuntu.tar.gz"
(
  cd "$work"
  tar -xzf CramerHelper-Ubuntu.tar.gz
  "$python_bin" -I scripts/check_staging_rc13.py > stage.json
  "$python_bin" -I - "$tag" <<'PY'
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
from scripts.manager_helper import RC13_STAGING_CHECKS, version_key
tag = sys.argv[1]
version_key(tag)
report = json.loads(Path("stage.json").read_bytes())
if report["version"] != tag[1:]:
    raise SystemExit(f"PACKAGE_VERSION: requested {tag}, server v{report['version']}")
if (report.get("schema") != 19 or report.get("contract") != "rc13-staging-v1"
        or report.get("checks") != sorted(RC13_STAGING_CHECKS)
        or report.get("discord_gateway_connected") is not False):
    raise SystemExit("STAGING_CONTRACT: candidate failed the offline checks")
PY
  sha256sum CramerHelper-Ubuntu.tar.gz > SHA256SUMS-Ubuntu.txt
  sha256sum -c SHA256SUMS-Ubuntu.txt
  # Use fixed ZIP metadata so the local archive and Actions produce the same digest.
  "$python_bin" -I - <<'PY'
from pathlib import Path
from zipfile import ZipFile, ZipInfo
with ZipFile("CramerHelper-Ubuntu.zip", "x") as archive:
    for name in ("CramerHelper-Ubuntu.tar.gz", "SHA256SUMS-Ubuntu.txt"):
        archive.writestr(ZipInfo(name), Path(name).read_bytes())
PY
  unzip -tq CramerHelper-Ubuntu.zip
)
cp "$work/CramerHelper-Ubuntu.zip" "$work/stage.json" "$out/"
