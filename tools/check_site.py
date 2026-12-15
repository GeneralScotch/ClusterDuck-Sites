"""The rules a shared launch site must meet, and what GitHub runs on a submission.

    python tools/check_site.py event    check the submission in the event GitHub passes
    python tools/check_site.py files    check every site file in sites/

The first runs from .github/workflows/check.yml. Everything a submitter typed is read from the
event file as data: none of it goes near a shell. Standard library only.
"""

from __future__ import annotations

import datetime
import json
import math
import os
import re
import sys
import unicodedata
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

NAME_LIMIT, NOTE_LIMIT, CLUB_LIMIT, WEBSITE_LIMIT = 80, 300, 80, 200
CEILING_LIMIT = 200_000         # feet
PAD_LIMIT, PAD_KM = 5, 5.0      # launch pads: how many, and how far from the site
NEAR_M = 100.0                  # two sites closer than this are the same one
POLE = 84.0                     # the map services stop short of the poles
NO_SITE = ((28.61, -80.60), (0.0, 0.0))     # what a design holds when no site was ever set
RESERVED = ("The design's site", "Typed under Launch", "As in Set up")   # ClusterDuck's own
KEY = re.compile(r"[a-z0-9][a-z0-9-]{0,39}\Z")
LOGIN = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}(\[bot\])?\Z")
DATE = re.compile(r"\d{4}-\d{2}-\d{2}\Z")
WEBSITE = re.compile(r"https?://[^\s<>\"'`]+\Z")
STATUSES = ("active", "closed")

SHARE_LABEL, CHANGE_LABEL = "site-submission", "site-change"
READY, NEEDS_FIX, APPROVED, PUBLISHED = "ready", "needs-fix", "approved", "published"
LABELS = {SHARE_LABEL: ("1d76db", "A new launch site"),
          CHANGE_LABEL: ("5319e7", "A change to a site in the list"),
          READY: ("0e8a16", "Passed the checks: waiting for approval"),
          NEEDS_FIX: ("d93f0b", "Failed a check: the text needs fixing"),
          APPROVED: ("fbca04", "The maintainer's go-ahead: add it to the list"),
          PUBLISHED: ("006b75", "In the list")}

SHARE_MARKER, CHANGE_MARKER = "<!-- clusterduck-sites: share", "<!-- clusterduck-sites: change"
CHECK_MARKER = "<!-- clusterduck-sites-check -->"

# The form's headings. The issue forms in .github/ISSUE_TEMPLATE and ClusterDuck's uploads both
# write them, so a change here must be made there too.
FIELDS = {"site_name": "Site name", "latitude": "Latitude", "longitude": "Longitude",
          "country": "Country", "note": "Note", "club": "Club", "website": "Website",
          "ceiling_ft": "Permission height (feet)", "pads": "Launch pads"}
CHANGE_FIELDS = {"site_key": "Site key", "action": "What to do", **FIELDS, "reason": "Reason"}
AGREEMENT = "Agreement"
AGREEMENTS = ("This is a real launch site that I may share (not a private home or garden).",
              "I understand the position will be public on GitHub for good.",
              "I give this information to the public domain (CC0).")
CHANGE, CLOSE = "Change the details", "Close this site"
REMOVE = "-"                    # in a change: take this detail off the site
NO_RESPONSE = "_No response_"   # what GitHub writes for a box left empty
OPTIONAL = ("note", "club", "website", "ceiling_ft", "pads")   # what a site may be without

# the order of a site file's entries
ORDER = ("key", "name", "lat", "lon", "country", "note", "pads", "club", "website", "ceiling_ft",
         "added", "checked", "submitted_by", "version", "status")

COUNTRIES = set((
    "AD AE AF AG AI AL AM AO AQ AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI BJ BL BM BN BO BQ "
    "BR BS BT BV BW BY BZ CA CC CD CF CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ DE DJ DK DM "
    "DO DZ EC EE EG EH ER ES ET FI FJ FK FM FO FR GA GB GD GE GF GG GH GI GL GM GN GP GQ GR GS "
    "GT GU GW GY HK HM HN HR HT HU ID IE IL IM IN IO IQ IR IS IT JE JM JO JP KE KG KH KI KM KN "
    "KP KR KW KY KZ LA LB LC LI LK LR LS LT LU LV LY MA MC MD ME MF MG MH MK ML MM MN MO MP MQ "
    "MR MS MT MU MV MW MX MY MZ NA NC NE NF NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK PL PM "
    "PN PR PS PT PW PY QA RE RO RS RU RW SA SB SC SD SE SG SH SI SJ SK SL SM SN SO SR SS ST SV "
    "SX SY SZ TC TD TF TG TH TJ TK TL TM TN TO TR TT TV TW TZ UA UG UM US UY UZ VA VC VE VG VI "
    "VN VU WF WS YE YT ZA ZM ZW").split())

