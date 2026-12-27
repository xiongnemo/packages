"""Write the landing page, SITE/index.html, from a site whose indices are built.

Usage: landing.py SITE SITE_URL PROJECTS_JSON SCOOP_JSON

Everything on it is read back from the site (manifest.json, the apt and dnf
indices, keys/apk-key-name) and from what scripts/scoop.py read in the Scoop
bucket, so the page can also be written again for a site already published.
"""

import gzip
import html
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

site, url = Path(sys.argv[1]), sys.argv[2]
apk_key = (site / "keys" / "apk-key-name").read_text().strip()
projects = json.loads(Path(sys.argv[3]).read_text())["projects"]
manifest = json.loads((site / "manifest.json").read_text())
# What the Scoop bucket installs, read by scripts/scoop.py; absent in a local run.
scoop = json.loads(Path(sys.argv[4]).read_text()) if Path(sys.argv[4]).exists() else []
esc = html.escape
about = {
    "stable": "Releases: an exact version tag, published as a release.",
    "nightly": "Prereleases: every push to a project's main branch, versioned as a "
               "prerelease of the next release (1.4.3~pre-1, apk 1.4.3_pre-r1).",
}


def setup(channel):
    """The setup steps for each format that has something on this channel."""
    formats = {p["format"] for p in manifest if p["channel"] == channel}
    blocks = []
    if "deb" in formats:
        blocks.append(f"""<h3>apt</h3>
<pre>sudo curl -fsSLo /usr/share/keyrings/nemo.gpg {url}/keys/nemo-packages.gpg
echo "deb [signed-by=/usr/share/keyrings/nemo.gpg] {url}/apt {channel} main" | sudo tee /etc/apt/sources.list.d/nemo-{channel}.list
sudo apt update</pre>""")
    if "rpm" in formats:
        blocks.append(f"""<h3>dnf</h3>
<pre>sudo curl -fsSLo /etc/yum.repos.d/nemo-{channel}.repo {url}/rpm/nemo-{channel}.repo</pre>""")
    if "apk" in formats:
        blocks.append(f"""<h3>apk</h3>
<pre>wget -qO /etc/apk/keys/{apk_key} {url}/keys/{apk_key}
echo "{url}/apk/{channel}" >> /etc/apk/repositories
apk update</pre>""")
    return "\n".join(blocks) + macports(channel)


def macports(channel):
    if not (site / "macports" / channel / "ports.tar").exists():
        return ""
    return f"""
<h3>MacPorts</h3>
<pre>sudo curl -fsSLo /opt/local/share/macports/nemo-macports.pub {url}/keys/nemo-macports.pub
echo /opt/local/share/macports/nemo-macports.pub | sudo tee -a /opt/local/etc/macports/pubkeys.conf
# then add this line above the [default] line of /opt/local/etc/macports/sources.conf:
{url}/macports/{channel}/ports.tar
sudo port sync</pre>"""


def table(channel):
    rows = "\n".join(
        f"<tr><td>{esc(p['format'])}</td>"
        f"<td><a href=\"https://github.com/{esc(p['repo'])}\">{esc(p['repo'].split('/')[1])}</a></td>"
        f"<td>{esc(p['tag'])}</td><td><a href=\"{esc(p['url'])}\">{esc(p['asset'])}</a></td></tr>"
        for p in manifest if p["channel"] == channel
    )
    return f"<table>{rows}</table>"


def overview():
    """One row per project: its repository, what to install, the newest tag per channel."""
    def newest(repo, channel):
        # collect.py lists each project's releases newest first. A project with
        # nothing indexed here (Windows only) shows what its Scoop app installs.
        tag = next((p["tag"] for p in manifest if p["repo"] == repo and p["channel"] == channel), None)
        if tag is None:
            tag = next((a["tag"] for a in scoop if a["repo"] == repo and a["channel"] == channel and a["tag"]), None)
        if tag is None:
            return "&mdash;"
        return f"<a href=\"https://github.com/{esc(repo)}/releases/tag/{esc(tag)}\">{esc(tag)}</a>"

    rows = []
    for project in projects:
        repo = project["repo"]
        names = sorted({p["package"] for p in manifest if p["repo"] == repo and "package" in p})
        if not names and "macports" in project:
            names = [project["macports"]["port"]]
        if not names:
            names = sorted({a["app"].removesuffix("-nightly") for a in scoop if a["repo"] == repo})
        rows.append(
            f"<tr><td><a href=\"https://github.com/{esc(repo)}\">{esc(repo.split('/')[1])}</a></td>"
            f"<td>{', '.join(f'<code>{esc(n)}</code>' for n in names) or '&mdash;'}</td>"
            f"<td>{esc(project.get('description', ''))}</td>"
            f"<td>{newest(repo, 'stable')}</td><td>{newest(repo, 'nightly')}</td></tr>")
    head = "<tr><th>Project</th><th>Package</th><th>Description</th><th>stable</th><th>nightly</th></tr>"
    return f"<h2>Projects</h2>\n<table class=\"projects\">{head}\n" + "\n".join(rows) + "</table>"


