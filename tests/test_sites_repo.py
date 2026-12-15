"""Tests of the submission checks and publishing. GitHub is a stand-in; git is the real one,
working on a throwaway repository."""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import build_index          # noqa: E402
import check_site           # noqa: E402
import publish_site         # noqa: E402
from check_site import AGREEMENTS, examine, kind_of, parse_body    # noqa: E402


def body(fields=None, ticks=AGREEMENTS, change=False):
    """A submission as GitHub writes a filled-in issue form."""
    headings = check_site.CHANGE_FIELDS if change else check_site.FIELDS
    values = dict(fields or {})
    parts = [f"### {label}\n\n{values.get(key) or '_No response_'}\n"
             for key, label in headings.items()]
    parts.append("### Agreement\n\n" + "\n".join(f"- [X] {text}" for text in ticks))
    return "\n".join(parts)


NEW = {"site_name": "Back field, Ayr", "latitude": "55.45", "longitude": "-4.6",
       "country": "gb", "note": "By the second gate."}


def site(key="ears", name="EARS, Elsworth", lat=52.2534, lon=-0.0861, **extra):
    return {"key": key, "name": name, "lat": lat, "lon": lon, "country": "GB",
            "added": "2026-12-15", "checked": "2026-12-15", "submitted_by": "GeneralScotch",
            "version": 1, "status": "active", **extra}


class Parsing(unittest.TestCase):
    def test_reads_a_form(self):
        values, ticked, problems = parse_body(body(NEW), check_site.FIELDS)
        self.assertEqual(values["site_name"], "Back field, Ayr")
        self.assertEqual(values["club"], "")
        self.assertEqual(len(ticked), 3)
        self.assertEqual(problems, [])

    def test_windows_line_ends_and_the_apps_marker(self):
        text = body(NEW).replace("\n", "\r\n") + "\r\n<!-- clusterduck-sites: share app=1 -->"
        values, ticked, _ = parse_body(text, check_site.FIELDS)
        self.assertEqual(values["latitude"], "55.45")
        self.assertEqual(len(ticked), 3)

    def test_a_heading_twice_is_refused(self):
        report = examine("share", body(NEW) + "\n### Latitude\n\n1\n", "someone", {})
        self.assertTrue(any("twice" in e for e in report.errors))

    def test_kind(self):
        self.assertEqual(kind_of({"labels": [{"name": "site-submission"}]}), "share")
        self.assertEqual(kind_of({"labels": [], "body": "<!-- clusterduck-sites: change x"}),
                         "change")
        self.assertIsNone(kind_of({"labels": [], "body": "a question"}))
        self.assertIsNone(kind_of({"body": None}))


class NewSites(unittest.TestCase):
    def errors(self, sites=None, ticks=AGREEMENTS, **change):
        fields = {**NEW, **change}
        return examine("share", body(fields, ticks), "someone", sites or {}).errors

    def test_a_good_one(self):
        report = examine("share", body(NEW), "someone", {}, today="2026-12-20")
        self.assertEqual(report.errors, [])
        self.assertEqual(report.site["key"], "back-field")
        self.assertEqual(report.site["country"], "GB")
        self.assertEqual(report.site["added"], "2026-12-20")
        self.assertEqual(report.site["submitted_by"], "someone")
        self.assertEqual(check_site.site_problems(report.site), [])

    def test_uk_means_gb(self):
        self.assertEqual(self.errors(country="UK"), [])

    def test_bad_entries(self):
        for change in ({"latitude": "nan"}, {"latitude": "1e400"}, {"latitude": "91"},
                       {"longitude": "4.6"}, {"latitude": "86"}, {"latitude": "9" * 5000},
                       {"country": "XX"}, {"site_name": ""}, {"site_name": "x" * 81},
                       {"site_name": "As in Set up"}, {"note": "x" * 301},
                       {"website": "javascript:alert(1)"}, {"ceiling_ft": "high"},
                       {"ceiling_ft": "-5"}, {"pads": "1, 2"}, {"pads": "one"},
                       {"latitude": "28.61", "longitude": "-80.6", "country": "US"},
                       {"latitude": "-", "longitude": "-"}):
            with self.subTest(change=str(change)[:60]):
                self.assertTrue(self.errors(**change))

    def test_extras(self):
        report = examine("share", body({**NEW, "ceiling_ft": "5,000 ft",
                                        "website": "https://example.org/field",
                                        "pads": "55.4501, -4.6002"}), "someone", {})
        self.assertEqual(report.errors, [])
        self.assertEqual(report.site["ceiling_ft"], 5000)
        self.assertEqual(report.site["pads"], [[55.4501, -4.6002]])

    def test_agreement_needed(self):
        self.assertTrue(self.errors(ticks=AGREEMENTS[:2]))

    def test_near_another_or_the_same_name(self):
        sites = {"a": site("a", "Other", 55.4504, -4.6)}
        self.assertTrue(any("within 100 m" in e for e in self.errors(sites)))
        sites = {"a": site("a", "back field, ayr", 57.0, -4.0)}
        self.assertTrue(any("that name" in e for e in self.errors(sites)))
        sites = {"a": site("a", "Back field, Ayr", 55.45, -4.6, status="closed")}
        self.assertEqual(self.errors(sites), [])

    def test_key_is_not_taken(self):
        sites = {"back-field": site("back-field", "Elsewhere")}
        self.assertEqual(examine("share", body(NEW), "x", sites).site["key"], "back-field-2")

    def test_a_country_without_bounds_is_warned_about(self):
        report = examine("share", body({**NEW, "country": "KE", "latitude": "1",
                                        "longitude": "37"}), "x", {})
        self.assertEqual(report.errors, [])
        self.assertTrue(report.warnings)

    def test_comment_does_not_ping_or_link(self):
        report = examine("share", body({**NEW, "note": "@everyone ``` <script>"}), "x", {})
        text = check_site.comment(report)
        inside = text.split("```json")[1].split("\n```")[0]
        self.assertIn("@everyone", inside)
        self.assertNotIn("@everyone", text.replace(inside, ""))