# (south, north, west, east), generous. A country not here is left to the maintainer's eye.
BOUNDS = {
    "AR": [(-55.2, -21.7, -73.6, -53.6)],
    "AT": [(46.3, 49.1, 9.5, 17.2)],
    "AU": [(-43.8, -10.0, 112.8, 153.8)],
    "BE": [(49.4, 51.6, 2.4, 6.5)],
    "BR": [(-34.0, 5.4, -74.0, -28.6)],
    "CA": [(41.6, 83.2, -141.1, -52.5)],
    "CH": [(45.8, 47.9, 5.9, 10.5)],
    "CL": [(-56.0, -17.4, -109.6, -66.4)],
    "CZ": [(48.5, 51.1, 12.0, 18.9)],
    "DE": [(47.2, 55.1, 5.8, 15.1)],
    "DK": [(54.4, 57.9, 7.9, 15.3)],
    "ES": [(27.5, 43.9, -18.3, 4.5)],
    "FI": [(59.7, 70.1, 19.0, 31.6)],
    "FR": [(41.2, 51.2, -5.3, 9.7)],
    "GB": [(49.8, 61.0, -8.7, 1.9)],
    "GR": [(34.7, 41.8, 19.3, 29.7)],
    "HU": [(45.7, 48.6, 16.0, 22.9)],
    "IE": [(51.3, 55.5, -10.7, -5.9)],
    "IM": [(54.0, 54.5, -4.9, -4.2)],
    "IN": [(6.5, 35.8, 68.0, 97.5)],
    "IS": [(63.2, 66.6, -24.6, -13.4)],
    "IT": [(35.4, 47.2, 6.5, 18.6)],
    "JP": [(24.0, 45.8, 122.8, 146.2)],
    "LU": [(49.4, 50.2, 5.7, 6.6)],
    "MX": [(14.4, 32.8, -118.6, -86.6)],
    "NL": [(50.7, 53.7, 3.2, 7.3)],
    "NO": [(57.8, 71.3, 4.4, 31.2)],
    "NZ": [(-47.4, -34.0, 166.2, 178.7), (-44.5, -43.5, -177.0, -176.0)],
    "PL": [(49.0, 54.9, 14.1, 24.2)],
    "PT": [(32.3, 42.2, -31.4, -6.1)],
    "RO": [(43.5, 48.3, 20.2, 29.8)],
    "SE": [(55.2, 69.1, 10.9, 24.2)],
    "TR": [(35.7, 42.2, 25.6, 44.9)],
    "US": [(24.4, 49.5, -125.0, -66.9), (18.8, 22.4, -160.6, -154.6),
           (51.0, 71.6, -180.0, -129.9), (51.0, 53.5, 172.0, 180.0)],
    "ZA": [(-35.0, -22.0, 16.3, 33.1)],
}


def clean(text):
    """One line of printable text: control characters out, runs of space made one."""
    text = "".join(c for c in text
                   if c in " \t\r\n" or not unicodedata.category(c).startswith("C"))
    return " ".join(text.split())


def number(text):
    """The number a plain decimal such as -4.5 writes, or None."""
    text = text.strip()
    if len(text) > 30 or not re.fullmatch(r"[+-]?(\d+(\.\d*)?|\.\d+)", text):
        return None
    value = float(text)
    return value if math.isfinite(value) else None


def distance(a, b):
    """Metres between two (latitude, longitude)."""
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 \
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371008.8 * math.asin(min(1.0, math.sqrt(h)))


def position_problem(latitude, longitude):
    """Why a position cannot be a launch site, or None."""
    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
        return "The latitude must be within 90 and the longitude within 180."
    if not abs(latitude) < POLE:
        return "That position is too near a pole."
    if any(abs(latitude - a) < 0.01 and abs(longitude - b) < 0.01 for a, b in NO_SITE):
        return "That position is the one a design holds when no site was set."
    return None


