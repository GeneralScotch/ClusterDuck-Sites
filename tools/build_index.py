"""Put every site in sites/ into index.json, the one file ClusterDuck downloads.

    python tools/build_index.py            write index.json
    python tools/build_index.py --check    fail if index.json does not match sites/
"""

from __future__ import annotations

import datetime
import json
import os
import sys

from check_site import ROOT, load_sites

FORMAT = 1


def build(root=ROOT, now=None):
    now = now or datetime.datetime.now(datetime.timezone.utc)
    return {"format": FORMAT, "built": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "sites": list(load_sites(root).values())}


def write(root=ROOT):
    with open(os.path.join(root, "index.json"), "w", encoding="utf-8", newline="\n") as handle:
        json.dump(build(root), handle, indent=1, ensure_ascii=False)
        handle.write("\n")


def current(root=ROOT):
    """Whether index.json holds what sites/ does."""
    try:
        with open(os.path.join(root, "index.json"), encoding="utf-8") as handle:
            index = json.load(handle)
        return index["format"] == FORMAT and index["sites"] == build(root)["sites"]
    except (OSError, ValueError, KeyError, TypeError):
        return False


def main(argv):
    if argv[1:] == ["--check"]:
        if current():
            print("index.json matches the site files.")
            return 0
        print("index.json does not match the site files: run python tools/build_index.py")
        return 1
    write()
    print("index.json written.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