class Changes(unittest.TestCase):
    SITES = {"ears": site(note="Old note.", club="EARS"),
             "other": site("other", "Other", 53.0, -1.0)}

    def report(self, **fields):
        fields = {"site_key": "ears", "action": check_site.CHANGE, **fields}
        return examine("change", body(fields, change=True), "x", self.SITES, today="2027-01-01")

    def test_change_one_thing(self):
        report = self.report(note="New note.")
        self.assertEqual(report.errors, [])
        self.assertEqual(report.changed(), ["note"])
        self.assertEqual(report.site["version"], 2)
        self.assertEqual(report.site["checked"], "2027-01-01")
        self.assertEqual(report.site["submitted_by"], "GeneralScotch")
        self.assertEqual(report.site["club"], "EARS")

    def test_hyphen_removes(self):
        report = self.report(note="-", club="-")
        self.assertEqual(report.errors, [])
        self.assertNotIn("note", report.site)
        self.assertNotIn("club", report.site)

    def test_a_hyphen_does_not_remove_the_name(self):
        self.assertTrue(self.report(site_name="-").errors)

    def test_nothing_to_change(self):
        self.assertTrue(self.report(note="Old note.").errors)

    def test_close(self):
        report = self.report(action=check_site.CLOSE)
        self.assertEqual(report.errors, [])
        self.assertEqual(report.site["status"], "closed")

    def test_unknown_site_and_action(self):
        self.assertTrue(self.report(site_key="nowhere", note="x").errors)
        self.assertTrue(self.report(action="Delete it", note="x").errors)

    def test_moving_onto_another(self):
        self.assertTrue(self.report(latitude="53.0", longitude="-1.0").errors)


class FakeGitHub:
    def __init__(self, permission="read"):
        self.permission, self.calls, self.labels = permission, [], []

    def call(self, method, path, body=None):
        self.calls.append((method, path, body))
        if method == "GET" and path.startswith("/labels"):
            return [{"name": n} for n in self.labels]
        if method == "GET" and "/comments" in path:
            return []
        if method == "GET" and "/permission" in path:
            return {"permission": self.permission}
        return {}

    def posted(self, suffix):
        return [b for m, p, b in self.calls if m == "POST" and p.endswith(suffix)]


def event(text, action="opened", labels=("site-submission",), sender="owner", number=7,
          label=None):
    return {"action": action, "label": {"name": label} if label else None,
            "issue": {"number": number, "state": "open", "body": text,
                      "labels": [{"name": n} for n in labels], "user": {"login": "someone"}},
            "sender": {"login": sender}, "repository": {"owner": {"login": "owner"}}}


class Checking(unittest.TestCase):
    def test_good_and_bad(self):
        for fields, label in ((NEW, "ready"), ({**NEW, "latitude": "x"}, "needs-fix")):
            api = FakeGitHub()
            check_site.check_event(event(body(fields)), api, ROOT)
            self.assertEqual(api.posted("/issues/7/labels")[0]["labels"], [label])
            self.assertTrue(api.posted("/issues/7/comments"))

    def test_an_upload_gets_its_label_from_the_marker(self):
        api = FakeGitHub()
        text = body(NEW) + "\n<!-- clusterduck-sites: share app=1 -->"
        check_site.check_event(event(text, labels=()), api, ROOT)
        self.assertIn("site-submission", api.posted("/issues/7/labels")[0]["labels"])

    def test_an_edit_takes_the_approval_off(self):
        api = FakeGitHub()
        check_site.check_event(event(body(NEW), "edited", ("site-submission", "approved")), api,
                               ROOT)
        self.assertIn(("DELETE", "/issues/7/labels/approved", None), api.calls)

    def test_other_issues_are_left_alone(self):
        api = FakeGitHub()
        self.assertIsNone(check_site.check_event(event("hello", labels=()), api, ROOT))
        self.assertEqual(api.calls, [])


