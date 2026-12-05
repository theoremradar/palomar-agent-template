#!/usr/bin/env python3
"""Say what is left after a release, by looking, and write the part that is this repository's.

After `scripts/release.sh` has made a release and Zenodo has archived it, three things can be
left (docs/PROTOCOL.md, Stage 6, step 3): the Palomar entry in the Zenodo record, the links in
this repository's files, and the work in the owner's ORCID record. Which of them are left depends
on the release. After a first release all three usually are; after a later one usually none is,
because the files already carry the links. This script reads what is public and what is here, and
says for each of the three whether anything is left and why.

Usage:
  scripts/after-release.py [--tag vX.Y.Z] [--palomar-id PALOMAR-YYYY-MM-DD-NNNNNN] [--write]
                           [--record-file FILE] [--offline]

  --tag          the release to look at; without it, the version in .zenodo.json
  --palomar-id   the registered entry; without it, the one the files here already name
  --write        add the all-versions DOI to CITATION.cff and the Palomar entry to .zenodo.json,
                 where they are missing. It commits nothing and pushes nothing.
  --record-file  Zenodo's answer as release.sh saved it, in place of asking Zenodo again
  --offline      ask no outside service; what cannot be read is reported as not checked

It reads, at most: Zenodo's public search (by the all-versions DOI or the archive title), and the
public ORCID record of each author whose ORCID iD is in .zenodo.json or CITATION.cff. It sends no token and signs in nowhere. It edits no
record: the Zenodo record and the ORCID record are the owner's to change.

Exit codes:
  0  nothing is left
  3  something is left, or something could not be checked: the lines above say what
  1  error
"""
from __future__ import annotations

import argparse
import http.client
import json
import pathlib
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

USER_AGENT = "palomar-agent-template/1.0"
ZENODO_SEARCH = "https://zenodo.org/api/records"
ORCID_PUBLIC = "https://pub.orcid.org/v3.0"
ENTRY_BASE = "https://palomar-registry.org/entry.html?id="

PALOMAR_ID_RE = re.compile(r"^PALOMAR-\d{4}-\d{2}-\d{2}-\d{6}$")
PALOMAR_ID_IN_TEXT_RE = re.compile(r"palomar-registry\.org/entry\.html\?id=(PALOMAR-\d{4}-\d{2}-\d{2}-\d{6})(?![0-9])")
ORCID_RE = re.compile(r"^\d{4}-\d{4}-\d{4}-\d{3}[\dX]$")
DOI_RE = re.compile(r"^10\.\d{4,9}/[A-Za-z0-9._/-]+$")
TAG_RE = re.compile(r"^v?(\d+\.\d+\.\d+)$")

NOTHING = "nothing to do"
TO_DO = "to do"
UNCHECKED = "not checked"

NETWORK_ERRORS = (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError, json.JSONDecodeError)


def entry_address(palomar_id: str) -> str:
    return ENTRY_BASE + palomar_id


def fetch_json(url: str) -> dict:
    request = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


# --- What the files here say -------------------------------------------------------------------


def cff_top_level(text: str) -> dict:
    """The top-level scalar fields of CITATION.cff: enough for `doi`, `version` and a `title` on one
    line. A title in a folded block, or with escaped quotes, reads as another title, which errs
    towards TO DO."""
    out = {}
    for line in text.splitlines():
        if not line or line.startswith((" ", "\t", "#", "-")) or ":" not in line:
            continue
        key, value = line.split(":", 1)
        out[key.strip()] = value.strip().strip('"').strip("'")
    return out


def ids_named(text: str) -> list[str]:
    """Every Palomar ID whose entry address appears in the text, in order, each once."""
    seen = []
    for found in PALOMAR_ID_IN_TEXT_RE.findall(text):
        if found not in seen:
            seen.append(found)
    return seen


def zenodo_entry_ids(zdata: dict) -> list[str]:
    related = zdata.get("related_identifiers")
    text = "\n".join(str(r.get("identifier", "")) for r in related if isinstance(r, dict)) if isinstance(related, list) else ""
    return ids_named(text)


def zenodo_orcids(zdata: dict) -> list[str]:
    creators = zdata.get("creators")
    if not isinstance(creators, list):
        return []
    return [c["orcid"] for c in creators if isinstance(c, dict) and isinstance(c.get("orcid"), str) and ORCID_RE.match(c["orcid"])]


