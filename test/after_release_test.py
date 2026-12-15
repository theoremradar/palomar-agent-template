#!/usr/bin/env python3
"""Tests for `scripts/after-release.py`, and for how `scripts/release.sh` ends.

Nothing here reaches the network: Zenodo's and ORCID's answers are stand-ins passed to the
script's functions, and the one run of the release script uses stand-ins for `gh`, `curl` and
`sleep` on the PATH. Every name, title, DOI and ID below is made up. The DOIs use DataCite's test
prefix, and the ORCID iD is the sample one from ORCID's own documentation.
Usage: python3 test/after_release_test.py
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import pathlib
import re
import shutil
import stat
import subprocess
import tempfile
import unittest
import urllib.error
import urllib.parse

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "after-release.py"
spec = importlib.util.spec_from_file_location("after_release", SCRIPT)
after = importlib.util.module_from_spec(spec)
spec.loader.exec_module(after)

TITLE = "Lean 4 Formalization of a Made-Up Theorem"
PID = "PALOMAR-2026-01-02-000003"
OTHER_PID = "PALOMAR-2026-01-02-000004"
ENTRY = f"https://palomar-registry.org/entry.html?id={PID}"
CONCEPT = "10.5072/zenodo.100"
DOI_V1 = "10.5072/zenodo.101"
DOI_V2 = "10.5072/zenodo.102"
ORCID = "0000-0002-1825-0097"
# Below the range ORCID assigns from, so it is nobody's. ORCID above is ORCID's own fictional record.
PAPER_ORCID = "0000-0000-0000-0001"
ENV = {
    **os.environ,
    "GIT_AUTHOR_NAME": "test", "GIT_AUTHOR_EMAIL": "test@example.invalid",
    "GIT_COMMITTER_NAME": "test", "GIT_COMMITTER_EMAIL": "test@example.invalid",
}

ENTRY_ITEM = {"identifier": ENTRY, "relation": "isDocumentedBy", "resource_type": "other", "scheme": "url"}
ARXIV_ITEM = {"identifier": "arXiv:2601.12345v1", "relation": "cites", "resource_type": "publication-preprint"}


def zenodo_file(version="1.0.0", entry=False, orcid=True, title=TITLE) -> dict:
    creator = {"name": "Author, Some"}
    if orcid:
        creator["orcid"] = ORCID
    return {
        "title": title,
        "version": version,
        "description": "<p>A made-up formalization — with a dash that is not ASCII.</p>",
        "upload_type": "software",
        "access_right": "open",
        "license": "apache-2.0",
        "creators": [creator],
        # Copies: a test that changes an item must not change it for the tests after it.
        "related_identifiers": [dict(ARXIV_ITEM)] + ([dict(ENTRY_ITEM)] if entry else []),
    }


def cff_file(version="1.0.0", doi="", title=TITLE, orcid=True) -> str:
    lines = [
        "cff-version: 1.2.0",
        'message: "If you use this formalization, please cite it."',
        f'title: "{title}"',
        f'version: "{version}"',
        'license: "Apache-2.0"',
    ]
    if doi:
        lines.append(f"doi: {doi}")
    lines += ["authors:", '  - family-names: "Author"', '    given-names: "Some"']
    if orcid:
        lines.append(f'    orcid: "https://orcid.org/{ORCID}"')
    # The paper's own author, with an ORCID iD that is not the formalization author's.
    lines += ["references:", "  - type: article", "    authors:", '      - family-names: "Writer"', f'        orcid: "https://orcid.org/{PAPER_ORCID}"']
    return "\n".join(lines) + "\n"


def record(version="1.0.0", doi=DOI_V1, entry=False, orcid=True, title=TITLE) -> dict:
    """One record, in the shape Zenodo's public API gives it."""
    creator = {"name": "Author, Some"}
    if orcid:
        creator["orcid"] = ORCID
    related = [{"identifier": "arXiv:2601.12345v1", "relation": "cites", "scheme": "arxiv"}]
    if entry:
        related.append({"identifier": ENTRY, "relation": "isDocumentedBy", "scheme": "url"})
    return {
        "doi": doi,
        "conceptdoi": CONCEPT,
        "metadata": {"title": title, "version": version, "creators": [creator], "related_identifiers": related},
    }


def hits(*records) -> dict:
    return {"hits": {"hits": list(records)}}


def works(*dois, in_summary=False, relationship="self", entry=True) -> dict:
    """An ORCID works answer, in the shape of the public API's v3.0. Each work has the DOI and,
    unless `entry` is false, the Palomar entry's address as a second identifier."""
    groups = []
    for doi in dois:
        ids = {"external-id": [{"external-id-type": "doi", "external-id-value": doi, "external-id-relationship": relationship}]}
        if entry:
            ids["external-id"].append({"external-id-type": "uri", "external-id-value": ENTRY, "external-id-relationship": "self"})
        groups.append({"external-ids": {"external-id": []}, "work-summary": [{"external-ids": ids}]} if in_summary
                      else {"external-ids": ids, "work-summary": []})
    return {"group": groups}