def parse_body(body, fields):
    """(values by field id, the boxes ticked, problems) from the text of a submission."""
    body = re.sub(r"<!--.*?-->", "", (body or "").replace("\r\n", "\n"), flags=re.S)
    headings = {label: key for key, label in fields.items()}
    headings[AGREEMENT] = AGREEMENT
    found = [m for m in re.finditer(r"^###[ \t]+(.+?)[ \t]*$", body, re.M)
             if m.group(1) in headings]
    values, ticked, problems = {}, [], []
    for i, match in enumerate(found):
        key = headings[match.group(1)]
        end = found[i + 1].start() if i + 1 < len(found) else len(body)
        text = body[match.end():end].strip()
        if key in values:
            problems.append(f"The heading '{match.group(1)}' is there twice.")
            continue
        values[key] = "" if text == NO_RESPONSE else text
    for line in values.pop(AGREEMENT, "").split("\n"):
        tick = re.match(r"\s*-\s*\[[xX]\]\s*(.+?)\s*$", line)
        if tick:
            ticked.append(tick.group(1))
    return values, ticked, problems


def kind_of(issue):
    """"share", "change" or None for an issue that is not about a site."""
    labels = {label.get("name") for label in issue.get("labels") or []}
    body = issue.get("body") or ""
    if CHANGE_LABEL in labels or CHANGE_MARKER in body:
        return "change"
    if SHARE_LABEL in labels or SHARE_MARKER in body:
        return "share"
    return None


# --- the site files ---------------------------------------------------------

def site_path(site):
    return os.path.join("sites", site["country"].lower(), site["key"] + ".json")


def site_problems(site):
    """What is wrong with the contents of a site file, as a list."""
    if not isinstance(site, dict):
        return ["it is not an object"]
    out = [f"unknown entry '{key}'" for key in site if key not in ORDER]

    def text(key, limit, needed=False):
        value = site.get(key)
        if value is None and not needed:
            return
        if not isinstance(value, str) or not value or len(value) > limit or clean(value) != value:
            out.append(f"'{key}' is not a line of 1 to {limit} characters")

    text("name", NAME_LIMIT, True)
    text("note", NOTE_LIMIT)
    text("club", CLUB_LIMIT)
    if not (isinstance(site.get("key"), str) and KEY.match(site["key"])):
        out.append("'key' is not a short name")
    lat, lon = site.get("lat"), site.get("lon")
    if not all(type(v) in (int, float) and math.isfinite(v) for v in (lat, lon)):
        out.append("'lat' and 'lon' are not numbers")
    elif position_problem(lat, lon):
        out.append(position_problem(lat, lon))
    if not isinstance(site.get("country"), str) or site.get("country") not in COUNTRIES:
        out.append("'country' is not a two-letter country code")
    pads = site.get("pads", [])
    if not (isinstance(pads, list) and len(pads) <= PAD_LIMIT and all(
            isinstance(p, list) and len(p) == 2
            and all(type(v) in (int, float) and math.isfinite(v) for v in p)
            and position_problem(*p) is None for p in pads)):
        out.append("'pads' is not a list of positions")
    website = site.get("website")
    if website is not None and not (isinstance(website, str) and len(website) <= WEBSITE_LIMIT
                                    and WEBSITE.match(website)):
        out.append("'website' is not a web address")
    ceiling = site.get("ceiling_ft")
    if ceiling is not None and not (type(ceiling) is int and 0 < ceiling <= CEILING_LIMIT):
        out.append("'ceiling_ft' is not a height in feet")
    for key in ("added", "checked"):
        if not (isinstance(site.get(key), str) and DATE.match(site[key])):
            out.append(f"'{key}' is not a date such as 2026-12-15")
    if not (isinstance(site.get("submitted_by"), str) and LOGIN.match(site["submitted_by"])):
        out.append("'submitted_by' is not a GitHub name")
    if not (type(site.get("version")) is int and site["version"] >= 1):
        out.append("'version' is not a whole number from 1")
    if site.get("status") not in STATUSES:
        out.append("'status' is not active or closed")
    return out


