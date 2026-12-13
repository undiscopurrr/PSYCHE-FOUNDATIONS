#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 PSYCHE
"""Read an NVIDIA Cluster Readiness Engine (NVCRE) result bundle, apply the acceptance terms the parties
fixed before the test, and write two files: the evaluation, and an SQCD-1 evidence receipt that names it.

    python3 nvcre_sqcd1.py convert BUNDLE_DIR TERMS.json OUT_DIR --case-id C --claim-ref F1 \
        --source-identity ID --captured-at 2026-12-13T09:00:00Z --nvcre-version v0.15.0
    python3 nvcre_sqcd1.py check   BUNDLE_DIR TERMS.json OUT_DIR   (same flags)

`check` recomputes both files from the bundle and the terms and compares them byte for byte with the
ones in OUT_DIR. Standard library only. Every number written is an integer, so both files are in the
canonical JSON of SQCD-1 Annex 5 and their SHA-256 is the digest the receipt states.

Exit codes: 0 written or matched; 1 check found a difference; 2 bundle, terms or flags refused.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path, PurePosixPath

EVALUATION_FORMAT = "psyche.nvcre-evaluation/1"
TERMS_FORMAT = "psyche.nvcre-acceptance-terms/1"
EVIDENCE_TYPE = "acceptance_validation_report"
SOURCE_SYSTEM = "nvidia.cluster-readiness-engine"
INSTRUMENT = "NVIDIA Cluster Readiness Engine"
BUNDLE_FORMAT = 1                       # the only bundle layout this tool reads (NVCRE ADR-090)
MANIFEST, RESULTS, TRUNCATION = "manifest.json", "results.json", "truncation.json"
ROW_SCHEMA = "schema/component-row.schema.json"
ROW_REQUIRED = ["node", "componentID", "index", "name", "value"]
ROW_FIELDS = {"node": str, "componentID": str, "index": int, "name": str, "value": "number",
              "unit": str, "sample": int, "timestamp": str, "outcome": str}
OUTCOMES = ("met", "not-met", "incomplete")
STATISTICS = ("min", "max")
MICRO = Decimal(1_000_000)


class Refused(Exception):
    """Input this tool will not read. The message names the file and the rule."""


# ------------------------------------------------------------------ canonical JSON (SQCD-1 Annex 5)
def _no_floats(obj, where="value"):
    if isinstance(obj, bool) or obj is None or isinstance(obj, str):
        return
    if isinstance(obj, int):
        return
    if isinstance(obj, list):
        for x in obj:
            _no_floats(x, where)
        return
    if isinstance(obj, dict):
        for k, v in obj.items():
            if not isinstance(k, str):
                raise Refused(f"{where}: keys must be strings")
            _no_floats(v, where)
        return
    raise Refused(f"{where}: {type(obj).__name__} has no canonical form; every number must be an integer")


def canonical_bytes(obj) -> bytes:
    """Keys sorted by code point, compact separators, ASCII with lowercase \\uXXXX escapes, integers only."""
    _no_floats(obj)
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def digest(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def canonical_digest(obj) -> str:
    return digest(canonical_bytes(obj))


# ------------------------------------------------------------------ reading JSON strictly
def _reject_constant(name):
    raise Refused(f"JSON constant {name} is not a number")


def load_json(path: Path, label: str, decimals: bool):
    try:
        text = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise Refused(f"{label}: cannot be read as UTF-8 ({e})")
    try:
        return json.loads(text, parse_float=Decimal if decimals else _float_refused(label),
                          parse_constant=_reject_constant)
    except Refused:
        raise
    except ValueError as e:
        raise Refused(f"{label}: does not parse as JSON ({e})")


def _float_refused(label):
    def refuse(text):
        raise Refused(f"{label}: {text} is not an integer; state every quantity in integer micro-units")
    return refuse


def to_micro(value, label: str) -> int:
    """An exact decimal as an integer count of millionths. A value finer than a millionth is refused."""
    if isinstance(value, bool) or not isinstance(value, (int, Decimal)):
        raise Refused(f"{label}: {value!r} is not a number")
    scaled = Decimal(value) * MICRO
    if scaled != scaled.to_integral_value():
        raise Refused(f"{label}: {value} is finer than one millionth")
    return int(scaled)


BUSBW = re.compile(r"^([0-9]+(?:\.[0-9]+)?) GB/s$")


def busbw_micro(text, label: str):
    """NVCRE writes group bus bandwidth as '<number> GB/s'. An empty string means none was recorded."""
    if text in ("", None):
        return None
    m = BUSBW.match(str(text))
    if not m:
        raise Refused(f"{label}: bus bandwidth {text!r} is not '<number> GB/s'")
    try:
        return to_micro(Decimal(m.group(1)), label)
    except InvalidOperation:
        raise Refused(f"{label}: bus bandwidth {text!r} is not a number")


# ------------------------------------------------------------------ the bundle, verified as NVCRE says a reader must
def _safe_rel(path: str) -> bool:
    if not isinstance(path, str) or not path or "\\" in path or path.startswith("/"):
        return False
    parts = PurePosixPath(path).parts
    return all(p not in ("", ".", "..") for p in parts)


def read_bundle(root: Path):
    """Refuse a bundle with no manifest, an unknown layout, a count that disagrees, a path outside the bundle,
    a file on disk the manifest does not list, a listed file that is missing, or a digest or size that differs."""
    if not root.is_dir():
        raise Refused(f"bundle: {root} is not a directory")
    mpath = root / MANIFEST
    if not mpath.is_file() or mpath.is_symlink():
        raise Refused("bundle: no manifest.json; a bundle without its manifest is an unfinished write")
    mbytes = mpath.read_bytes()
    manifest = load_json(mpath, "manifest.json", decimals=False)
    if not isinstance(manifest, dict):
        raise Refused("manifest.json: not an object")
    if manifest.get("formatVersion") != BUNDLE_FORMAT:
        raise Refused(f"manifest.json: formatVersion {manifest.get('formatVersion')!r}; this tool reads {BUNDLE_FORMAT} only")
    files = manifest.get("files")
    if not isinstance(files, list) or manifest.get("fileCount") != len(files):
        raise Refused("manifest.json: fileCount differs from the number of files listed")
    listed = {}
    for f in files:
        if not isinstance(f, dict) or not _safe_rel(f.get("path")):
            raise Refused(f"manifest.json: path {f.get('path') if isinstance(f, dict) else f!r} is not inside the bundle")
        p = f["path"]
        if p == MANIFEST:
            raise Refused("manifest.json: lists itself")
        if p in listed:
            raise Refused(f"manifest.json: {p} listed twice")
        if not (isinstance(f.get("sha256"), str) and re.fullmatch(r"[0-9a-f]{64}", f["sha256"])
                and isinstance(f.get("bytes"), int) and not isinstance(f.get("bytes"), bool)):
            raise Refused(f"manifest.json: entry for {p} lacks a sha256 or a byte count")
        listed[p] = f
    on_disk = set()
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        for name in dirnames + filenames:
            full = Path(dirpath) / name
            if full.is_symlink():
                raise Refused(f"bundle: {full.relative_to(root).as_posix()} is a link")
        for name in filenames:
            rel = (Path(dirpath) / name).relative_to(root).as_posix()
            if rel != MANIFEST:
                on_disk.add(rel)
    extra, missing = sorted(on_disk - set(listed)), sorted(set(listed) - on_disk)
    if extra:
        raise Refused(f"bundle: {extra[0]} is on disk but not in manifest.json")
    if missing:
        raise Refused(f"bundle: {missing[0]} is in manifest.json but not on disk")
    data = {}
    for p, f in listed.items():
        b = (root / p).read_bytes()
        if len(b) != f["bytes"] or hashlib.sha256(b).hexdigest() != f["sha256"]:
            raise Refused(f"bundle: {p} differs from its manifest entry")
        data[p] = b
    for need in (RESULTS, TRUNCATION, ROW_SCHEMA):
        if need not in listed:
            raise Refused(f"bundle: {need} is missing from the layout")
    return manifest, mbytes, data


def check_row_schema(raw: bytes):
    """The row format this tool reads. A bundle whose schema states other fields is refused."""
    try:
        s = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise Refused(f"{ROW_SCHEMA}: does not parse")
    props = s.get("properties") if isinstance(s, dict) else None
    if (not isinstance(props, dict) or sorted(s.get("required", [])) != sorted(ROW_REQUIRED)
            or set(props) != set(ROW_FIELDS) or s.get("additionalProperties") is not False):
        raise Refused(f"{ROW_SCHEMA}: states a row format other than the one this tool reads")


def parse_rows(raw: bytes, label: str):
    rows = []
    for n, line in enumerate(raw.decode("utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            r = json.loads(line, parse_float=Decimal, parse_constant=_reject_constant)
        except ValueError as e:
            raise Refused(f"{label} line {n}: does not parse ({e})")
        if not isinstance(r, dict) or any(k not in r for k in ROW_REQUIRED) or set(r) - set(ROW_FIELDS):
            raise Refused(f"{label} line {n}: fields differ from the row schema")
        for k, kind in ROW_FIELDS.items():
            if k not in r:
                continue
            v = r[k]
            ok = (isinstance(v, (int, Decimal)) and not isinstance(v, bool)) if kind == "number" else \
                 (isinstance(v, int) and not isinstance(v, bool) and v >= 0) if kind is int else isinstance(v, kind)
            if not ok:
                raise Refused(f"{label} line {n}: {k} has the wrong type")
        r["value_micro"] = to_micro(r["value"], f"{label} line {n}")
        rows.append(r)
    return rows


# ------------------------------------------------------------------ terms
TERMS_KEYS = {
    "terms_format": str, "terms_id": str, "agreement_clause": str, "subject_id": str,
    "nodes": list, "gpus_per_node": int, "minimum_gpus": int, "accept_results": list,
    "required_categories": list, "component_floors": list, "group_busbw_floors": list,
    "require_final": bool, "max_truncated_rows": int, "allow_provisional": bool,
}


def read_terms(path: Path):
    t = load_json(path, "terms", decimals=False)
    if not isinstance(t, dict) or set(t) != set(TERMS_KEYS):
        missing = sorted(set(TERMS_KEYS) - set(t)) if isinstance(t, dict) else []
        extra = sorted(set(t) - set(TERMS_KEYS)) if isinstance(t, dict) else []
        raise Refused(f"terms: keys differ from {TERMS_FORMAT} (missing {missing}, extra {extra})")
    for k, kind in TERMS_KEYS.items():
        v = t[k]
        if not isinstance(v, kind) or (kind is int and isinstance(v, bool)):
            raise Refused(f"terms: {k} must be {kind.__name__}")
    if t["terms_format"] != TERMS_FORMAT:
        raise Refused(f"terms: terms_format must be {TERMS_FORMAT}")
    if not t["nodes"] or not all(isinstance(n, str) and n for n in t["nodes"]) or len(set(t["nodes"])) != len(t["nodes"]):
        raise Refused("terms: nodes must be distinct non-empty names")
    if t["gpus_per_node"] < 1 or not 0 <= t["minimum_gpus"] <= len(t["nodes"]) * t["gpus_per_node"]:
        raise Refused("terms: gpus_per_node or minimum_gpus out of range")
    if t["max_truncated_rows"] < 0 or not all(isinstance(x, str) for x in t["accept_results"]):
        raise Refused("terms: max_truncated_rows or accept_results malformed")
    for c in t["required_categories"]:
        if not (isinstance(c, dict) and set(c) == {"domain", "variant"} and all(isinstance(v, str) for v in c.values())):
            raise Refused("terms: each required category is {domain, variant}")
    req = {(c["domain"], c["variant"]) for c in t["required_categories"]}
    for f in t["component_floors"]:
        if not (isinstance(f, dict) and set(f) == {"domain", "variant", "name", "unit", "statistic", "floor_micro"}
                and f["statistic"] in STATISTICS and isinstance(f["floor_micro"], int)
                and (f["domain"], f["variant"]) in req):
            raise Refused("terms: each component floor is {domain, variant, name, unit, statistic min|max, floor_micro} "
                          "on a required category")
    for f in t["group_busbw_floors"]:
        if not (isinstance(f, dict) and set(f) == {"domain", "variant", "floor_micro"}
                and isinstance(f["floor_micro"], int) and (f["domain"], f["variant"]) in req):
            raise Refused("terms: each bus bandwidth floor is {domain, variant, floor_micro} on a required category")
    _no_floats(t, "terms")
    return t


# ------------------------------------------------------------------ evaluation
def evaluate(manifest, mbytes, data, terms, nvcre_version):
    check_row_schema(data[ROW_SCHEMA])
    results = load_json_bytes(data[RESULTS], RESULTS)
    reports = results if isinstance(results, list) else [results]
    if not reports or not all(isinstance(r, dict) for r in reports):
        raise Refused(f"{RESULTS}: neither a report nor a list of reports")
    trunc = load_json_bytes(data[TRUNCATION], TRUNCATION)
    if not (isinstance(trunc, dict) and trunc.get("formatVersion") == BUNDLE_FORMAT and isinstance(trunc.get("truncations"), list)):
        raise Refused(f"{TRUNCATION}: not a version-{BUNDLE_FORMAT} truncation record")

    subject = list(terms["nodes"])
    subject_set = set(subject)
    required = [(c["domain"], c["variant"]) for c in terms["required_categories"]]
    incomplete, findings = [], []

    # reports
    rep_out, node_status, excluded, failed = [], {}, set(), set()
    cat_status = {}
    for r in reports:
        for k in ("name", "result", "categories"):
            if k not in r:
                raise Refused(f"{RESULTS}: a report lacks {k}")
        excluded |= set(r.get("excludedNodes") or [])
        failed |= set(r.get("failedNodes") or [])
        for nr in r.get("nodeResults") or []:
            node_status.setdefault(nr.get("name"), []).append((nr.get("status"), nr.get("rack", "")))
        for c in r["categories"]:
            cat_status.setdefault((c.get("domain"), c.get("variant")), []).append((r["name"], c.get("status", "")))
        rep_out.append({"name": r["name"], "platform": r.get("platform", ""), "gpu": r.get("gpu", ""),
                        "total_nodes": int(r.get("totalNodes", 0)), "result": r["result"],
                        "excluded_nodes": sorted(r.get("excludedNodes") or []),
                        "failed_nodes": sorted(r.get("failedNodes") or [])})
        if r["result"] == "RUNNING":
            incomplete.append({"code": "report-running", "report": r["name"]})
        elif r["result"] not in terms["accept_results"]:
            findings.append({"code": "result-not-accepted", "report": r["name"], "result": r["result"]})

    cats_out = []
    for d, v in required:
        sts = cat_status.get((d, v))
        if not sts:
            incomplete.append({"code": "category-absent", "domain": d, "variant": v})
            continue
        bad = [s for _, s in sts if s != "Succeeded"]
        if bad:
            findings.append({"code": "category-not-succeeded", "domain": d, "variant": v, "statuses": sorted(set(bad))})
        cats_out.append({"domain": d, "variant": v, "statuses": sorted({s for _, s in sts})})

    # component sets and truncation, for required categories
    sets = [c for c in manifest.get("components") or [] if (c.get("domain"), c.get("variant")) in set(required)]
    floor_cats = {(f["domain"], f["variant"]) for f in terms["component_floors"]}
    for d, v in sorted(floor_cats):
        if not any((c.get("domain"), c.get("variant")) == (d, v) for c in sets):
            incomplete.append({"code": "component-rows-absent", "domain": d, "variant": v})
    truncated = 0
    for c in sets:
        if terms["require_final"] and c.get("final") is not True:
            incomplete.append({"code": "component-set-not-final", "path": c.get("path", "")})
        truncated += int(c.get("truncatedRowCount") or 0)
    lost = sum(int(t.get("count") or 0) for t in trunc["truncations"] if (t.get("domain"), t.get("variant")) in set(required))
    if max(truncated, lost) > terms["max_truncated_rows"]:
        incomplete.append({"code": "rows-truncated", "rows": max(truncated, lost), "allowed": terms["max_truncated_rows"]})

    rows_by_cat = {}
    for c in sets:
        p = c.get("path")
        if p not in data:
            raise Refused(f"manifest.json: component set {p!r} names a file the manifest does not list")
        rows_by_cat.setdefault((c["domain"], c["variant"]), []).extend(parse_rows(data[p], p))

    # group bus bandwidth
    node_fail = {n: [] for n in subject}
    groups_out = []
    for f in terms["group_busbw_floors"]:
        seen = set()
        for r in reports:
            for c in r["categories"]:
                if (c.get("domain"), c.get("variant")) != (f["domain"], f["variant"]):
                    continue
                for g in c.get("groupBandwidth") or []:
                    nodes = [n for n in (g.get("nodes") or []) if n in subject_set]
                    if not nodes:
                        continue
                    label = f"{RESULTS} {r['name']} {f['domain']}/{f['variant']} {g.get('groupName', '')}"
                    bw = busbw_micro(g.get("busBW"), label)
                    if g.get("provisional") and not terms["allow_provisional"]:
                        incomplete.append({"code": "bandwidth-provisional", "group": g.get("groupName", "")})
                    meets = bw is not None and not g.get("failed") and bw >= f["floor_micro"]
                    groups_out.append({"report": r["name"], "domain": f["domain"], "variant": f["variant"],
                                       "group": g.get("groupName", ""), "nodes": sorted(g.get("nodes") or []),
                                       "busbw_micro_gbps": bw if bw is not None else -1,
                                       "floor_micro_gbps": f["floor_micro"], "job_failed": bool(g.get("failed")),
                                       "meets": meets})
                    for n in nodes:
                        seen.add(n)
                        if not meets:
                            node_fail[n].append(f"busbw-below-floor:{f['domain']}/{f['variant']}")
        for n in subject:
            if n not in seen:
                node_fail[n].append(f"no-busbw-reading:{f['domain']}/{f['variant']}")

    # nodes and their GPUs
    nodes_out, gpus_meeting, outside = [], 0, set()
    for rows in rows_by_cat.values():
        outside |= {r["node"] for r in rows if r["node"] not in subject_set}
    for n in subject:
        sts = node_status.get(n, [])
        if not sts:
            node_fail[n].append("not-in-node-results")
        elif any(s != "Passed" for s, _ in sts):
            node_fail[n].append("nvcre-node-status-not-passed")
        if n in excluded:
            node_fail[n].append("excluded-by-nvcre")
        if n in failed:
            node_fail[n].append("listed-in-failed-nodes")
        gpus = {}
        for i, f in enumerate(terms["component_floors"]):
            for r in rows_by_cat.get((f["domain"], f["variant"]), []):
                if r["node"] == n and r["name"] == f["name"] and r.get("unit", "") == f["unit"]:
                    gpus.setdefault(r["componentID"], {"index": r["index"], "vals": {}}) \
                        ["vals"].setdefault(i, []).append(r["value_micro"])
        gpu_out = []
        for cid in sorted(gpus):
            readings, ok = [], True
            for i, f in enumerate(terms["component_floors"]):
                vals = gpus[cid]["vals"].get(i, [])
                if not vals:
                    readings.append({"domain": f["domain"], "variant": f["variant"], "name": f["name"], "unit": f["unit"],
                                     "statistic": f["statistic"], "samples": 0, "value_micro": -1,
                                     "floor_micro": f["floor_micro"], "meets": False})
                    ok = False
                    continue
                v = min(vals) if f["statistic"] == "min" else max(vals)
                m = v >= f["floor_micro"]
                ok = ok and m
                readings.append({"domain": f["domain"], "variant": f["variant"], "name": f["name"], "unit": f["unit"],
                                 "statistic": f["statistic"], "samples": len(vals), "value_micro": v,
                                 "floor_micro": f["floor_micro"], "meets": m})
            gpu_out.append({"component_id": cid, "index": gpus[cid]["index"], "readings": readings, "meets": ok})
        if terms["component_floors"] and len(gpus) < terms["gpus_per_node"]:
            node_fail[n].append(f"components-read:{len(gpus)}-of-{terms['gpus_per_node']}")
        if len(gpus) > terms["gpus_per_node"]:
            findings.append({"code": "more-components-than-contracted", "node": n, "components": len(gpus)})
        node_ok = not node_fail[n]
        counted = sum(1 for g in gpu_out if g["meets"]) if terms["component_floors"] else terms["gpus_per_node"]
        counted = min(counted, terms["gpus_per_node"]) if node_ok else 0
        gpus_meeting += counted
        nodes_out.append({"node": n, "rack": sts[0][1] if sts else "", "nvcre_status": sorted({s for s, _ in sts}),
                          "gpus": gpu_out, "node_findings": sorted(set(node_fail[n])), "gpus_meeting": counted,
                          "meets": node_ok and counted == terms["gpus_per_node"]})

    if incomplete:
        outcome = "incomplete"
    elif findings and any(f["code"] in ("result-not-accepted", "category-not-succeeded") for f in findings):
        outcome = "not-met"
    else:
        outcome = "met" if gpus_meeting >= terms["minimum_gpus"] else "not-met"

    return {
        "format": EVALUATION_FORMAT,
        "terms": {"terms_id": terms["terms_id"], "terms_digest": canonical_digest(terms),
                  "agreement_clause": terms["agreement_clause"], "subject_id": terms["subject_id"]},
        "instrument": {"name": INSTRUMENT, "version_declared_by_filer": nvcre_version,
                       "bundle_format": BUNDLE_FORMAT, "manifest_sha256": digest(mbytes),
                       "row_schema_sha256": digest(data[ROW_SCHEMA]),
                       "files": [{"path": f["path"], "sha256": "sha256:" + f["sha256"], "bytes": f["bytes"]}
                                 for f in sorted(manifest["files"], key=lambda f: f["path"])]},
        "reports": sorted(rep_out, key=lambda r: r["name"]),
        "categories": cats_out,
        "groups": sorted(groups_out, key=lambda g: (g["report"], g["domain"], g["variant"], g["group"])),
        "nodes": nodes_out,
        "nodes_outside_subject": len(outside),
        "tally": {"subject_nodes": len(subject), "gpus_contracted": len(subject) * terms["gpus_per_node"],
                  "gpus_meeting": gpus_meeting, "minimum_gpus": terms["minimum_gpus"]},
        "incomplete": incomplete,
        "findings": findings,
        "outcome": outcome,
    }


def load_json_bytes(raw: bytes, label: str):
    try:
        return json.loads(raw.decode("utf-8"), parse_constant=_reject_constant)
    except (UnicodeDecodeError, ValueError) as e:
        raise Refused(f"{label}: does not parse ({e})")


def receipt(evaluation, mbytes, args):
    norm = canonical_digest(evaluation)
    return {
        "evidence_receipt_id": "EVR-VAL-N" + norm[len("sha256:"):][:10].upper(),
        "case_id": args.case_id,
        "claim_ref": args.claim_ref,
        "evidence_type": EVIDENCE_TYPE,
        "source_system_id": SOURCE_SYSTEM,
        "source_identity_ref": args.source_identity,
        "source_signature_ref": "",
        "redaction_applied": False,
        "raw_evidence_digest": digest(mbytes),
        "normalized_evidence_digest": norm,
        "captured_at": args.captured_at,
    }


def build(args):
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", args.captured_at):
        raise Refused("--captured-at must be UTC, as 2026-12-13T09:00:00Z")
    for flag in ("case_id", "claim_ref", "source_identity", "nvcre_version"):
        if not getattr(args, flag):
            raise Refused(f"--{flag.replace('_', '-')} is required")
    manifest, mbytes, data = read_bundle(Path(args.bundle))
    terms = read_terms(Path(args.terms))
    ev = evaluate(manifest, mbytes, data, terms, args.nvcre_version)
    rc = receipt(ev, mbytes, args)
    return {"evaluation.json": canonical_bytes(ev), "evidence_receipt.json": canonical_bytes(rc)}, ev, rc


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("command", choices=("convert", "check"))
    ap.add_argument("bundle"); ap.add_argument("terms"); ap.add_argument("out")
    ap.add_argument("--case-id", default=""); ap.add_argument("--claim-ref", default="")
    ap.add_argument("--source-identity", default=""); ap.add_argument("--captured-at", default="")
    ap.add_argument("--nvcre-version", default="")
    args = ap.parse_args(argv)
    try:
        files, ev, rc = build(args)
    except Refused as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    out = Path(args.out)
    if args.command == "convert":
        if out.exists() and any(out.iterdir()):
            print(f"refused: {out} is not empty", file=sys.stderr)
            return 2
        out.mkdir(parents=True, exist_ok=True)
        for name, b in files.items():
            (out / name).write_bytes(b)
        t = ev["tally"]
        print(f"{ev['outcome']}: {t['gpus_meeting']} of {t['gpus_contracted']} GPUs meet the terms "
              f"(minimum {t['minimum_gpus']}); receipt {rc['evidence_receipt_id']}, evaluation {rc['normalized_evidence_digest']}")
        return 0
    bad = 0
    for name, b in files.items():
        p = out / name
        same = p.is_file() and p.read_bytes() == b
        bad += not same
        print(f"{'same' if same else 'DIFFERS'}  {name}  {digest(b)}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