def served():
    """{column: {repo: {arch}}}: the architectures each package manager is offered.

    apt and dnf are read back from the indices just built, because Release
    asset names do not reliably spell the package's architecture; apk and
    MacPorts from what collect.py and macports.py recorded; Scoop from the
    bucket's manifests.
    """
    found = {column: {} for column in ("apt", "dnf", "apk", "macports", "scoop")}

    def add(column, repo, arch):
        found[column].setdefault(repo, set()).add(arch)

    for packages in site.glob("apt/dists/*/main/binary-*/Packages"):
        for stanza in packages.read_text().split("\n\n"):
            fields = dict(l.split(": ", 1) for l in stanza.splitlines() if ": " in l and not l.startswith(" "))
            if "Filename" in fields:  # pool/<owner>/<repo>/<tag>/<asset>
                add("apt", "/".join(fields["Filename"].split("/")[1:3]), fields["Architecture"])
    common = {"c": "http://linux.duke.edu/metadata/common"}
    for primary in site.glob("rpm/*/repodata/*primary.xml.gz"):
        for package in ET.fromstring(gzip.decompress(primary.read_bytes())).findall("c:package", common):
            href = package.find("c:location", common).get("href")  # <owner>/<repo>/releases/download/...
            add("dnf", "/".join(href.split("/")[:2]), package.findtext("c:arch", namespaces=common))
    for p in manifest:
        if p["format"] in ("apk", "macports"):
            add(p["format"], p["repo"], p["arch"])
    for a in scoop:
        for arch in a["arches"]:
            add("scoop", a["repo"], arch)
    return found


def matrix():
    """One row per project, one column per package manager, each cell the architectures it gets."""
    found = served()
    first = ["amd64", "x86_64", "x64", "arm64", "aarch64"]

    def cell(column, repo):
        arches = sorted(found[column].get(repo, ()), key=lambda a: (first.index(a) if a in first else len(first), a))
        return " ".join(esc(a) for a in arches) or "&mdash;"

    columns = [("apt", "apt", "Debian, Ubuntu"), ("dnf", "dnf", "Fedora, RHEL"), ("apk", "apk", "Alpine"),
               ("macports", "MacPorts", "macOS"), ("scoop", "Scoop", "Windows")]
    head = "<tr><th>Project</th>" + "".join(f"<th>{label}<br><small>{system}</small></th>"
                                            for _, label, system in columns) + "</tr>"
    rows = "\n".join(
        f"<tr><td><a href=\"https://github.com/{esc(p['repo'])}\">{esc(p['repo'].split('/')[1])}</a></td>"
        + "".join(f"<td>{cell(column, p['repo'])}</td>" for column, _, _ in columns) + "</tr>"
        for p in projects)
    return f"""<h2>Support matrix</h2>
<p>The architectures each package manager is offered, as it names them, on either channel.</p>
<table class="projects">{head}
{rows}</table>
<p><small>The test jobs install the nightly packages on Debian and Fedora (amd64 and arm64), Ubuntu 22.04
and 24.04 and Rocky Linux 9 (amd64), and Alpine 3.21 (amd64) and 3.24 (amd64 and arm64), and the nightly
ports on arm64 and Intel Macs. The other architectures are built by each project and indexed here without
being installed, and the Scoop apps are not installed here.</small></p>"""


# The trees scripts/listing.py gives directory pages.
browse = " &middot; ".join(f"<a href=\"{d}/\">{d}/</a>" for d in ("apt", "rpm", "apk", "macports", "keys")
                           if (site / d).is_dir())

sections = [overview(), matrix()]
for channel in ("stable", "nightly"):
    body = f"<p>{esc(about[channel])}</p>"
    if any(p["channel"] == channel for p in manifest):
        body += setup(channel) + "<h3>Packages</h3>" + table(channel)
    else:
        body += "<p><em>Nothing published on this channel yet.</em></p>"
    sections.append(f"<h2>{channel}</h2>\n{body}")

page = f"""<!doctype html>
<meta charset="utf-8">
<title>Nemo's Packages</title>
<style>body{{font:15px/1.5 system-ui,sans-serif;max-width:60rem;margin:2rem auto;padding:0 1rem}}
pre{{background:#f4f4f4;padding:.75rem;overflow-x:auto}}td,th{{padding:.1rem .6rem;font-size:13px;text-align:left;vertical-align:top}}
.projects td,.projects th{{font-size:15px;padding:.25rem .6rem}}.projects tr+tr td{{border-top:1px solid #eee}}</style>
<h1>Nemo's Packages</h1>
<p>Indices only: every package is fetched from its GitHub Release. Two channels,
each on its own: subscribe to <code>stable</code>, <code>nightly</code> or both.
On Windows, use the <a href="https://github.com/xiongnemo/windows-binaries-scoop-bucket">Scoop bucket</a> instead:</p>
<pre>scoop bucket add nemo https://github.com/xiongnemo/windows-binaries-scoop-bucket</pre>
<p>Browse the files: {browse}</p>
{chr(10).join(sections)}
"""
(site / "index.html").write_text(page)
