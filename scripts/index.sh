#!/usr/bin/env bash
# Build and sign the apt, rpm and apk indices for what collect.py laid out.
#
# Usage: index.sh WORK SITE
#
# Signing keys come from the environment:
#   GPG_SIGNING_KEY       armored private key; signs apt InRelease/Release.gpg and rpm repomd.xml
#   APK_SIGNING_KEY       PEM RSA private key; signs every APKINDEX
#   APK_SIGNING_KEY_NAME  its file name as users install it, e.g. nemo-packages.rsa
#   MACPORTS_SIGNING_KEY  signify secret key; signs every MacPorts ports.tar. Its
#                         public half is keys/nemo-macports.pub in this repository.
# Without them the indices are signed with throwaway keys and SITE/TEST-ONLY is
# written, which the deploy job refuses: the signing path is exercised on every
# run, and a site nobody can verify is never published.
set -euo pipefail

work=$(realpath "$1")
site=$(realpath "$2")
site_url=${SITE_URL:-https://packages.example.invalid}
keys=$(mktemp -d)
mkdir -p "$site/keys"

# -- keys ---------------------------------------------------------------------
echo "== keys"

export GNUPGHOME="$keys/gnupg"
mkdir -m 700 "$GNUPGHOME"
if [ -n "${GPG_SIGNING_KEY:-}" ]; then
  printf '%s\n' "$GPG_SIGNING_KEY" | gpg --batch --quiet --import
else
  echo "::warning title=Test-only signing::GPG_SIGNING_KEY is not set; signing with a throwaway key. This site will not be deployed."
  gpg --batch --quiet --passphrase '' --quick-gen-key "Nemo's Packages (TEST ONLY) <packages@example.invalid>" rsa4096 sign 2d
  echo "Signed with throwaway keys; not for deployment." > "$site/TEST-ONLY"
fi
fpr=$(gpg --batch --list-secret-keys --with-colons | awk -F: '/^fpr/ { print $10; exit }')
gpg --batch --export "$fpr" > "$site/keys/nemo-packages.gpg"
gpg --batch --armor --export "$fpr" > "$site/keys/nemo-packages.asc"

mkdir -p "$keys/apk"
if [ -n "${APK_SIGNING_KEY:-}" ]; then
  apk_key=${APK_SIGNING_KEY_NAME:?APK_SIGNING_KEY_NAME must name the key}
  printf '%s\n' "$APK_SIGNING_KEY" > "$keys/apk/$apk_key"
else
  apk_key=nemo-packages-test.rsa
  openssl genrsa -out "$keys/apk/$apk_key" 4096 2>/dev/null
fi
openssl rsa -in "$keys/apk/$apk_key" -pubout -out "$keys/apk/$apk_key.pub" 2>/dev/null
cp "$keys/apk/$apk_key.pub" "$site/keys/"

# MacPorts verifies an http(s) tarball source with signify only: it fetches
# <url>.sig and checks it against the .pub keys in pubkeys.conf. signify cannot
# derive a public key from a secret one, so the public half lives in this
# repository, and every signature is verified against it before publishing.
if [ -n "${MACPORTS_SIGNING_KEY:-}" ]; then
  printf '%s\n' "$MACPORTS_SIGNING_KEY" > "$keys/macports.sec"
  cp "$(dirname "$0")/../keys/nemo-macports.pub" "$site/keys/nemo-macports.pub"
else
  signify-openbsd -G -n -c "TEST ONLY" -p "$site/keys/nemo-macports.pub" -s "$keys/macports.sec"
fi

sign_detached() { gpg --batch --yes --local-user "$fpr" --armor --detach-sign --output "$1.asc" "$1"; }

# -- apt ----------------------------------------------------------------------
echo "== apt"

for channel in nightly stable; do
  root="$work/apt-$channel"
  [ -d "$root/pool" ] || continue
  dist="$site/apt/dists/$channel"
  # apt-ftparchive --arch filters by a *_<arch>.deb file name, which Release
  # asset names do not follow, so the stanzas are split by their Architecture
  # field instead; `all` belongs in every architecture's list.
  (cd "$root" && apt-ftparchive packages pool) > "$keys/Packages"
  mapfile -t archs < <(python3 - "$keys/Packages" "$dist/main" <<'PY'
import sys
from pathlib import Path

stanzas = [s for s in Path(sys.argv[1]).read_text().split("\n\n") if s.strip()]
def arch(stanza):
    return next(l.split(":", 1)[1].strip() for l in stanza.splitlines() if l.startswith("Architecture:"))
archs = sorted({arch(s) for s in stanzas} - {"all"})
for name in archs:
    out = Path(sys.argv[2]) / f"binary-{name}"
    out.mkdir(parents=True, exist_ok=True)
    (out / "Packages").write_text("\n\n".join(s.strip() for s in stanzas if arch(s) in (name, "all")) + "\n")
    print(name)
PY
  )
  for arch in "${archs[@]}"; do
    gzip -9kn "$dist/main/binary-$arch/Packages"
  done
  (cd "$dist" && apt-ftparchive \
    -o APT::FTPArchive::Release::Origin=nemo \
    -o APT::FTPArchive::Release::Label=nemo \
    -o APT::FTPArchive::Release::Suite="$channel" \
    -o APT::FTPArchive::Release::Codename="$channel" \
    -o APT::FTPArchive::Release::Architectures="${archs[*]}" \
    -o APT::FTPArchive::Release::Components=main \
    -o APT::FTPArchive::Release::Description="Nemo's Packages ($channel)" \
    release .) > "$keys/Release"
  mv "$keys/Release" "$dist/Release"
  gpg --batch --yes --local-user "$fpr" --clearsign --output "$dist/InRelease" "$dist/Release"
  gpg --batch --yes --local-user "$fpr" --armor --detach-sign --output "$dist/Release.gpg" "$dist/Release"
  echo "apt $channel: ${archs[*]}"
done

# -- rpm ----------------------------------------------------------------------
echo "== rpm"

for channel in nightly stable; do
  root="$work/rpm-$channel"
  [ -d "$root" ] || continue
  out="$site/rpm/$channel"
  mkdir -p "$out"
  createrepo_c --quiet --no-database --general-compress-type=gz --baseurl https://github.com/ --outputdir "$out" "$root"
  sign_detached "$out/repodata/repomd.xml"
  cat > "$site/rpm/nemo-$channel.repo" <<EOF
[nemo-$channel]
name=Nemo's Packages ($channel)
baseurl=$site_url/rpm/$channel
enabled=1
gpgcheck=0
repo_gpgcheck=1
gpgkey=$site_url/keys/nemo-packages.asc
EOF
  echo "rpm $channel: $(find "$root" -name '*.rpm' | wc -l) packages"
done

# -- apk ----------------------------------------------------------------------
echo "== apk"

for channel in nightly stable; do
  root="$work/apk-$channel"
  [ -d "$root" ] || continue
  out="$site/apk/$channel"
  mkdir -p "$out"
  docker run --rm -e DESCRIPTION="Nemo's Packages ($channel)" -e KEY="$apk_key" -e IDS="$(id -u):$(id -g)" \
    -v "$root:/repo:ro" -v "$keys/apk:/keys:ro" -v "$out:/out" alpine:3.21 sh -euc '
      apk add -q abuild
      for dir in /repo/*/; do
        arch=$(basename "$dir")
        mkdir -p "/out/$arch"
        apk index -q --allow-untrusted -d "$DESCRIPTION" -o "/out/$arch/APKINDEX.tar.gz" "$dir"*.apk
        abuild-sign -q -k "/keys/$KEY" -p "$KEY.pub" "/out/$arch/APKINDEX.tar.gz"
      done
      chown -R "$IDS" /out
    '
  echo "apk $channel: $(ls "$out" | tr '\n' ' ')"
done

# -- macports -------------------------------------------------------------------
echo "== macports"

# The tree is an uncompressed tar with `ports/` at the top, as MacPorts' own
# tarball has, built reproducibly: same tree, same bytes.
for channel in nightly stable; do
  root="$work/macports-$channel"
  [ -d "$root/ports" ] || continue
  out="$site/macports/$channel"
  mkdir -p "$out"
  tar --sort=name --owner=0 --group=0 --numeric-owner --mtime='@0' --format=ustar -C "$root" -cf "$out/ports.tar" ports
  signify-openbsd -S -s "$keys/macports.sec" -m "$out/ports.tar" -x "$out/ports.tar.sig"
  signify-openbsd -V -p "$site/keys/nemo-macports.pub" -x "$out/ports.tar.sig" -m "$out/ports.tar"
  echo "macports $channel: $(find "$root/ports" -name Portfile | wc -l) ports"
done

# -- landing page -------------------------------------------------------------
echo "== landing page"

echo "$apk_key.pub" > "$site/keys/apk-key-name"
python3 "$(dirname "$0")/landing.py" "$site" "$site_url" "$(dirname "$0")/../projects.json" "$work/scoop.json"

# -- directory listings ---------------------------------------------------------
echo "== directory listings"

python3 "$(dirname "$0")/listing.py" "$site"