def load_sites(root=ROOT):
    """Every site in sites/, by short name. Raises ValueError naming a file that is wrong."""
    sites = {}
    folder = os.path.join(root, "sites")
    for base, _, names in sorted(os.walk(folder)):
        for name in sorted(names):
            path = os.path.join(base, name)
            shown = os.path.relpath(path, root).replace(os.sep, "/")
            try:
                with open(path, encoding="utf-8") as handle:
                    site = json.load(handle)
            except (OSError, ValueError, RecursionError) as exc:
                raise ValueError(f"{shown}: {exc}") from None
            problems = site_problems(site)
            if problems:
                raise ValueError(f"{shown}: {'; '.join(problems)}")
            if shown != site_path(site).replace(os.sep, "/"):
                raise ValueError(f"{shown}: should be {site_path(site)}")
            if site["key"] in sites:
                raise ValueError(f"{shown}: the key '{site['key']}' is used twice")
            sites[site["key"]] = site
    return dict(sorted(sites.items()))


def make_key(name, taken):
    """A short name for a new site that no other has."""
    plain = "".join(c for c in unicodedata.normalize("NFKD", name.split(",")[0])
                    if not unicodedata.combining(c)).casefold()
    stem = re.sub(r"[^a-z0-9]+", "-", plain).strip("-")[:30].strip("-") or "site"
    key, n = stem, 2
    while key in taken:
        key, n = f"{stem}-{n}", n + 1
    return key


# --- a submission -----------------------------------------------------------

class Report:
    def __init__(self, kind):
        self.kind = kind
        self.site = None    # the site file as it would be written
        self.old = None     # the site as it is now, for a change
        self.errors = []
        self.warnings = []

    def changed(self):
        """The entries a change would alter."""
        if not (self.site and self.old):
            return []
        return [key for key in ORDER if key not in ("version", "checked")
                and self.site.get(key) != self.old.get(key)]


def _apply(site, values, report):
    """Put the boxes that were filled in on top of a site."""
    errors = report.errors
    filled = {key: value for key, value in values.items() if value.strip()}

    for key in [key for key in filled if key in FIELDS and key not in OPTIONAL]:
        if filled[key].strip() == REMOVE:
            errors.append(f"'{FIELDS[key]}' cannot be removed.")
            del filled[key]

    def removes(key):
        if filled.get(key, "").strip() == REMOVE:
            site.pop(key, None)
            return True
        return False

    if "site_name" in filled:
        name = clean(filled["site_name"])
        if not name:
            errors.append("Give the site a name.")
        elif len(name) > NAME_LIMIT:
            errors.append(f"The name is too long: keep it to {NAME_LIMIT} characters.")
        else:
            site["name"] = name
    for key, entry, title in (("latitude", "lat", "latitude"), ("longitude", "lon", "longitude")):
        if key in filled:
            value = number(filled[key])
            if value is None:
                errors.append(f"The {title} must be a number in decimal degrees, such as "
                              + ("55.7266." if key == "latitude" else "-4.8116."))
            else:
                site[entry] = round(value, 6)
    if "country" in filled:
        code = clean(filled["country"]).upper()
        code = "GB" if code == "UK" else code
        if code in COUNTRIES:
            site["country"] = code
        else:
            errors.append("The country must be a two-letter code, such as GB or IE.")
    for key, limit in (("note", NOTE_LIMIT), ("club", CLUB_LIMIT)):
        if key in filled and not removes(key):
            value = clean(filled[key])
            if len(value) > limit:
                errors.append(f"The {key} is too long: keep it to {limit} characters.")
            elif value:
                site[key] = value
    if "website" in filled and not removes("website"):
        value = filled["website"].strip()
        if len(value) <= WEBSITE_LIMIT and WEBSITE.match(value):
            site["website"] = value
        else:
            errors.append("The website must be one address starting http:// or https://.")
    if "ceiling_ft" in filled and not removes("ceiling_ft"):
        value = number(re.sub(r",|\s*(ft|feet)\s*$", "", filled["ceiling_ft"].strip(), flags=re.I))
        if value is None or not 0 < value <= CEILING_LIMIT:
            errors.append("The permission height must be a number of feet, such as 5000.")
        else:
            site["ceiling_ft"] = max(1, int(round(value)))
    if "pads" in filled and not removes("pads"):
        pads = []
        for line in filled["pads"].split("\n"):
            if not line.strip():
                continue
            match = re.fullmatch(r"\s*([^,\s]+)\s*[, ]\s*([^,\s]+)\s*", line)
            pair = match and (number(match[1]), number(match[2]))
            if not pair or None in pair or position_problem(*pair):
                errors.append("Each launch pad needs its own line: latitude, longitude.")
                return
            pads.append([round(pair[0], 6), round(pair[1], 6)])
        if len(pads) > PAD_LIMIT:
            errors.append(f"Give no more than {PAD_LIMIT} launch pads.")
        elif pads:
            site["pads"] = pads