def cff_orcids(cff_text: str) -> list[str]:
    """The ORCID iDs of the authors in CITATION.cff: those under the top-level `authors:`, and not
    the ones a reference gives for the paper's own authors."""
    found, inside = [], False
    for line in cff_text.splitlines():
        if re.match(r"^authors\s*:", line):
            inside = True
        elif line and not line.startswith((" ", "\t", "-", "#")):
            inside = False
        elif inside:
            match = re.match(r"^[\s-]*orcid\s*:\s*[\"']?(?:https?://orcid\.org/)?(\d{4}-\d{4}-\d{4}-\d{3}[\dX])[\"']?\s*(?:#.*)?$", line)
            if match and match.group(1) not in found:
                found.append(match.group(1))
    return found


def author_orcids(zdata: dict, cff_text: str) -> list[str]:
    """Every ORCID iD either file gives for an author. An iD that is only in CITATION.cff is not in
    the record Zenodo built, so reading .zenodo.json alone would call the author one with none."""
    both = zenodo_orcids(zdata)
    return both + [o for o in cff_orcids(cff_text) if o not in both]


def names_doi(text: str, doi: str) -> bool:
    """Does the text link this DOI, and not a longer one that begins with it? The whole address
    has to be there, scheme included: `doi.org/…` alone is plain text on a rendered page, and a
    relative link inside brackets. A full stop or a bracket may follow, a further digit or letter
    may not."""
    return re.search(r"https?://(?:dx\.)?doi\.org/" + re.escape(doi) + r"(?![A-Za-z0-9]|[._/-][A-Za-z0-9])", text, re.IGNORECASE) is not None


def names_entry(text: str, palomar_id: str) -> bool:
    """Does the text link the entry's address, scheme included?"""
    return re.search(r"https?://(?:www\.)?palomar-registry\.org/entry\.html\?id=" + re.escape(palomar_id) + r"(?![0-9])", text) is not None


def entry_as_written(zdata: dict, palomar_id: str) -> bool:
    """Is the entry in .zenodo.json under exactly the address the record should carry?"""
    related = zdata.get("related_identifiers")
    return isinstance(related, list) and any(
        isinstance(r, dict) and str(r.get("identifier", "")).strip() == entry_address(palomar_id) for r in related)


def entry_relation_ok(zdata: dict, palomar_id: str) -> bool:
    """Is the Palomar entry in .zenodo.json there with the relation the record should carry?"""
    related = zdata.get("related_identifiers")
    address = entry_address(palomar_id)
    return isinstance(related, list) and any(
        isinstance(r, dict) and str(r.get("identifier", "")).strip() == address and str(r.get("relation", "")).lower() == "isdocumentedby"
        for r in related)


def palomar_id_here(zdata: dict, readme: str) -> tuple[str, str]:
    """The entry the files name, and a note when they do not name exactly one."""
    named = zenodo_entry_ids(zdata) or ids_named(readme)
    if len(named) == 1:
        return named[0], ""
    if not named:
        return "", "the files here name no Palomar entry yet"
    return "", "the files here name more than one Palomar entry"


# --- What Zenodo says --------------------------------------------------------------------------


def same_doi(a: str, b: str) -> bool:
    return bool(a) and a.strip().lower() == b.strip().lower()


def records_in(answer: dict) -> tuple[list[dict], bool]:
    """The records in Zenodo's answer, and whether it was a search (a list of hits) or one record."""
    hits = answer.get("hits", {}).get("hits") if isinstance(answer.get("hits"), dict) else None
    found = hits if isinstance(hits, list) else [answer]
    return [h for h in found if isinstance(h, dict) and isinstance(h.get("metadata"), dict)], isinstance(hits, list)


def record_of(answer: dict, version: str, title: str = "", concept_doi: str = "") -> dict | None:
    """The record of this release in Zenodo's answer. The version always has to match. Beyond
    that: the all-versions DOI where one is given; else the title, in a search's answer. A single
    record is taken on its version alone, since whoever fetched it chose it."""
    records, searched = records_in(answer)
    for hit in records:
        meta = hit["metadata"]
        found = TAG_RE.match(str(meta.get("version", "")).strip())
        doi, concept = str(hit.get("doi", "")), str(hit.get("conceptdoi", ""))
        if not found or found.group(1) != version or not DOI_RE.match(doi) or not DOI_RE.match(concept):
            continue
        if concept_doi:
            if same_doi(concept, concept_doi):
                return hit
        elif not searched or meta.get("title") == title:
            return hit
    return None


