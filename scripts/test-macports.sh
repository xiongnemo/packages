#!/usr/bin/env bash
# Install every port from a site the way a MacPorts user would, and run them.
#
# Usage: test-macports.sh BASE_URL [CHANNEL]
#
# Expects MacPorts installed under /opt/local. The site's public key goes into
# pubkeys.conf and its tree above the [default] line of sources.conf, exactly as
# the landing page says; `port sync` then verifies the tarball's signature
# before anything is installed.
set -euo pipefail

base=$1
channel=${2:-nightly}
prefix=/opt/local
conf=$prefix/etc/macports

# A mirror that drops the connection or a portindex that crashes is not a fault
# of the site, so the steps that depend on them get three tries; a site that is
# really broken fails all three.
retry() {
  local attempt
  for attempt in 1 2 3; do
    "$@" && return
    echo "::warning title=MacPorts test retried::attempt ${attempt} of 3 failed: $*"
    [ "$attempt" -lt 3 ] && sleep $((attempt * 15))
  done
  return 1
}

sudo curl -fsSL --retry 5 --retry-all-errors -o "$prefix/share/macports/nemo-macports.pub" "$base/keys/nemo-macports.pub"
echo "$prefix/share/macports/nemo-macports.pub" | sudo tee -a "$conf/pubkeys.conf" >/dev/null
{ echo "$base/macports/$channel/ports.tar"; cat "$conf/sources.conf"; } > sources.conf.new
sudo mv sources.conf.new "$conf/sources.conf"
grep -v '^#' "$conf/sources.conf" | grep .

# -v is a workaround, not a preference: MacPorts 2.12.7 sets the tar flag it
# extracts an http(s) tarball source with only when verbose or when progress
# output is on, which needs a terminal, so a sync without one fails with
# `can't read "verboseflag"` (fixed on macports-base master).
# A sync whose portindex crashed still exits 0, with no index of our tree, so it
# only counts once a port of ours is found.
sync_ports() { sudo port -N -v sync && port info --version saki; }
retry sync_ports
port info --version --platforms saki nermius gp-socks tsumugi rj-socks conch anima redis-cli-go
retry sudo port -N install saki nermius gp-socks tsumugi rj-socks conch anima redis-cli-go
port installed saki nermius gp-socks tsumugi rj-socks conch anima redis-cli-go

"$prefix/bin/saki" --version
"$prefix/bin/nermius" version
"$prefix/bin/tsumugi" --version
"$prefix/bin/rj-socks" -version
"$prefix/bin/conch" version
"$prefix/bin/anima" --version
"$prefix/bin/redis-cli-go" --version
# gp-socks has no --version; --help prints its usage and exits non-zero. Kept in
# a variable rather than piped to grep -q, which would SIGPIPE it under pipefail.
usage=$("$prefix/bin/gp-socks" --help 2>&1 || true)
grep -q "Usage of gp-socks" <<< "$usage"
file "$prefix/bin/saki" "$prefix/bin/nermius" "$prefix/bin/gp-socks" "$prefix/bin/tsumugi" "$prefix/bin/rj-socks" "$prefix/bin/conch" "$prefix/bin/anima" "$prefix/bin/redis-cli-go"
