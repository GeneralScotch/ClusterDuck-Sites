"""Add an approved submission to the list. Runs from .github/workflows/publish.yml, when the
maintainer puts the "approved" label on a submission.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys

import build_index
from check_site import (APPROVED, NEEDS_FIX, PUBLISHED, READY, ROOT, GitHub, comment, examine,
                        kind_of, load_sites, set_labels, site_path, upsert_comment)

BOT = ("github-actions[bot]", "41898282+github-actions[bot]@users.noreply.github.com")
TRIES = 5


def git(root, *args):
    subprocess.run(["git", "-C", root, *args], check=True)


def may_approve(event, api):
    """GitHub only lets people with access label an issue; this checks it again."""
    sender = event["sender"]["login"]
    if sender == event["repository"]["owner"]["login"]:
        return True
    answer = api.call("GET", f"/collaborators/{sender}/permission") or {}
    return answer.get("permission") in ("admin", "write")


def write_site(root, report):
    """Write the site's file, moving it if its country changed."""
    if report.old and site_path(report.old) != site_path(report.site):
        os.remove(os.path.join(root, site_path(report.old)))
    path = os.path.join(root, site_path(report.site))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(report.site, handle, indent=1, ensure_ascii=False)
        handle.write("\n")


def publish_event(event, api, root=ROOT, branch="main"):
    """Returns the published Report, or None if nothing was published."""
    issue = event.get("issue") or {}
    kind = kind_of(issue)
    if (event.get("action") != "labeled" or (event.get("label") or {}).get("name") != APPROVED
            or issue.get("state") != "open" or kind is None):
        return None
    if not may_approve(event, api):
        set_labels(api, issue, remove=[APPROVED])
        return None
    git(root, "config", "user.name", BOT[0])
    git(root, "config", "user.email", BOT[1])
    for attempt in range(TRIES):
        git(root, "fetch", "origin", branch)
        git(root, "reset", "--hard", f"origin/{branch}")
        report = examine(kind, issue.get("body"), issue["user"]["login"], load_sites(root))
        if report.errors:
            upsert_comment(api, issue["number"], comment(report))
            set_labels(api, issue, add=[NEEDS_FIX], remove=[APPROVED, READY])
            return None
        write_site(root, report)
        build_index.write(root)
        git(root, "add", "-A", "sites", "index.json")
        verb = "Add" if kind == "share" else "Change"
        git(root, "commit", "-m", f"{verb} {report.site['key']} (#{issue['number']})")
        try:
            git(root, "push", "origin", f"HEAD:{branch}")
            break
        except subprocess.CalledProcessError:   # another site got in first: start again
            if attempt == TRIES - 1:
                raise
    set_labels(api, issue, add=[PUBLISHED], remove=[APPROVED, READY, NEEDS_FIX])
    path = site_path(report.site).replace(os.sep, "/")
    api.call("POST", f"/issues/{issue['number']}/comments", {
        "body": f"Added to the list: [{path}](../blob/{branch}/{path}). ClusterDuck sees it the "
                "next time it fetches the list, within a day. Thank you."})
    api.call("PATCH", f"/issues/{issue['number']}",
             {"state": "closed", "state_reason": "completed"})
    return report


def main():
    with open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8") as handle:
        event = json.load(handle)
    api = GitHub(os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_TOKEN"])
    report = publish_event(event, api)
    print("Nothing published." if report is None else f"Published {report.site['key']}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
