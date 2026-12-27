"""Read what the Scoop bucket installs for the projects marked "scoop": true.

Usage: scoop.py PROJECTS_JSON OUT_JSON [--include OWNER/REPO@TAG ...]

The landing page's project list and support matrix show Scoop beside apt, dnf,
apk and MacPorts, and only the bucket knows what Scoop installs: each manifest
names an app, the release it installs and the architectures it has. A manifest
belongs to the project its `homepage` names. Apps ending in -nightly track
prereleases and the others releases, as the bucket names them.

The bucket is $BUCKET (xiongnemo/windows-binaries-scoop-bucket by default), read
through the API, with $GH_TOKEN when it is set. OUT_JSON gets one entry per app:
repo, app, channel, version, tag (from the download URL) and arches, spelled
x64, arm64 and x86 for Scoop's 64bit, arm64 and 32bit.

`--include` names a release a dispatch announced. The bucket hears of it at the
same moment and takes about a minute to package it, and the version the landing
page shows for a `"windows_only": true` project is the bucket's, so for those
this waits until the bucket installs that release or a later one. Otherwise the
page would show the version before it.
"""

import json
import os
import re
import sys
import time
from pathlib import Path

from collect import API, get

ARCHES = {"64bit": "x64", "arm64": "arm64", "32bit": "x86"}
WAIT, PAUSE = 240, 15  # seconds to wait for the bucket, and between looks


def urls(manifest):
    """Every download URL in a manifest, whether one string or a list, top level or per architecture."""
    found = []
    for value in [manifest.get("url")] + [a.get("url") for a in manifest.get("architecture", {}).values()]:
        found += value if isinstance(value, list) else [value] if value else []
    return found


def read(item, repos):
    """The entry for one manifest of the bucket, or None when it is no project of ours."""
    # Through the API, not download_url: that is raw.githubusercontent.com,
    # which answers 503 under load where the API does not.
    manifest = json.loads(get(item["url"], "application/vnd.github.raw+json"))
    repo = repos.get(manifest.get("homepage", "").rstrip("/").lower())
    if not repo:
        return None
    app = item["name"].removesuffix(".json")
    tag = next((m.group(1) for u in urls(manifest) if (m := re.search(r"/releases/download/([^/]+)/", u))), None)
    arches = [ARCHES.get(a, a) for a in manifest.get("architecture", {})] or ["any"]
    return {"repo": repo, "app": app, "channel": "nightly" if app.endswith("-nightly") else "stable",
            "version": manifest.get("version"), "tag": tag, "arches": arches}


def number(tag):
    """The X.Y.Z of a tag, for telling which of two releases is the later one."""
    match = re.match(r"v?(\d+)\.(\d+)\.(\d+)", tag or "")
    return tuple(map(int, match.groups())) if match else (0, 0, 0)


def main():
    projects = json.loads(Path(sys.argv[1]).read_text())["projects"]
    includes = [value.partition("@") for flag, value in zip(sys.argv[3::2], sys.argv[4::2]) if flag == "--include"]
    bucket = os.environ.get("BUCKET") or "xiongnemo/windows-binaries-scoop-bucket"
    repos = {f"https://github.com/{p['repo']}".lower(): p["repo"] for p in projects if p.get("scoop")}
    windows_only = {p["repo"] for p in projects if p.get("windows_only")}

    items = {i["name"]: i for i in json.loads(get(f"{API}/repos/{bucket}/contents/bucket")) if i["name"].endswith(".json")}
    apps = {name: app for name, item in items.items() if (app := read(item, repos))}
    for repo, _, tag in includes:
        mine = [name for name, app in apps.items() if app["repo"] == repo and repo in windows_only]
        deadline = time.monotonic() + WAIT
        # A later one counts: the bucket may have skipped this release while its run was queued.
        while mine and not any(t == tag or number(t) > number(tag) for t in (apps[name]["tag"] for name in mine)):
            if time.monotonic() > deadline:
                print(f"::warning title=The landing page may lag::{bucket} does not install {repo} {tag} after {WAIT}s")
                break
            print(f"waiting for {bucket} to install {repo} {tag}", flush=True)
            time.sleep(PAUSE)
            apps.update({name: read(items[name], repos) for name in mine})

    for app in apps.values():
        print(f"scoop {app['app']:20} {app['repo']} {app['version']} ({', '.join(app['arches'])})", flush=True)
    Path(sys.argv[2]).write_text(json.dumps(list(apps.values()), indent=2) + "\n")
    print(f"{len(apps)} Scoop apps in {bucket}")


if __name__ == "__main__":
    main()