def search(query: str, fetch) -> dict:
    return fetch(ZENODO_SEARCH + "?" + urllib.parse.urlencode({"q": query, "all_versions": "true", "sort": "mostrecent", "size": "25"}))


def find_record(title: str, version: str, concept_doi: str = "", fetch=fetch_json) -> dict | None:
    """Ask Zenodo for the record: by the all-versions DOI where the files have one, which still
    finds a record whose title the owner changed by hand; else by the archive title."""
    if concept_doi and DOI_RE.match(concept_doi):
        record = record_of(search(f'conceptdoi:"{concept_doi}"', fetch), version, concept_doi=concept_doi)
        if record is not None:
            return record
    quoted = title.replace("\\", "\\\\").replace('"', '\\"')
    return record_of(search(f'metadata.title:"{quoted}"', fetch), version, title=title)


def check_record(record: dict, palomar_id: str, orcids: list[str]) -> tuple[str, str]:
    meta = record.get("metadata") if isinstance(record.get("metadata"), dict) else {}
    related = meta.get("related_identifiers") if isinstance(meta.get("related_identifiers"), list) else []
    creators = meta.get("creators") if isinstance(meta.get("creators"), list) else []
    missing = []
    if not palomar_id:
        return UNCHECKED, "the Palomar ID is not known here: run this again with --palomar-id"
    address = entry_address(palomar_id)
    entry = [r for r in related if isinstance(r, dict) and str(r.get("identifier", "")).strip() == address]
    if not entry:
        missing.append(f"add the related identifier {address} (relation: Is documented by; scheme: URL)")
    elif not any(str(r.get("relation", "")).lower() == "isdocumentedby" for r in entry):
        missing.append("the Palomar entry is there, with a relation other than Is documented by")
    in_record = {str(c.get("orcid", "")) for c in creators if isinstance(c, dict)}
    for orcid in orcids:
        if orcid not in in_record:
            missing.append(f"add the author's ORCID iD {orcid}")
    if missing:
        return TO_DO, "; ".join(missing) + ". An edit of the record, not a new version"
    return NOTHING, "it names the Palomar entry" + (" and the ORCID iD of each author" if orcids else "; no ORCID iD is on file for an author")


# --- This repository's files -------------------------------------------------------------------


def files_missing(cff_text: str, zdata: dict, readme: str, palomar_id: str, concept_doi: str) -> list[str]:
    """What commit B would add and the files do not have yet."""
    missing = []
    if not same_doi(cff_top_level(cff_text).get("doi", ""), concept_doi):
        missing.append(f"CITATION.cff: the top-level line `doi: {concept_doi}`")
    if palomar_id:
        if palomar_id not in zenodo_entry_ids(zdata):
            missing.append(".zenodo.json: the Palomar entry under related_identifiers")
        elif not entry_as_written(zdata, palomar_id):
            missing.append(f".zenodo.json: the Palomar entry's identifier as {entry_address(palomar_id)}, which is written another way there")
        elif not entry_relation_ok(zdata, palomar_id):
            missing.append(".zenodo.json: the relation isDocumentedBy on the Palomar entry, which has another")
        if not names_entry(readme, palomar_id):
            missing.append(f"README.md: a link to {entry_address(palomar_id)}")
    if not names_doi(readme, concept_doi):
        missing.append(f"README.md: a link to https://doi.org/{concept_doi}")
    in_zenodo, in_cff = zenodo_orcids(zdata), cff_orcids(cff_text)
    for orcid in in_cff:
        if orcid not in in_zenodo:
            missing.append(f".zenodo.json: the ORCID iD {orcid}, which CITATION.cff has for an author (the next release's record is built from .zenodo.json)")
    for orcid in in_zenodo:
        if orcid not in in_cff:
            missing.append(f"CITATION.cff: the ORCID iD {orcid}, which .zenodo.json has for an author")
    return missing


def git(root: pathlib.Path, *args: str) -> str | None:
    try:
        done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=False)
    except OSError:
        return None
    return done.stdout if done.returncode == 0 else None


FILES = ("README.md", "CITATION.cff", ".zenodo.json")


