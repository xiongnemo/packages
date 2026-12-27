"""Decide how much of the site this run has to build, test and publish.

Usage: scope.py SITE

Prints `full` or `page`. SITE holds the manifest.json that collect.py and
macports.py just wrote: every package the indices would offer, with its hash.
When the published site offers exactly the same packages, new indices would say
nothing new, so SITE is replaced by the published site, whose indices have been
through the install tests, and only the landing page needs writing again. That
is every nemosh and nemoterm release: they are Windows only, and Scoop's.

The packages are compared, rather than the dispatching project looked up,
because GitHub drops a pending run when another queues: a nemosh run may be the
one that has to publish the conch release whose own run was dropped.

`page` is only for a dispatch. A push may have changed how the site is built,
and the schedule keeps testing the whole of it. It also needs the published site
to come from this same commit ($GITHUB_SHA, recorded in the site's commit
message), so a landing page never describes indices built by other code.
"""

import io
import os
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path


def git(*args):
    return subprocess.run(["git", *args], check=True, stdout=subprocess.PIPE).stdout


def scope(site):
    if os.environ.get("GITHUB_EVENT_NAME") != "repository_dispatch":
        return "full", "not a dispatch"
    try:
        git("fetch", "-q", "--depth", "1", "origin", "site")
    except subprocess.CalledProcessError:
        return "full", "no published site to compare with"
    if f"From {os.environ['GITHUB_SHA']}" not in git("log", "-1", "--format=%B", "FETCH_HEAD").decode().splitlines():
        return "full", "the published site was built by another commit"
    if git("show", "FETCH_HEAD:manifest.json") != (site / "manifest.json").read_bytes():
        return "full", "the packages changed"
    published = git("archive", "FETCH_HEAD")
    shutil.rmtree(site)
    with tarfile.open(fileobj=io.BytesIO(published)) as archive:
        archive.extractall(site, filter="data")
    return "page", "the published indices already offer these packages"


answer, why = scope(Path(sys.argv[1]))
print(f"{answer}: {why}", file=sys.stderr)
print(answer)