def _check_place(site, others, report):
    """The rules on where a site is and what it is called, against the others in the list."""
    position = (site["lat"], site["lon"])
    problem = position_problem(*position)
    if problem:
        report.errors.append(problem)
        return
    boxes = BOUNDS.get(site["country"])
    if boxes is None:
        report.warnings.append("The position was not checked against the country: please look "
                               "at the map.")
    elif not any(s <= position[0] <= n and w <= position[1] <= e for s, n, w, e in boxes):
        report.errors.append(f"That position is not in {site['country']}. Check the country code, "
                             "and that the latitude and longitude are not swapped or missing a "
                             "minus sign.")
    name = site["name"].casefold()
    if name in (text.casefold() for text in RESERVED):
        report.errors.append("That name is one ClusterDuck uses itself: choose another.")
    for other in others:
        if other["status"] != "active":
            continue
        if other["name"].casefold() == name:
            report.errors.append(f"There is already a site with that name (key `{other['key']}`).")
        if distance(position, (other["lat"], other["lon"])) < NEAR_M:
            report.errors.append(f"A site is already listed within {NEAR_M:.0f} m of there (key "
                                 f"`{other['key']}`). Ask for a change to it instead.")
    for pad in site.get("pads", []):
        if distance(position, pad) > 1000 * PAD_KM:
            report.errors.append(f"A launch pad is more than {PAD_KM:g} km from the site.")


def examine(kind, body, author, sites, today=None):
    """The Report on a submission. sites is the list as it stands, by key."""
    report = Report(kind)
    today = today or datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    values, ticked, problems = parse_body(body, FIELDS if kind == "share" else CHANGE_FIELDS)
    report.errors += problems
    if any(agreement not in ticked for agreement in AGREEMENTS):
        report.errors.append("All the boxes under Agreement must be ticked.")
    if kind == "share":
        for key, title in (("site_name", "Site name"), ("latitude", "Latitude"),
                           ("longitude", "Longitude"), ("country", "Country")):
            if not values.get(key, "").strip():
                report.errors.append(f"'{title}' is empty.")
        site = {"added": today, "checked": today, "submitted_by": author, "version": 1,
                "status": "active"}
        _apply(site, values, report)
        if all(key in site for key in ("name", "lat", "lon", "country")):
            site["key"] = make_key(site["name"], set(sites))
            _check_place(site, sites.values(), report)
            report.site = {key: site[key] for key in ORDER if key in site}
    else:
        key = clean(values.get("site_key", "")).strip("`").lower()
        old = sites.get(key)
        if old is None:
            report.errors.append("There is no site with that key in the list.")
            return report
        report.old = old
        site = dict(old, checked=today, version=old["version"] + 1)
        action = clean(values.get("action", ""))
        if action == CLOSE:
            if old["status"] == "closed":
                report.errors.append("That site is closed already.")
            site["status"] = "closed"
        elif action == CHANGE:
            _apply(site, {k: v for k, v in values.items() if k in FIELDS}, report)
            site["status"] = "active"
            _check_place(site, [s for k, s in sites.items() if k != key], report)
        else:
            report.errors.append(f"'What to do' must be '{CHANGE}' or '{CLOSE}'.")
        report.site = {k: site[k] for k in ORDER if k in site}
        if not report.errors and not report.changed():
            report.errors.append("Nothing in that would change the site.")
    return report


def _block(value):
    """A value shown as code, where GitHub follows no links and pings nobody."""
    return "```json\n" + json.dumps(value, indent=2, ensure_ascii=False) + "\n```"