class Publishing(unittest.TestCase):
    def setUp(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        self.origin = os.path.join(folder, "origin.git")
        self.work = os.path.join(folder, "work")
        self.run_git("init", "--bare", "-b", "main", self.origin)
        self.run_git("clone", self.origin, self.work)
        shutil.copytree(os.path.join(ROOT, "sites"), os.path.join(self.work, "sites"))
        build_index.write(self.work)
        self.commit(self.work, "start")
        self.run_git("-C", self.work, "push", "origin", "HEAD:main")

    def run_git(self, *args):
        return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout

    def commit(self, work, message):
        self.run_git("-C", work, "add", "-A")
        self.run_git("-C", work, "-c", "user.name=t", "-c", "user.email=t@localhost",
                     "commit", "-m", message)

    def publish(self, text, api=None, **more):
        api = api or FakeGitHub()
        given = event(text, "labeled", label="approved", **more)
        with contextlib.redirect_stdout(io.StringIO()):
            report = publish_site.publish_event(given, api, self.work)
        return report, api

    def files(self):
        return self.run_git("-C", self.origin, "ls-tree", "-r", "--name-only", "main").split()

    def index(self):
        return json.loads(self.run_git("-C", self.origin, "show", "main:index.json"))

    def test_adds_a_site(self):
        report, api = self.publish(body(NEW))
        self.assertEqual(report.site["key"], "back-field")
        self.assertIn("sites/gb/back-field.json", self.files())
        self.assertIn("back-field", [s["key"] for s in self.index()["sites"]])
        self.assertIn(("PATCH", "/issues/7", {"state": "closed", "state_reason": "completed"}),
                      api.calls)

    def test_only_the_approved_label_from_someone_allowed(self):
        report, api = self.publish(body(NEW), sender="stranger")
        self.assertIsNone(report)
        self.assertNotIn("sites/gb/back-field.json", self.files())
        report, _ = self.publish(body(NEW), FakeGitHub("write"), sender="helper")
        self.assertIsNotNone(report)

    def test_a_bad_one_is_not_added(self):
        report, api = self.publish(body({**NEW, "latitude": "x"}))
        self.assertIsNone(report)
        self.assertNotIn("sites/gb/back-field.json", self.files())
        self.assertEqual(api.posted("/issues/7/labels")[0]["labels"], ["needs-fix"])

    def test_a_country_change_moves_the_file(self):
        change = {"site_key": "gortin", "action": check_site.CHANGE, "country": "IE",
                  "latitude": "54.0", "longitude": "-7.3"}
        report, _ = self.publish(body(change, change=True), labels=("site-change",))
        self.assertIsNotNone(report)
        self.assertIn("sites/ie/gortin.json", self.files())
        self.assertNotIn("sites/gb/gortin.json", self.files())

    def test_another_publish_got_in_first(self):
        other = self.work + "2"
        self.run_git("clone", self.origin, other)
        push = subprocess.run
        raced = []

        def racing(command, **kwargs):
            if "push" in command and not raced:
                raced.append(True)
                with open(os.path.join(other, "extra.txt"), "w", encoding="utf-8") as f:
                    f.write("x\n")
                self.commit(other, "got in first")
                push(["git", "-C", other, "push", "origin", "HEAD:main"], check=True,
                     capture_output=True)
            return push(command, **kwargs)

        with mock.patch.object(publish_site.subprocess, "run", racing):
            report = publish_site.publish_event(
                event(body(NEW), "labeled", label="approved"), FakeGitHub(), self.work)
        self.assertIsNotNone(report)
        self.assertIn("extra.txt", self.files())
        self.assertIn("sites/gb/back-field.json", self.files())


class TheList(unittest.TestCase):
    def test_every_file_is_sound_and_indexed(self):
        self.assertTrue(check_site.load_sites(ROOT))
        self.assertTrue(build_index.current(ROOT))

    def test_the_forms_use_the_headings_the_check_reads(self):
        for name, fields in (("site.yml", check_site.FIELDS),
                             ("change.yml", check_site.CHANGE_FIELDS)):
            with open(os.path.join(ROOT, ".github", "ISSUE_TEMPLATE", name),
                      encoding="utf-8") as handle:
                lines = [line.strip() for line in handle]
            ids = [line[4:] for line in lines if line.startswith("id: ")]
            self.assertEqual(ids, [*fields, "agreement"])
            for label in [*fields.values(), "Agreement"]:
                self.assertIn(f"label: {label}", lines)
            for text in AGREEMENTS:
                self.assertIn(f"- label: {text}", lines)


if __name__ == "__main__":
    unittest.main()