def check_files(root: pathlib.Path, cff_text: str, zdata: dict, readme: str, palomar_id: str, record: dict | None) -> tuple[str, str]:
    if record is None:
        return UNCHECKED, "the all-versions DOI is not known: Zenodo's record was not read"
    concept_doi = record["conceptdoi"]
    missing = files_missing(cff_text, zdata, readme, palomar_id, concept_doi)
    titles = ((".zenodo.json", zdata.get("title")), ("CITATION.cff", cff_top_level(cff_text).get("title")))
    off = [name for name, title in titles if title != record["metadata"].get("title")]
    title_reason = (
        f"the record's title is not the one in {' or '.join(off)}. If the owner changed it in the record, "
        ".zenodo.json and CITATION.cff take the record's title, so that the next release does not bring the old one back"
    )
    # Both are said at once: an agent that adds the links should not learn of the title on the next run.
    if missing:
        return TO_DO, "missing: " + "; ".join(missing) + (f". Also, {title_reason}" if off else "")
    if off:
        return TO_DO, title_reason
    if not palomar_id:
        return UNCHECKED, "the DOI is in place; the Palomar ID is not known here: run this again with --palomar-id"
    changed = git(root, "status", "--porcelain", "--", *FILES)
    if changed is None:
        return UNCHECKED, "the links are in the files; whether they are committed and pushed could not be read from Git"
    if changed.strip():
        return TO_DO, "the links are written and not committed"
    ahead = git(root, "rev-list", "--count", "@{upstream}..HEAD", "--", *FILES)
    if ahead is None:
        return UNCHECKED, "the links are committed; this branch has no upstream, so whether they are pushed was not checked"
    if ahead.strip() not in ("", "0"):
        return TO_DO, "the links are committed and not pushed: the push waits for the owner's yes"
    return NOTHING, "the files name the Palomar entry and the all-versions DOI, committed and pushed"


def with_doi_line(cff_text: str, concept_doi: str) -> str:
    """CITATION.cff with the top-level `doi:` line set: replaced where there is one, else added
    before `authors:` (or at the end, if the file has no such line)."""
    lines = cff_text.splitlines()
    new = f"doi: {concept_doi}"
    for index, line in enumerate(lines):
        if re.match(r"^doi\s*:", line):
            lines[index] = new
            break
    else:
        at = next((i for i, line in enumerate(lines) if re.match(r"^authors\s*:", line)), len(lines))
        lines.insert(at, new)
    return "\n".join(lines) + "\n"


def with_entry(zdata: dict, palomar_id: str) -> dict:
    out = dict(zdata)
    related = list(zdata.get("related_identifiers") or [])
    related.append({
        "identifier": entry_address(palomar_id),
        "relation": "isDocumentedBy",
        "resource_type": "other",
        "scheme": "url",
    })
    out["related_identifiers"] = related
    return out