def comment(report):
    lines = [CHECK_MARKER]
    if report.errors:
        lines.append("**Please fix these before it can be added.** Edit the text above, and the "
                     "check runs again.")
        lines += [""] + [f"- {text}" for text in report.errors]
    else:
        lines.append("**Checked: waiting for the maintainer to approve it.**")
    if report.warnings:
        lines += ["", "Worth a look:"] + [f"- {text}" for text in report.warnings]
    site = report.site
    if site:
        if report.old:
            changed = report.changed()
            lines += ["", "Changes: " + (", ".join(changed) or "none"), "", "Now:",
                      _block(report.old), "", "Would become:"]
        else:
            lines += ["", "What would be added:"]
        lines.append(_block(site))
        where = f"{site['lat']:.6f}", f"{site['lon']:.6f}"
        lines += ["", f"[See the position on OpenStreetMap](https://www.openstreetmap.org/?mlat="
                      f"{where[0]}&mlon={where[1]}#map=16/{where[0]}/{where[1]})"]
    return "\n".join(lines)


# --- GitHub -----------------------------------------------------------------

class GitHub:
    def __init__(self, repo, token, api="https://api.github.com"):
        self.repo, self.token, self.api = repo, token, api

    def call(self, method, path, body=None):
        """The reply to a request on this repository. Raises urllib.error.HTTPError."""
        request = urllib.request.Request(
            f"{self.api}/repos/{self.repo}{path}", method=method,
            data=None if body is None else json.dumps(body).encode(),
            headers={"Accept": "application/vnd.github+json",
                     "Authorization": f"Bearer {self.token}",
                     "X-GitHub-Api-Version": "2022-11-28",
                     "User-Agent": "clusterduck-sites"})
        with urllib.request.urlopen(request, timeout=30) as response:
            data = response.read()
        return json.loads(data) if data else None


def ensure_labels(api):
    have = {label["name"] for label in api.call("GET", "/labels?per_page=100")}
    for name, (colour, description) in LABELS.items():
        if name not in have:
            try:
                api.call("POST", "/labels", {"name": name, "color": colour,
                                             "description": description})
            except urllib.error.HTTPError as exc:
                if exc.code != 422:     # someone else made it first
                    raise


def upsert_comment(api, number, text):
    """One comment from the check on each submission, kept up to date."""
    for old in api.call("GET", f"/issues/{number}/comments?per_page=100"):
        if (old.get("body") or "").startswith(CHECK_MARKER) \
                and (old.get("user") or {}).get("type") == "Bot":
            api.call("PATCH", f"/issues/comments/{old['id']}", {"body": text})
            return
    api.call("POST", f"/issues/{number}/comments", {"body": text})


def set_labels(api, issue, add=(), remove=()):
    have = {label.get("name") for label in issue.get("labels") or []}
    new = [name for name in add if name not in have]
    if new:
        api.call("POST", f"/issues/{issue['number']}/labels", {"labels": new})
    for name in remove:
        if name in have:
            try:
                api.call("DELETE", f"/issues/{issue['number']}/labels/{name}")
            except urllib.error.HTTPError as exc:
                if exc.code != 404:
                    raise


def check_event(event, api, root=ROOT):
    """Check the submission an issue event is about. Returns the Report, or None."""
    issue = event.get("issue") or {}
    kind = kind_of(issue)
    if issue.get("state") != "open" or "pull_request" in issue or kind is None:
        return None
    ensure_labels(api)
    report = examine(kind, issue.get("body"), issue["user"]["login"], load_sites(root))
    upsert_comment(api, issue["number"], comment(report))
    add = [SHARE_LABEL if kind == "share" else CHANGE_LABEL,
           NEEDS_FIX if report.errors else READY]
    remove = [READY if report.errors else NEEDS_FIX]
    if event.get("action") == "edited":
        remove.append(APPROVED)     # it is not what was approved any more
    set_labels(api, issue, add, remove)
    return report


def main(argv):
    if argv[1:] == ["files"]:
        try:
            sites = load_sites()
        except ValueError as exc:
            print(exc)
            return 1
        print(f"{len(sites)} site files are sound.")
        return 0
    if argv[1:] == ["event"]:
        with open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8") as handle:
            event = json.load(handle)
        api = GitHub(os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_TOKEN"])
        report = check_event(event, api)
        print("Not a site submission." if report is None
              else f"{len(report.errors)} problems found.")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
