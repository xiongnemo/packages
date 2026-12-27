#!/usr/bin/env bash
# Install the newest MacPorts release built for this runner's macOS.
# Needs GH_TOKEN for the GitHub API (unauthenticated calls share a small limit).
set -euo pipefail

major=$(sw_vers -productVersion | cut -d. -f1)
url=$(gh api repos/macports/macports-base/releases/latest \
  --jq ".assets[] | select(.name | test(\"^MacPorts-[0-9.]+-${major}-[A-Za-z]+\\\\.pkg\$\")) | .browser_download_url" | head -1)
if [ -z "$url" ]; then
  echo "no MacPorts installer for macOS ${major} in the latest release" >&2
  exit 1
fi
echo "macOS $(sw_vers -productVersion) $(uname -m): ${url##*/}"
curl -fsSL --retry 5 --retry-all-errors -o MacPorts.pkg "$url"

# The installer fails now and then on the hosted runners. It reports why on
# stdout, so that is kept and shown when it does.
for attempt in 1 2 3; do
  sudo installer -verbose -pkg MacPorts.pkg -target / > installer.log 2>&1 && break
  echo "::warning title=MacPorts installer failed::attempt ${attempt} of 3"
  cat installer.log
  tail -n 40 /var/log/install.log || true
  [ "$attempt" -lt 3 ] || exit 1
  sleep $((attempt * 10))
done
echo /opt/local/bin >> "$GITHUB_PATH"
echo /opt/local/sbin >> "$GITHUB_PATH"
/opt/local/bin/port version