class Repo(unittest.TestCase):
    """A throwaway repository with the three files, and stand-ins for the two services."""

    def setUp(self):
        self.root = pathlib.Path(tempfile.mkdtemp(prefix="after-release-test."))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.asked = []
        self.pushes = False
        self.zenodo = hits()
        self.orcid = works()

    def files(self, zenodo: dict, cff: str, readme: str):
        (self.root / ".zenodo.json").write_text(json.dumps(zenodo, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        (self.root / "CITATION.cff").write_text(cff, encoding="utf-8")
        (self.root / "README.md").write_text(readme, encoding="utf-8")

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.root), *args], check=True, capture_output=True, text=True, env=ENV).stdout

    def commit(self, message="files"):
        if not (self.root / ".git").exists():
            self.git("init", "-q", "-b", "main")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)
        if self.pushes:
            self.git("push", "-q")

    def upstream(self):
        """Give the branch an upstream, pushed, and keep it pushed at each later commit."""
        remote = pathlib.Path(tempfile.mkdtemp(prefix="after-release-remote."))
        self.addCleanup(shutil.rmtree, remote, True)
        subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
        self.git("remote", "add", "origin", str(remote))
        self.git("push", "-q", "-u", "origin", "main")
        self.pushes = True

    def fetch(self, url):
        self.asked.append(url)
        answer = self.orcid if "orcid.org" in url else self.zenodo
        if isinstance(answer, Exception):
            raise answer
        return answer

    def run_script(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = after.main(list(argv), root=self.root, fetch=self.fetch)
        self.out, self.err = out.getvalue(), err.getvalue()
        return code

    def row(self, name):
        for line in self.out.splitlines():
            if line.strip().startswith(name):
                return line
        self.fail(f"no line for {name!r} in:\n{self.out}")


README_BARE = "# A made-up formalization\n\nWhat it proves.\n"
README_LINKED = README_BARE + f"\n- Palomar Registry: [{PID}]({ENTRY})\n- Zenodo archive: [{CONCEPT}](https://doi.org/{CONCEPT}) (all versions)\n"


class FirstRelease(Repo):
    def setUp(self):
        super().setUp()
        self.files(zenodo_file(), cff_file(), README_BARE)
        self.commit()
        self.zenodo = hits(record())

    def test_all_three_are_left_and_each_line_says_what(self):
        self.assertEqual(self.run_script("--palomar-id", PID), 3)
        self.assertIn("TO DO", self.row("Zenodo record"))
        self.assertIn(f"add the related identifier {ENTRY}", self.row("Zenodo record"))
        self.assertIn("not a new version", self.row("Zenodo record"))
        files = self.row("This repository")
        self.assertIn(f"doi: {CONCEPT}", files)
        self.assertIn(".zenodo.json: the Palomar entry", files)
        self.assertIn(f"README.md: a link to {ENTRY}", files)
        self.assertIn(f"README.md: a link to https://doi.org/{CONCEPT}", files)
        self.assertIn("TO DO", self.row("ORCID"))
        self.assertIn("Left: Zenodo record, This repository, ORCID.", self.out)
        self.assertIn(f"DOI of this version: {DOI_V1}", self.out)
        self.assertIn(f"All-versions DOI:    {CONCEPT}", self.out)

    def test_without_the_id_the_record_is_not_called_done(self):
        self.assertEqual(self.run_script(), 3)
        self.assertIn("NOT CHECKED", self.row("Zenodo record"))
        self.assertIn("--palomar-id", self.out)
        self.assertIn("Palomar entry:       not known here", self.out)
        self.assertIn(f"doi: {CONCEPT}", self.row("This repository"))

    def test_write_adds_the_two_metadata_lines_and_nothing_else(self):
        before = json.loads((self.root / ".zenodo.json").read_text(encoding="utf-8"))
        self.assertEqual(self.run_script("--palomar-id", PID, "--write"), 3)
        cff = (self.root / "CITATION.cff").read_text(encoding="utf-8").splitlines()
        self.assertEqual(cff[cff.index("authors:") - 1], f"doi: {CONCEPT}")
        now = json.loads((self.root / ".zenodo.json").read_text(encoding="utf-8"))
        self.assertEqual(now["related_identifiers"], before["related_identifiers"] + [ENTRY_ITEM])
        del now["related_identifiers"], before["related_identifiers"]
        self.assertEqual(now, before)
        self.assertIn("—", (self.root / ".zenodo.json").read_text(encoding="utf-8"))
        self.assertEqual((self.root / "README.md").read_text(encoding="utf-8"), README_BARE)
        self.assertIn(f"- Palomar Registry: [{PID}]({ENTRY})", self.out)
        self.assertIn(f"- Zenodo archive: [{CONCEPT}](https://doi.org/{CONCEPT}) (all versions)", self.out)
        self.assertIn("Nothing is committed.", self.out)
        self.assertEqual(self.git("rev-list", "--count", "HEAD").strip(), "1")
        self.assertEqual(sorted(l[3:] for l in self.git("status", "--porcelain").splitlines()), [".zenodo.json", "CITATION.cff"])
        # The diff of .zenodo.json is the added entry only: the file is not reformatted.
        added = [l for l in self.git("diff", "--", ".zenodo.json").splitlines() if l.startswith(("+", "-")) and not l.startswith(("+++", "---"))]
        self.assertTrue(all(l.startswith("+") for l in added[1:]), added)
        self.assertLessEqual(len(added), 8)

    def test_write_twice_writes_once(self):
        self.run_script("--palomar-id", PID, "--write")
        first = [(self.root / n).read_text(encoding="utf-8") for n in ("CITATION.cff", ".zenodo.json")]
        self.run_script("--write")
        self.assertIn("Wrote nothing", self.out)
        self.assertEqual(first, [(self.root / n).read_text(encoding="utf-8") for n in ("CITATION.cff", ".zenodo.json")])

    def test_write_needs_the_record(self):
        self.zenodo = hits()
        self.assertEqual(self.run_script("--palomar-id", PID, "--write"), 1)
        self.assertIn("nothing was written", self.err)
        self.assertEqual(self.git("status", "--porcelain").strip(), "")

    def test_an_id_that_is_not_one_is_refused(self):
        self.assertEqual(self.run_script("--palomar-id", "PALOMAR-1"), 1)
        self.assertIn("invalid Palomar ID", self.err)

    def test_the_record_as_release_sh_saved_it_is_read_from_the_file(self):
        saved = self.root.parent / (self.root.name + ".json")
        self.addCleanup(saved.unlink)
        saved.write_text(json.dumps(hits(record(entry=True))), encoding="utf-8")
        self.zenodo = urllib.error.URLError("must not be asked")
        self.run_script("--palomar-id", PID, "--record-file", str(saved))
        self.assertIn("NOTHING TO DO", self.row("Zenodo record"))
        self.assertFalse([u for u in self.asked if "zenodo.org" in u])


class LaterRelease(Repo):
    def setUp(self):
        super().setUp()
        self.files(zenodo_file("2.0.0", entry=True), cff_file("2.0.0", CONCEPT), README_LINKED)
        self.commit()
        self.upstream()
        self.zenodo = hits(record("2.0.0", DOI_V2, entry=True), record("1.0.0", DOI_V1, entry=True))
        self.orcid = works(CONCEPT)

    def test_nothing_is_left(self):
        self.assertEqual(self.run_script(), 0)
        for name in ("Zenodo record", "This repository", "ORCID"):
            self.assertIn("NOTHING TO DO", self.row(name))
        self.assertIn("Nothing is left of step 3.", self.out)
        self.assertIn(f"DOI of this version: {DOI_V2}", self.out)

    def test_the_record_is_found_by_the_all_versions_doi(self):
        self.run_script()
        first = urllib.parse.unquote_plus(self.asked[0])
        self.assertIn(f'conceptdoi:"{CONCEPT}"', first)

    def test_a_title_the_owner_changed_in_the_record_is_found_and_reported(self):
        self.zenodo = hits(record("2.0.0", DOI_V2, entry=True, title="A title set by hand"))
        self.assertEqual(self.run_script(), 3)
        self.assertIn("NOTHING TO DO", self.row("Zenodo record"))
        self.assertIn("the record's title is not the one in .zenodo.json or CITATION.cff.", self.row("This repository"))

    def test_a_changed_title_is_said_together_with_what_is_missing(self):
        self.zenodo = hits(record("2.0.0", DOI_V2, entry=True, title="A title set by hand"))
        (self.root / "README.md").write_text(README_BARE, encoding="utf-8")
        self.assertEqual(self.run_script(), 3)
        row = self.row("This repository")
        self.assertIn("missing: README.md: a link to", row)
        self.assertIn("Also, the record's title is not the one in .zenodo.json or CITATION.cff.", row)

    def test_a_readme_that_names_only_the_doi_of_a_version_is_not_done(self):
        (self.root / "README.md").write_text(README_BARE + f"\n[{PID}]({ENTRY}) and https://doi.org/{DOI_V1}\n", encoding="utf-8")
        self.commit("readme")
        self.assertEqual(self.run_script(), 3)
        self.assertIn(f"README.md: a link to https://doi.org/{CONCEPT}", self.row("This repository"))

    def test_links_written_and_not_committed(self):
        (self.root / "README.md").write_text(README_LINKED + "\nOne more line.\n", encoding="utf-8")
        self.assertEqual(self.run_script(), 3)
        self.assertIn("written and not committed", self.row("This repository"))

    def test_links_committed_and_not_pushed_then_pushed(self):
        self.pushes = False
        (self.root / "README.md").write_text(README_LINKED + "\nOne more line.\n", encoding="utf-8")
        self.commit("readme")
        self.assertEqual(self.run_script(), 3)
        self.assertIn("committed and not pushed", self.row("This repository"))
        self.git("push", "-q")
        self.assertEqual(self.run_script(), 0)

    def test_an_orcid_the_record_lacks_is_named(self):
        self.zenodo = hits(record("2.0.0", DOI_V2, entry=True, orcid=False))
        self.assertEqual(self.run_script(), 3)
        self.assertIn(f"add the author's ORCID iD {ORCID}", self.row("Zenodo record"))

    def test_a_relation_other_than_is_documented_by_is_said(self):
        rec = record("2.0.0", DOI_V2, entry=True)
        rec["metadata"]["related_identifiers"][-1]["relation"] = "isSupplementTo"
        self.zenodo = hits(rec)
        self.assertEqual(self.run_script(), 3)
        self.assertIn("a relation other than Is documented by", self.row("Zenodo record"))

    def test_no_orcid_on_file_asks_orcid_nothing(self):
        self.files(zenodo_file("2.0.0", entry=True, orcid=False), cff_file("2.0.0", CONCEPT, orcid=False), README_LINKED)
        self.commit("no orcid")
        self.zenodo = hits(record("2.0.0", DOI_V2, entry=True, orcid=False))
        self.assertEqual(self.run_script(), 0)
        self.assertIn("no ORCID iD is on file", self.row("ORCID"))
        self.assertFalse([u for u in self.asked if "orcid.org" in u])

    def test_an_orcid_that_only_citation_cff_has_is_not_an_author_with_none(self):
        self.files(zenodo_file("2.0.0", entry=True, orcid=False), cff_file("2.0.0", CONCEPT), README_LINKED)
        self.commit("orcid in one file")
        self.zenodo = hits(record("2.0.0", DOI_V2, entry=True, orcid=False))
        self.orcid = works()
        self.assertEqual(self.run_script(), 3)
        self.assertIn(f"add the author's ORCID iD {ORCID}", self.row("Zenodo record"))
        self.assertIn(f".zenodo.json: the ORCID iD {ORCID}, which CITATION.cff has", self.row("This repository"))
        self.assertIn("TO DO", self.row("ORCID"))
        self.assertTrue([u for u in self.asked if f"/{ORCID}/works" in u])
        self.assertNotIn(PAPER_ORCID, self.out)
        self.assertFalse([u for u in self.asked if PAPER_ORCID in u])

    def test_an_orcid_that_only_zenodo_json_has_is_said(self):
        self.files(zenodo_file("2.0.0", entry=True), cff_file("2.0.0", CONCEPT, orcid=False), README_LINKED)
        self.commit("orcid in the other file")
        self.assertEqual(self.run_script(), 3)
        self.assertIn(f"CITATION.cff: the ORCID iD {ORCID}, which .zenodo.json has", self.row("This repository"))

    def test_a_longer_doi_or_one_that_is_not_a_link_is_not_the_all_versions_doi(self):
        for text in (f"https://doi.org/{CONCEPT}1", f"https://doi.org/{CONCEPT}.2", f"the DOI {CONCEPT}, unlinked",
                     f"doi.org/{CONCEPT} with no scheme", f"[DOI](doi.org/{CONCEPT})"):
            (self.root / "README.md").write_text(README_BARE + f"\n[{PID}]({ENTRY}) {text}\n", encoding="utf-8")
            self.commit("readme")
            self.assertEqual(self.run_script(), 3, text)
            self.assertIn(f"README.md: a link to https://doi.org/{CONCEPT}", self.row("This repository"), text)
        for text in (f"(https://doi.org/{CONCEPT}).", f"https://DOI.org/{CONCEPT.upper()}, all versions",
                     f"http://dx.doi.org/{CONCEPT}", f"[![DOI](https://zenodo.org/badge/DOI/{CONCEPT}.svg)](https://doi.org/{CONCEPT})"):
            (self.root / "README.md").write_text(README_BARE + f"\n[{PID}]({ENTRY}) {text}\n", encoding="utf-8")
            self.commit("readme")
            self.assertEqual(self.run_script(), 0, text)

    def test_a_branch_with_no_upstream_is_not_checked_and_never_done(self):
        self.git("branch", "--unset-upstream")
        self.assertEqual(self.run_script(), 3)
        self.assertIn("NOT CHECKED", self.row("This repository"))
        self.assertIn("no upstream", self.row("This repository"))

    def test_files_outside_git_are_not_checked_and_never_done(self):
        shutil.rmtree(self.root / ".git")
        self.assertEqual(self.run_script(), 3)
        self.assertIn("NOT CHECKED", self.row("This repository"))
        self.assertIn("could not be read from Git", self.row("This repository"))

    def test_an_entry_address_with_no_scheme_in_the_readme_is_not_a_link(self):
        for text in (f"palomar-registry.org/entry.html?id={PID}", f"[{PID}](palomar-registry.org/entry.html?id={PID})"):
            (self.root / "README.md").write_text(README_BARE + f"\n{text} and https://doi.org/{CONCEPT}\n", encoding="utf-8")
            self.commit("readme")
            self.assertEqual(self.run_script(), 3, text)
            self.assertIn(f"README.md: a link to {ENTRY}", self.row("This repository"), text)
        (self.root / "README.md").write_text(README_BARE + f"\n{ENTRY}&version=2 and https://doi.org/{CONCEPT}\n", encoding="utf-8")
        self.commit("readme")
        self.assertEqual(self.run_script(), 0)

    def test_the_entry_in_zenodo_json_under_another_address_is_said_as_that(self):
        data = zenodo_file("2.0.0", entry=True)
        data["related_identifiers"][-1]["identifier"] = ENTRY.replace("https://", "http://")
        self.files(data, cff_file("2.0.0", CONCEPT), README_LINKED)
        self.commit("address")
        self.assertEqual(self.run_script(), 3)
        self.assertIn(f".zenodo.json: the Palomar entry's identifier as {ENTRY}, which is written another way", self.row("This repository"))
        self.assertNotIn("the relation isDocumentedBy", self.row("This repository"))

    def test_with_two_authors_the_line_says_whose_work_lacks_the_entry(self):
        data = zenodo_file("2.0.0", entry=True)
        data["creators"].append({"name": "Second, Author", "orcid": PAPER_ORCID})
        cff = cff_file("2.0.0", CONCEPT).replace("references:", f'  - family-names: "Second"\n    orcid: "https://orcid.org/{PAPER_ORCID}"\nreferences:', 1)
        self.files(data, cff, README_LINKED)
        self.commit("two authors")
        both = record("2.0.0", DOI_V2, entry=True)
        both["metadata"]["creators"].append({"name": "Second, Author", "orcid": PAPER_ORCID})
        self.zenodo = hits(both)
        full, bare = works(CONCEPT), works(CONCEPT, entry=False)
        self.fetch = lambda url: (bare if PAPER_ORCID in url else full) if "orcid.org" in url else self.zenodo
        self.assertEqual(self.run_script(), 0)
        self.assertIn(f"The work at https://orcid.org/{PAPER_ORCID} does not show the Palomar entry", self.row("ORCID"))
        self.assertNotIn(f"https://orcid.org/{ORCID}", self.row("ORCID"))

    def test_another_work_that_lists_the_doi_is_not_this_work(self):
        for relationship in ("part-of", "version-of", ""):
            self.orcid = works(CONCEPT, relationship=relationship)
            self.assertEqual(self.run_script(), 3, relationship)
            self.assertIn("TO DO", self.row("ORCID"), relationship)

    def test_a_work_without_the_palomar_entry_is_done_and_the_line_says_so(self):
        self.orcid = works(CONCEPT, entry=False)
        self.assertEqual(self.run_script(), 0)
        self.assertIn("NOTHING TO DO", self.row("ORCID"))
        self.assertIn("does not show the Palomar entry", self.row("ORCID"))
        self.orcid = works(CONCEPT)
        self.run_script()
        self.assertNotIn("does not show the Palomar entry", self.row("ORCID"))

    def test_the_entry_in_zenodo_json_with_another_relation_is_not_done(self):
        data = zenodo_file("2.0.0", entry=True)
        data["related_identifiers"][-1]["relation"] = "isSupplementTo"
        self.files(data, cff_file("2.0.0", CONCEPT), README_LINKED)
        self.commit("relation")
        self.assertEqual(self.run_script(), 3)
        self.assertIn(".zenodo.json: the relation isDocumentedBy", self.row("This repository"))
        self.run_script("--write")
        self.assertIn("Wrote nothing", self.out)

    def test_a_title_that_only_citation_cff_has_wrong_is_named(self):
        self.files(zenodo_file("2.0.0", entry=True), cff_file("2.0.0", CONCEPT, title="An older title"), README_LINKED)
        self.commit("title")
        self.assertEqual(self.run_script(), 3)
        self.assertIn("the record's title is not the one in CITATION.cff.", self.row("This repository"))

    def test_a_version_named_beside_the_entry_in_the_readme_is_noted(self):
        for label in (f"[{PID} v1]({ENTRY})", f"{ENTRY} ({PID}, version 1)"):
            (self.root / "README.md").write_text(README_LINKED + f"\n{label}\n", encoding="utf-8")
            self.commit("label")
            self.assertEqual(self.run_script(), 0, label)
            self.assertIn("Note: README.md names version 1 of the entry.", self.out, label)
        (self.root / "README.md").write_text(README_LINKED, encoding="utf-8")
        self.commit("no label")
        self.run_script()
        self.assertNotIn("Note:", self.out)

    def test_orcid_without_the_work_is_to_do_and_says_what_it_cannot_see(self):
        self.orcid = works(DOI_V1)
        self.assertEqual(self.run_script(), 3)
        self.assertIn("TO DO", self.row("ORCID"))
        self.assertIn("not public is not seen", self.row("ORCID"))

    def test_what_cannot_be_reached_is_not_checked_and_never_done(self):
        self.orcid = urllib.error.HTTPError("https://pub.orcid.org", 503, "down", {}, io.BytesIO(b""))
        self.assertEqual(self.run_script(), 3)
        self.assertIn("NOT CHECKED", self.row("ORCID"))
        self.assertIn("HTTP 503", self.row("ORCID"))
        self.zenodo = urllib.error.URLError("no route to host")
        self.assertEqual(self.run_script(), 3)
        for name in ("Zenodo record", "This repository", "ORCID"):
            self.assertIn("NOT CHECKED", self.row(name))
        self.assertNotIn("Nothing is left", self.out)

    def test_offline_asks_no_one(self):
        self.assertEqual(self.run_script("--offline"), 3)
        self.assertEqual(self.asked, [])
        self.assertIn("NOT CHECKED", self.row("ORCID"))

    def test_an_id_that_is_not_the_files_own_is_refused_before_anything_is_written(self):
        self.assertEqual(self.run_script("--palomar-id", OTHER_PID, "--write"), 1)
        self.assertIn("name another entry", self.err)
        self.assertEqual(self.git("status", "--porcelain").strip(), "")

    def test_a_tag_other_than_the_files_version_looks_at_that_release(self):
        self.assertEqual(self.run_script("--tag", "v1.0.0"), 0)
        self.assertIn("After the release of v1.0.0", self.out)
        self.assertIn(f"DOI of this version: {DOI_V1}", self.out)


class Parts(unittest.TestCase):
    def test_the_template_itself_has_no_release_to_look_at(self):
        root = pathlib.Path(tempfile.mkdtemp(prefix="after-release-test."))
        self.addCleanup(shutil.rmtree, root, True)
        (root / ".zenodo.json").write_text(json.dumps({"title": "TEMPLATE: the title", "version": "1.0.0"}), encoding="utf-8")
        (root / "CITATION.cff").write_text("title: x\n", encoding="utf-8")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(after.main([], root=root, fetch=lambda url: self.fail("asked")), 1)
        self.assertIn("no release to look at", err.getvalue())

    def test_a_record_is_matched_on_version_and_then_on_doi_or_title(self):
        both = hits(record("2.0.0", DOI_V2), record("1.0.0", DOI_V1))
        self.assertEqual(after.record_of(both, "1.0.0", title=TITLE)["doi"], DOI_V1)
        self.assertEqual(after.record_of(both, "2.0.0", concept_doi=CONCEPT)["doi"], DOI_V2)
        self.assertIsNone(after.record_of(both, "3.0.0", title=TITLE))
        self.assertIsNone(after.record_of(both, "1.0.0", title="Another title"))
        self.assertIsNone(after.record_of(both, "1.0.0", concept_doi="10.5072/zenodo.999"))
        # One record, not a search: taken on its version alone, whatever its title now is.
        self.assertEqual(after.record_of(record(title="Changed"), "1.0.0", title=TITLE)["doi"], DOI_V1)
        self.assertIsNone(after.record_of(record(), "2.0.0", title=TITLE))
        self.assertEqual(after.record_of(hits(record("v1.0.0")), "1.0.0", title=TITLE)["doi"], DOI_V1)
        bad = record(); bad["conceptdoi"] = "not a doi"
        self.assertIsNone(after.record_of(hits(bad), "1.0.0", title=TITLE))

    def test_a_title_with_quotes_is_escaped_in_the_search(self):
        asked = []
        after.find_record('A "quoted" \\ title', "1.0.0", fetch=lambda url: asked.append(url) or hits())
        self.assertIn('metadata.title:"A \\"quoted\\" \\\\ title"', urllib.parse.unquote_plus(asked[0]))

    def test_orcid_works_are_read_at_both_levels_and_by_doi_only(self):
        self.assertTrue(after.orcid_lists(works(CONCEPT), CONCEPT))
        self.assertTrue(after.orcid_lists(works(CONCEPT, in_summary=True), CONCEPT))
        self.assertTrue(after.orcid_lists(works(CONCEPT.upper()), CONCEPT))
        self.assertTrue(after.orcid_lists(works(f"https://doi.org/{CONCEPT}"), CONCEPT))
        self.assertTrue(after.orcid_lists(works(f"http://dx.doi.org/{CONCEPT}"), CONCEPT))
        self.assertFalse(after.orcid_lists(works(f"https://doi.org/{DOI_V1}"), CONCEPT))
        self.assertFalse(after.orcid_lists(works(DOI_V1), CONCEPT))
        self.assertFalse(after.orcid_lists({}, CONCEPT))
        self.assertFalse(after.orcid_lists({"group": "x"}, CONCEPT))
        uri = {"group": [{"external-ids": {"external-id": [{"external-id-type": "uri", "external-id-value": CONCEPT}]}}]}
        self.assertFalse(after.orcid_lists(uri, CONCEPT))

    def test_the_authors_orcids_are_read_from_both_files_and_not_from_a_reference(self):
        self.assertEqual(after.cff_orcids(cff_file()), [ORCID])
        self.assertEqual(after.cff_orcids(cff_file(orcid=False)), [])
        flush = f"authors:\n- family-names: A\n  orcid: https://orcid.org/{ORCID}\ntitle: x\n"
        self.assertEqual(after.cff_orcids(flush), [ORCID])
        self.assertEqual(after.cff_orcids(f'authors:\n  - orcid: "https://orcid.org/{ORCID}"  # the owner\n'), [ORCID])
        self.assertEqual(after.author_orcids(zenodo_file(orcid=False), cff_file()), [ORCID])
        self.assertEqual(after.author_orcids(zenodo_file(), cff_file()), [ORCID])
        self.assertEqual(after.author_orcids(zenodo_file(), cff_file(orcid=False)), [ORCID])

    def test_the_doi_line_replaces_an_earlier_one_or_goes_before_the_authors(self):
        self.assertIn(f"doi: {CONCEPT}\nauthors:", after.with_doi_line(cff_file(), CONCEPT))
        replaced = after.with_doi_line(cff_file(doi=DOI_V1), CONCEPT)
        self.assertEqual(replaced.count("doi:"), 1)
        self.assertIn(f"doi: {CONCEPT}", replaced)
        self.assertTrue(after.with_doi_line("title: x\n", CONCEPT).endswith(f"doi: {CONCEPT}\n"))

    def test_the_readme_lines_offered_are_the_ones_the_check_calls_missing(self):
        both = after.readme_lines(README_BARE, PID, CONCEPT)
        self.assertEqual(len(both), 2)
        no_scheme = README_BARE + f"palomar-registry.org/entry.html?id={PID} and doi.org/{CONCEPT}\n"
        self.assertEqual(after.readme_lines(no_scheme, PID, CONCEPT), both)
        self.assertEqual(after.readme_lines(README_LINKED, PID, CONCEPT), [])

    def test_an_entry_is_recognised_only_by_its_whole_id(self):
        self.assertEqual(after.ids_named(f"see {ENTRY} and {ENTRY} again"), [PID])
        self.assertEqual(after.ids_named(f"{ENTRY}9"), [])
        self.assertEqual(after.ids_named(f"the ID {PID} without its address"), [])


class ReleaseScript(unittest.TestCase):
    """`release.sh` from its checks to its last line, with stand-ins for gh, curl and sleep."""

    def setUp(self):
        self.root = pathlib.Path(tempfile.mkdtemp(prefix="release-end-test."))
        self.addCleanup(shutil.rmtree, self.root, True)
        (self.root / "scripts").mkdir()
        for name in ("release.sh", "after-release.py", "validate-zenodo.py", "author-contact.py"):
            shutil.copy(ROOT / "scripts" / name, self.root / "scripts" / name)
        (self.root / ".zenodo.json").write_text(json.dumps(zenodo_file(orcid=False), indent=2) + "\n", encoding="utf-8")
        (self.root / "CITATION.cff").write_text(cff_file(orcid=False), encoding="utf-8")
        (self.root / "README.md").write_text(README_BARE, encoding="utf-8")
        (self.root / "formalization.yaml").write_text("schema: made-up\n", encoding="utf-8")
        run = lambda *a: subprocess.run(["git", "-C", str(self.root), *a], check=True, capture_output=True, text=True, env=ENV).stdout
        run("init", "-q", "-b", "main"); run("add", "-A"); run("commit", "-q", "-m", "A")
        self.sha = run("rev-parse", "HEAD").strip()
        self.bin = self.root.parent / (self.root.name + ".bin")
        self.bin.mkdir()
        self.addCleanup(shutil.rmtree, self.bin, True)
        self.canned = self.bin / "zenodo.json"
        self.canned.write_text(json.dumps(hits(record(orcid=False))), encoding="utf-8")
        self.stand_in("gh", (
            f'echo "$*" >> "{self.bin / "gh-calls"}"\n'
            'case "$*" in\n'
            '  *check-runs*) echo true ;;\n'
            '  *hooks*) echo \'[{"active": true, "config": {"url": "https://zenodo.org/api/hooks/made-up"}}]\' ;;\n'
            '  *"release create"*) echo "https://example.invalid/release" ;;\n'
            '  *) echo "unexpected gh call: $*" >&2; exit 1 ;;\n'
            'esac\n'
        ))
        self.stand_in("curl", f'while [ $# -gt 0 ]; do if [ "$1" = "-o" ]; then cp "{self.canned}" "$2"; fi; shift; done\n')
        self.stand_in("sleep", "exit 0\n")
        # Palomar's answer: a stand-in for the monitor, which writes down how it was asked and
        # exits as $MONITOR_EXIT says (0, the entry names the commit, when it is not set).
        self.asked = self.bin / "monitor-args"
        (self.root / "scripts" / "palomar-monitor.py").write_text(
            "import os, sys\n"
            f"open({str(self.asked)!r}, 'a').write(' '.join(sys.argv[1:]) + '\\n')\n"
            "sys.exit(int(os.environ.get('MONITOR_EXIT', '0')))\n",
            encoding="utf-8",
        )

    def stand_in(self, name, body):
        path = self.bin / name
        path.write_text("#!/bin/sh\n" + body, encoding="utf-8")
        path.chmod(path.stat().st_mode | stat.S_IXUSR)

    def release(self, *extra, monitor_exit=0, palomar_id=PID, repo="someone/a-paper", tag="v1.0.0", confirm=True):
        ident = ["--palomar-id", palomar_id] if palomar_id else []
        return self.run_release(repo, tag, self.sha, *ident, *extra, *(["--confirm", tag] if confirm else []),
                                monitor_exit=monitor_exit)

    def run_release(self, *args, monitor_exit=0):
        env = {**ENV, "PATH": f"{self.bin}{os.pathsep}{ENV['PATH']}", "MONITOR_EXIT": str(monitor_exit)}
        done = subprocess.run(
            ["bash", str(self.root / "scripts" / "release.sh"), *args],
            capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL,
        )
        return done.returncode, done.stdout + done.stderr

    def gh_calls(self):
        log = self.bin / "gh-calls"
        return log.read_text(encoding="utf-8") if log.exists() else ""

    def test_it_asks_palomar_about_the_entry_and_the_commit_first(self):
        code, out = self.release("--entry-version", "2")
        self.assertEqual(code, 0, out)
        self.assertEqual(
            self.asked.read_text(encoding="utf-8").split(),
            ["--registered", PID, "--version", "2", "--expect-repo", "someone/a-paper", "--expect-commit", self.sha],
        )
        self.assertIn("PASS: the public entry names this repository and commit.", out)
        self.assertLess(out.index("PASS: the public entry"), out.index("Validating .zenodo.json"))

    def test_an_entry_that_names_another_commit_stops_it_before_anything_is_made(self):
        for flags in ((), ("--entry-not-public",)):
            code, out = self.release(*flags, monitor_exit=4)
            self.assertEqual(code, 1, out)
            self.assertIn("does not name someone/a-paper", out)
            self.assertIn("Nothing was created", out)
            self.assertNotIn("Validating .zenodo.json", out)
            self.assertNotIn("release create", self.gh_calls())

    def test_an_entry_not_yet_public_stops_it_and_says_what_the_owner_is_asked(self):
        code, out = self.release(monitor_exit=3)
        self.assertEqual(code, 3, out)
        self.assertIn("is not public yet", out)
        self.assertIn(f"{self.sha} A", out)
        self.assertIn("--entry-not-public", out)
        self.assertNotIn("Validating .zenodo.json", out)
        self.assertNotIn("release create", self.gh_calls())

    def test_on_the_owners_word_it_goes_on_and_says_the_entry_was_not_checked(self):
        code, out = self.release("--entry-not-public", monitor_exit=3)
        self.assertEqual(code, 0, out)
        self.assertIn("NOT CHECKED: " + PID + " v1 is not public yet", out)
        self.assertIn("release create", self.gh_calls())

    def test_when_palomar_cannot_be_asked_nothing_is_made(self):
        for status, said in ((1, "Palomar could not be asked"), (2, "copy scripts/palomar-monitor.py")):
            code, out = self.release("--entry-not-public", monitor_exit=status)
            self.assertEqual(code, 1, out)
            self.assertIn(said, out)
            self.assertNotIn("release create", self.gh_calls())

    def test_the_palomar_id_is_required_and_checked_for_form(self):
        for ident, said in (("", "--palomar-id is required"), ("PALOMAR-1", "must look like PALOMAR-")):
            code, out = self.release(palomar_id=ident)
            self.assertEqual(code, 2, out)
            self.assertIn(said, out)
        for version in ("0", "two"):
            code, out = self.release("--entry-version", version)
            self.assertEqual(code, 2, out)
            self.assertIn("--entry-version must be a whole number", out)
        code, out = self.release("--palomar-id", "", palomar_id="")
        self.assertEqual(code, 2, out)
        self.assertIn("--palomar-id needs a value", out)
        code, out = self.run_release("someone/a-paper", "v1.0.0", self.sha, "--palomar-id", PID, "--entry-version")
        self.assertEqual(code, 2, out)
        self.assertIn("--entry-version needs a value", out)
        self.assertFalse(self.asked.exists())

    def test_a_malformed_repository_tag_or_commit_is_refused_before_palomar_is_asked(self):
        for repo in ("", " someone/a-paper", "-foo", "someone", "someone/a/paper", "someone/..", "someone/a..b"):
            code, out = self.release(repo=repo)
            self.assertEqual(code, 2, (repo, out))
            self.assertIn("the repository must look like OWNER/NAME", out)
        code, out = self.release(tag="1.0.0")
        self.assertEqual(code, 2, out)
        code, out = self.run_release("someone/a-paper", "v1.0.0", self.sha[:12], "--palomar-id", PID)
        self.assertEqual(code, 2, out)
        self.assertFalse(self.asked.exists())

    def test_it_ends_with_what_is_left_looked_up(self):
        code, out = self.release()
        self.assertEqual(code, 0, out)
        self.assertIn(f"All-versions DOI:    {CONCEPT}", out)
        self.assertIn("After the release of v1.0.0", out)
        # release.sh hands on the Palomar ID it checked, so after a first release, when the files
        # cannot name the entry yet, the record is still checked for it.
        self.assertRegex(out, r"Zenodo record\s+TO DO\s+add the related identifier " + re.escape(ENTRY))
        self.assertRegex(out, r"This repository\s+TO DO\s+missing: CITATION\.cff")
        self.assertRegex(out, r"ORCID\s+NOTHING TO DO\s+no ORCID iD is on file")
        self.assertNotIn("could not be looked up", out)
        self.assertTrue(out.rstrip().endswith("close the run (Stage 6, steps 4 and 5)."), out)

    def test_without_the_check_it_prints_the_whole_list(self):
        (self.root / "scripts" / "after-release.py").unlink()
        code, out = self.release()
        self.assertEqual(code, 0, out)
        self.assertIn("What is left could not be looked up. In full", out)
        self.assertIn(f"doi: {CONCEPT}", out)
        self.assertIn("3. ORCID (owner)", out)


if __name__ == "__main__":
    unittest.main()