def write_files(root: pathlib.Path, palomar_id: str, concept_doi: str) -> list[str]:
    """Add what is missing to CITATION.cff and .zenodo.json. Returns what was written."""
    done = []
    cff_path, zen_path = root / "CITATION.cff", root / ".zenodo.json"
    cff_text = cff_path.read_text(encoding="utf-8")
    if not same_doi(cff_top_level(cff_text).get("doi", ""), concept_doi):
        cff_path.write_text(with_doi_line(cff_text, concept_doi), encoding="utf-8")
        done.append(f"CITATION.cff: doi: {concept_doi}")
    zen_text = zen_path.read_text(encoding="utf-8")
    zdata = json.loads(zen_text)
    if palomar_id and palomar_id not in zenodo_entry_ids(zdata):
        zen_path.write_text(json.dumps(with_entry(zdata, palomar_id), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        done.append(".zenodo.json: the Palomar entry under related_identifiers")
    return done


def readme_lines(readme: str, palomar_id: str, concept_doi: str) -> list[str]:
    """The links README.md lacks, as list items. Neither names a version, so that a later
    release leaves them right."""
    lines = []
    if palomar_id and not names_entry(readme, palomar_id):
        lines.append(f"- Palomar Registry: [{palomar_id}]({entry_address(palomar_id)})")
    if not names_doi(readme, concept_doi):
        lines.append(f"- Zenodo archive: [{concept_doi}](https://doi.org/{concept_doi}) (all versions)")
    return lines


# --- The owner's ORCID record ------------------------------------------------------------------


def orcid_work(works: dict, concept_doi: str) -> list[dict] | None:
    """The identifiers of the work whose own DOI is the all-versions DOI, in this public ORCID
    answer; None when there is no such work. "Own" is the relationship ORCID calls Self: a talk or
    a paper that lists the DOI as something it is part of, or a version of, is another work."""
    def identifiers(holder) -> list[dict]:
        ids = holder.get("external-ids") if isinstance(holder, dict) else None
        found = ids.get("external-id") if isinstance(ids, dict) else None
        return [i for i in found if isinstance(i, dict)] if isinstance(found, list) else []

    groups = works.get("group") if isinstance(works.get("group"), list) else []
    for group in groups:
        if not isinstance(group, dict):
            continue
        summaries = group.get("work-summary") if isinstance(group.get("work-summary"), list) else []
        every = [item for holder in [group, *summaries] for item in identifiers(holder)]
        for item in every:
            # ORCID keeps a DOI as it was typed, which can be its whole address.
            value = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", str(item.get("external-id-value", "")).strip(), flags=re.IGNORECASE)
            if (str(item.get("external-id-type", "")).lower() == "doi"
                    and same_doi(value, concept_doi)
                    and str(item.get("external-id-relationship", "")).lower() == "self"):
                return every
    return None


def orcid_lists(works: dict, concept_doi: str) -> bool:
    return orcid_work(works, concept_doi) is not None


def check_orcid(orcids: list[str], concept_doi: str, offline: bool, fetch=fetch_json, palomar_id: str = "") -> tuple[str, str]:
    if not orcids:
        return NOTHING, "no ORCID iD is on file for an author, in .zenodo.json or in CITATION.cff"
    if not concept_doi:
        return UNCHECKED, "the all-versions DOI is not known: Zenodo's record was not read"
    where = " and ".join(f"https://orcid.org/{o}" for o in orcids)
    if offline:
        return UNCHECKED, f"read {where} for a work with the DOI {concept_doi}"
    lacking, bare = [], []
    for orcid in orcids:
        try:
            works = fetch(f"{ORCID_PUBLIC}/{orcid}/works")
        except NETWORK_ERRORS as exc:
            reason = f"HTTP {exc.code}" if isinstance(exc, urllib.error.HTTPError) else type(exc).__name__
            return UNCHECKED, f"ORCID's public record could not be read ({reason}): read {where} for a work with the DOI {concept_doi}"
        found = orcid_work(works, concept_doi)
        if found is None:
            lacking.append(orcid)
        elif palomar_id and not any(str(i.get("external-id-value", "")).strip() == entry_address(palomar_id) for i in found):
            bare.append(orcid)
    if lacking:
        return TO_DO, (
            "no public work whose own DOI is the all-versions DOI at " + " and ".join(f"https://orcid.org/{o}" for o in lacking)
            + ": the owner adds it, once (the field values are in Stage 6). A work that is not public is not seen here"
        )
    why = "the public record lists a work with the all-versions DOI, which stays right for later releases"
    if bare:
        whose = "That work does" if len(orcids) == 1 else "The work at " + " and ".join(f"https://orcid.org/{o}" for o in bare) + (" does" if len(bare) == 1 else " do")
        why += f". {whose} not show the Palomar entry among its identifiers, which Stage 6 gives it as the second one"
    return NOTHING, why


# --- The report --------------------------------------------------------------------------------


def report(tag: str, record: dict | None, palomar_id: str, rows: list[tuple[str, str, str]], notes: list[str]) -> int:
    print(f"After the release of {tag} (docs/PROTOCOL.md, Stage 6, step 3):")
    if record is not None:
        print(f"  DOI of this version: {record['doi']}")
        print(f"  All-versions DOI:    {record['conceptdoi']}")
    print(f"  Palomar entry:       {entry_address(palomar_id) if palomar_id else 'not known here'}")
    for note in notes:
        print(f"  Note: {note}.")
    print()
    width = max(len(name) for name, _, _ in rows)
    for name, state, why in rows:
        print(f"  {name.ljust(width)}  {state.upper().ljust(len(NOTHING))}  {why}.")
    print()
    left = [name for name, state, _ in rows if state == TO_DO]
    unchecked = [name for name, state, _ in rows if state == UNCHECKED]
    if not left and not unchecked:
        print("Nothing is left of step 3. Next: the optional note to the paper's authors, then the close of the run.")
        return 0
    if left:
        print("Left: " + ", ".join(left) + ".")
    if unchecked:
        print("Not checked: " + ", ".join(unchecked) + ".")
    return 3


def main(argv: list[str] | None = None, root: pathlib.Path | None = None, fetch=fetch_json) -> int:
    parser = argparse.ArgumentParser(description="Say what is left after a release.")
    parser.add_argument("--tag", default="")
    parser.add_argument("--palomar-id", default="")
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--record-file", default="")
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args(argv)

    root = root or pathlib.Path(__file__).resolve().parents[1]
    try:
        zdata = json.loads((root / ".zenodo.json").read_text(encoding="utf-8"))
        cff_text = (root / "CITATION.cff").read_text(encoding="utf-8")
    except (OSError, json.JSONDecodeError) as exc:
        print(f"error: could not read .zenodo.json and CITATION.cff: {exc}", file=sys.stderr)
        return 1
    if not isinstance(zdata, dict):
        print("error: .zenodo.json is not an object", file=sys.stderr)
        return 1
    readme_path = root / "README.md"
    readme = readme_path.read_text(encoding="utf-8") if readme_path.is_file() else ""

    title = str(zdata.get("title", ""))
    found = TAG_RE.match((args.tag or str(zdata.get("version", ""))).strip())
    if not found or not title or title.lstrip().startswith("TEMPLATE"):
        print("error: no release to look at: give --tag vX.Y.Z, in a repository whose .zenodo.json has its title", file=sys.stderr)
        return 1
    version = found.group(1)
    tag = f"v{version}"

    notes = []
    palomar_id = args.palomar_id.strip()
    if palomar_id:
        if not PALOMAR_ID_RE.match(palomar_id):
            print(f"error: invalid Palomar ID {palomar_id!r} (expected PALOMAR-YYYY-MM-DD-NNNNNN)", file=sys.stderr)
            return 1
        named = zenodo_entry_ids(zdata) or ids_named(readme)
        if named and palomar_id not in named:
            print(f"error: the files here name another entry ({', '.join(named)}), not {palomar_id}. Nothing was written.", file=sys.stderr)
            return 1
    else:
        palomar_id, why = palomar_id_here(zdata, readme)
        if why:
            notes.append(why + ": run this again with --palomar-id")

    record = None
    record_note = ""
    try:
        if args.record_file:
            record = record_of(json.loads(pathlib.Path(args.record_file).read_text(encoding="utf-8")), version, title=title)
        elif not args.offline:
            record = find_record(title, version, cff_top_level(cff_text).get("doi", ""), fetch)
        else:
            record_note = "Zenodo was not asked (--offline)"
    except NETWORK_ERRORS as exc:
        reason = f"HTTP {exc.code}" if isinstance(exc, urllib.error.HTTPError) else type(exc).__name__
        record_note = f"Zenodo's answer could not be read ({reason})"
    if record is None and not record_note:
        record_note = f"Zenodo lists no record of version {version} under this title or this all-versions DOI yet"
    concept_doi = record["conceptdoi"] if record else ""
    orcids = author_orcids(zdata, cff_text)
    if palomar_id:
        label = re.search(re.escape(palomar_id) + r",?\s+(?:version\s+|v)(\d+)", readme)
        if label:
            notes.append(
                f"README.md names version {label.group(1)} of the entry. Check that it is the current one, "
                "or drop the number: a link that names no version stays right"
            )

    if args.write:
        if not concept_doi:
            print(f"error: nothing was written: {record_note}.", file=sys.stderr)
            return 1
        try:
            written = write_files(root, palomar_id, concept_doi)
        except (OSError, json.JSONDecodeError) as exc:
            print(f"error: could not write the files: {exc}", file=sys.stderr)
            return 1
        for line in written:
            print(f"Wrote {line}")
        if not written:
            print("Wrote nothing: CITATION.cff and .zenodo.json already hold what this script writes.")
        zdata = json.loads((root / ".zenodo.json").read_text(encoding="utf-8"))
        cff_text = (root / "CITATION.cff").read_text(encoding="utf-8")
        still = readme_lines(readme, palomar_id, concept_doi)
        if still:
            print("README.md is yours to edit. It needs these links, in whatever form the file has; as list items:")
            for line in still:
                print(f"  {line}")
        print("Nothing is committed. Run `python3 scripts/validate-zenodo.py`, show the owner the diff, and ask before pushing.")
        print()

    rows = [
        ("Zenodo record", *(check_record(record, palomar_id, orcids) if record else (UNCHECKED, record_note))),
        ("This repository", *check_files(root, cff_text, zdata, readme, palomar_id, record)),
        ("ORCID", *check_orcid(orcids, concept_doi, args.offline, fetch, palomar_id)),
    ]
    return report(tag, record, palomar_id, rows, notes)


if __name__ == "__main__":
    raise SystemExit(main())
