#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 PSYCHE
"""Read a signed NVIDIA Fleet Intelligence inventory report, check NVIDIA's signature on it, apply the
inventory terms the parties fixed beforehand, and write two files: the evaluation, and an SQCD-1 evidence
receipt that names it.

    python3 fleetint_sqcd1.py convert REPORT KEY.pem TERMS.json OUT_DIR --case-id C --claim-ref F1 \
        --source-identity ID --captured-at 2026-12-14T09:00:00Z
    python3 fleetint_sqcd1.py check   REPORT KEY.pem TERMS.json OUT_DIR   (same flags)

REPORT is the signed report as Fleet Intelligence delivers it (a zip holding one .csv and one .sig.bundle)
or a directory holding those two files. KEY.pem is NVIDIA's public key; TERMS pins its fingerprint.

`check` recomputes both files and compares them byte for byte with the ones in OUT_DIR. Standard library
only. Every number written is an integer, so both files are in the canonical JSON of SQCD-1 Annex 5 and
their SHA-256 is the digest the receipt states.

Exit codes: 0 written or matched; 1 check found a difference; 2 report, key, terms or flags refused.
"""
from __future__ import annotations

import argparse
import base64
import binascii
import csv
import hashlib
import io
import json
import re
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

EVALUATION_FORMAT = "psyche.fleetint-evaluation/1"
TERMS_FORMAT = "psyche.fleetint-inventory-terms/1"
EVIDENCE_TYPE = "accelerator_attestation"
SOURCE_SYSTEM = "nvidia.fleet-intelligence"
INSTRUMENT = "NVIDIA Fleet Intelligence signed inventory report"
BUNDLE_MEDIA_TYPES = (
    "application/vnd.dev.sigstore.bundle.v0.3+json",
    "application/vnd.dev.sigstore.bundle+json;version=0.2",
    "application/vnd.dev.sigstore.bundle+json;version=0.1",
)
COLUMNS = ("node_id", "gpu_type", "gpu_count", "serial_numbers", "attestation", "firmware_check",
           "enrolled_at", "removed_at")
REQUIRED_COLUMNS = ("node_id", "gpu_type", "gpu_count")
MAX_MEMBER_BYTES = 256 * 1024 * 1024
OUTCOMES = ("met", "not-met", "incomplete")
UTC_SECOND = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")


class Refused(Exception):
    """Input this tool will not read. The message names the file and the rule."""


# ------------------------------------------------------------------ canonical JSON (SQCD-1 Annex 5)
def _no_floats(obj, where="value"):
    if isinstance(obj, (bool, str, int)) or obj is None:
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


# ------------------------------------------------------------------ ECDSA P-256 verification (FIPS 186-5)
P = 0xFFFFFFFF00000001000000000000000000000000FFFFFFFFFFFFFFFFFFFFFFFF
N = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
B = 0x5AC635D8AA3A93E7B3EBBD55769886BC651D06B0CC53B0F63BCE3C3E27D2604B
G = (0x6B17D1F2E12C4247F8BCE6E563A440F277037D812DEB33A0F4A13945D898C296,
     0x4FE342E2FE1A7F9B8EE7EB4A7C0F9E162BCE33576B315ECECBB6406837BF51F5)


def _on_curve(pt) -> bool:
    x, y = pt
    return 0 <= x < P and 0 <= y < P and (y * y - (x * x * x - 3 * x + B)) % P == 0


def _add(p1, p2):
    if p1 is None:
        return p2
    if p2 is None:
        return p1
    (x1, y1), (x2, y2) = p1, p2
    if x1 == x2:
        if (y1 + y2) % P == 0:
            return None
        lam = (3 * x1 * x1 - 3) * pow(2 * y1, -1, P) % P
    else:
        lam = (y2 - y1) * pow(x2 - x1, -1, P) % P
    x3 = (lam * lam - x1 - x2) % P
    return x3, (lam * (x1 - x3) - y1) % P


def _mul(k: int, pt):
    acc = None
    while k:
        if k & 1:
            acc = _add(acc, pt)
        pt = _add(pt, pt)
        k >>= 1
    return acc


def ecdsa_p256_verify(public_point, msg_hash: bytes, r: int, s: int) -> bool:
    """Verify an ECDSA signature (r, s) over a 32-byte SHA-256 hash with a P-256 public point."""
    if not (1 <= r < N and 1 <= s < N) or len(msg_hash) != 32:
        return False
    e = int.from_bytes(msg_hash, "big")
    w = pow(s, -1, N)
    pt = _add(_mul(e * w % N, G), _mul(r * w % N, public_point))
    return pt is not None and pt[0] % N == r


# ------------------------------------------------------------------ minimal DER
def _der(data: bytes, pos: int):
    """Return (tag, content, next_pos) for the DER element at pos. Definite, minimal lengths only."""
    if pos + 2 > len(data):
        raise ValueError("truncated")
    tag, first = data[pos], data[pos + 1]
    pos += 2
    if first < 0x80:
        length = first
    else:
        count = first & 0x7F
        if count == 0 or count > 4 or pos + count > len(data) or data[pos] == 0:
            raise ValueError("bad length")
        length = int.from_bytes(data[pos:pos + count], "big")
        if length < 0x80:
            raise ValueError("non-minimal length")
        pos += count
    if pos + length > len(data):
        raise ValueError("truncated")
    return tag, data[pos:pos + length], pos + length


def _der_int(content: bytes) -> int:
    if not content or content[0] & 0x80 or (len(content) > 1 and content[0] == 0 and not content[1] & 0x80):
        raise ValueError("not a minimal positive INTEGER")
    return int.from_bytes(content, "big")


OID_EC_PUBLIC_KEY = bytes.fromhex("2a8648ce3d0201")
OID_PRIME256V1 = bytes.fromhex("2a8648ce3d030107")


def read_public_key(pem_bytes: bytes):
    """A PEM 'PUBLIC KEY' (PKIX SubjectPublicKeyInfo) on P-256. Returns (point, spki_der)."""
    try:
        text = pem_bytes.decode("ascii")
    except UnicodeDecodeError:
        raise Refused("key: not a PEM file")
    m = re.search(r"-----BEGIN PUBLIC KEY-----\s*([A-Za-z0-9+/=\s]+?)\s*-----END PUBLIC KEY-----", text)
    if not m:
        raise Refused("key: no PEM PUBLIC KEY block")
    try:
        der = base64.b64decode("".join(m.group(1).split()), validate=True)
        tag, spki, end = _der(der, 0)
        if tag != 0x30 or end != len(der):
            raise ValueError("not one SEQUENCE")
        tag, alg, pos = _der(spki, 0)
        tag2, bits, end2 = _der(spki, pos)
        if tag != 0x30 or tag2 != 0x03 or end2 != len(spki):
            raise ValueError("not SubjectPublicKeyInfo")
        t1, oid1, p1 = _der(alg, 0)
        t2, oid2, p2 = _der(alg, p1)
        if (t1, t2) != (0x06, 0x06) or p2 != len(alg) or oid1 != OID_EC_PUBLIC_KEY or oid2 != OID_PRIME256V1:
            raise ValueError("not an EC key on prime256v1")
        if not bits or bits[0] != 0:
            raise ValueError("BIT STRING has unused bits")
        point = _decode_point(bits[1:])
    except (ValueError, binascii.Error) as e:
        raise Refused(f"key: not an ECDSA P-256 public key ({e})")
    return point, der


def _decode_point(raw: bytes):
    if len(raw) == 65 and raw[0] == 4:
        pt = (int.from_bytes(raw[1:33], "big"), int.from_bytes(raw[33:], "big"))
    elif len(raw) == 33 and raw[0] in (2, 3):
        x = int.from_bytes(raw[1:], "big")
        y = pow((x * x * x - 3 * x + B) % P, (P + 1) // 4, P)
        if y % 2 != raw[0] - 2:
            y = P - y
        pt = (x, y)
    else:
        raise ValueError("point encoding")
    if not _on_curve(pt):
        raise ValueError("point is not on the curve")
    return pt


def read_signature(der: bytes):
    tag, body, end = _der(der, 0)
    if tag != 0x30 or end != len(der):
        raise ValueError("not one SEQUENCE")
    tr, rc, pos = _der(body, 0)
    ts, sc, pos = _der(body, pos)
    if (tr, ts) != (0x02, 0x02) or pos != len(body):
        raise ValueError("not SEQUENCE { INTEGER r, INTEGER s }")
    return _der_int(rc), _der_int(sc)


# ------------------------------------------------------------------ the signed report
def _safe_name(name: str) -> bool:
    if not name or "\\" in name or name.startswith("/"):
        return False
    parts = PurePosixPath(name).parts
    return len(parts) == 1 and parts[0] not in (".", "..")


def read_report(path: Path):
    """Return (csv_name, csv_bytes, bundle_name, bundle_bytes) from a zip or a directory that holds exactly
    one .csv and one .sig.bundle and nothing else."""
    members = {}
    if path.is_dir():
        for p in sorted(path.iterdir()):
            if p.is_symlink() or not p.is_file():
                raise Refused(f"report: {p.name} is not a plain file")
            members[p.name] = p.read_bytes()
    elif path.is_file():
        try:
            with zipfile.ZipFile(path) as z:
                for info in z.infolist():
                    if info.is_dir() or not _safe_name(info.filename):
                        raise Refused(f"report: zip entry {info.filename!r} is not a top-level file")
                    if info.flag_bits & 0x1:
                        raise Refused(f"report: zip entry {info.filename} is encrypted")
                    if info.file_size > MAX_MEMBER_BYTES:
                        raise Refused(f"report: zip entry {info.filename} is larger than {MAX_MEMBER_BYTES} bytes")
                    if info.filename in members:
                        raise Refused(f"report: zip lists {info.filename} twice")
                    members[info.filename] = z.read(info)
        except zipfile.BadZipFile as e:
            raise Refused(f"report: not a zip archive ({e})")
    else:
        raise Refused(f"report: {path} does not exist")
    csvs = [n for n in members if n.endswith(".csv")]
    bundles = [n for n in members if n.endswith(".sig.bundle")]
    others = sorted(set(members) - set(csvs) - set(bundles))
    if len(csvs) != 1 or len(bundles) != 1 or others:
        raise Refused(f"report: needs exactly one .csv and one .sig.bundle (found {len(csvs)} csv, "
                      f"{len(bundles)} bundle, other: {others})")
    return csvs[0], members[csvs[0]], bundles[0], members[bundles[0]]


def verify_bundle(csv_bytes: bytes, bundle_bytes: bytes, point):
    """Check the Sigstore bundle the way `cosign verify-blob --key KEY --bundle B --insecure-ignore-tlog`
    does for a key-signed blob: the message signature over the CSV bytes, with the given key. Transparency
    log entries and timestamps are counted, not verified, as in NVIDIA's own verifier."""
    try:
        b = json.loads(bundle_bytes.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as e:
        raise Refused(f"bundle: does not parse as JSON ({e})")
    if not isinstance(b, dict) or b.get("mediaType") not in BUNDLE_MEDIA_TYPES:
        raise Refused(f"bundle: mediaType {b.get('mediaType') if isinstance(b, dict) else None!r} is not a Sigstore bundle this tool reads")
    if "dsseEnvelope" in b or not isinstance(b.get("messageSignature"), dict):
        raise Refused("bundle: holds no messageSignature; this tool reads a signed blob, not a DSSE envelope")
    ms = b["messageSignature"]
    csv_hash = hashlib.sha256(csv_bytes).digest()
    md = ms.get("messageDigest")
    if md is not None:
        if not isinstance(md, dict) or md.get("algorithm") != "SHA2_256":
            raise Refused("bundle: messageDigest is not SHA2_256")
        try:
            stated = base64.b64decode(md.get("digest", ""), validate=True)
        except binascii.Error:
            raise Refused("bundle: messageDigest.digest is not base64")
        if stated != csv_hash:
            raise Refused("bundle: messageDigest differs from the SHA-256 of the CSV")
    try:
        r, s = read_signature(base64.b64decode(ms.get("signature", ""), validate=True))
    except (binascii.Error, ValueError) as e:
        raise Refused(f"bundle: signature is not a DER ECDSA signature ({e})")
    if not ecdsa_p256_verify(point, csv_hash, r, s):
        raise Refused("signature: the CSV does not verify under the key; the report was altered or another key signed it")
    vm = b.get("verificationMaterial") if isinstance(b.get("verificationMaterial"), dict) else {}
    pk = vm.get("publicKey") if isinstance(vm.get("publicKey"), dict) else {}
    tvd = vm.get("timestampVerificationData") if isinstance(vm.get("timestampVerificationData"), dict) else {}
    return {
        "bundle_media_type": b["mediaType"],
        "message_digest_present": md is not None,
        "public_key_hint": pk.get("hint", "") if isinstance(pk.get("hint", ""), str) else "",
        "tlog_entries_not_verified": len(vm.get("tlogEntries") or []),
        "rfc3161_timestamps_not_verified": len(tvd.get("rfc3161Timestamps") or []),
    }


# ------------------------------------------------------------------ terms
TERMS_KEYS = {
    "terms_format": str, "terms_id": str, "agreement_clause": str, "subject_id": str,
    "signing_key_spki_sha256": str, "columns": dict, "list_separator": str, "nodes": list,
    "gpu_type": str, "gpus_per_node": int, "minimum_gpus": int, "accept_attestation": list,
    "pending_attestation": list, "accept_firmware_check": list, "enrolled_by": str,
    "active_through": str, "expected_serials": dict,
}


def _strs(v):
    return isinstance(v, list) and all(isinstance(x, str) and x for x in v) and len(set(v)) == len(v)


def read_terms(path: Path):
    try:
        t = json.loads(path.read_bytes().decode("utf-8"), parse_float=_float_refused, parse_constant=_float_refused)
    except Refused:
        raise
    except (OSError, UnicodeDecodeError, ValueError) as e:
        raise Refused(f"terms: cannot be read as JSON ({e})")
    if not isinstance(t, dict) or set(t) != set(TERMS_KEYS):
        missing = sorted(set(TERMS_KEYS) - set(t)) if isinstance(t, dict) else []
        extra = sorted(set(t) - set(TERMS_KEYS)) if isinstance(t, dict) else []
        raise Refused(f"terms: keys differ from {TERMS_FORMAT} (missing {missing}, extra {extra})")
    for k, kind in TERMS_KEYS.items():
        if not isinstance(t[k], kind) or (kind is int and isinstance(t[k], bool)):
            raise Refused(f"terms: {k} must be {kind.__name__}")
    if t["terms_format"] != TERMS_FORMAT:
        raise Refused(f"terms: terms_format must be {TERMS_FORMAT}")
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", t["signing_key_spki_sha256"]):
        raise Refused("terms: signing_key_spki_sha256 must be sha256:<64 hex> of NVIDIA's key (DER SubjectPublicKeyInfo)")
    cols = t["columns"]
    if set(cols) != set(COLUMNS) or not all(isinstance(v, str) for v in cols.values()):
        raise Refused(f"terms: columns must name exactly {list(COLUMNS)}, each a CSV header or \"\"")
    if any(not cols[c] for c in REQUIRED_COLUMNS):
        raise Refused(f"terms: columns {list(REQUIRED_COLUMNS)} must each name a CSV header")
    used = [v for v in cols.values() if v]
    if len(set(used)) != len(used):
        raise Refused("terms: two columns name the same CSV header")
    if not _strs(t["nodes"]):
        raise Refused("terms: nodes must be distinct non-empty identifiers")
    if not t["gpu_type"]:
        raise Refused("terms: gpu_type is empty")
    if t["gpus_per_node"] < 1 or not 0 <= t["minimum_gpus"] <= len(t["nodes"]) * t["gpus_per_node"]:
        raise Refused("terms: gpus_per_node or minimum_gpus out of range")
    for k, col in (("accept_attestation", "attestation"), ("pending_attestation", "attestation"),
                   ("accept_firmware_check", "firmware_check")):
        if t[k] and not _strs(t[k]):
            raise Refused(f"terms: {k} must be distinct non-empty strings")
        if t[k] and not cols[col]:
            raise Refused(f"terms: {k} needs the {col} column")
    if set(t["accept_attestation"]) & set(t["pending_attestation"]):
        raise Refused("terms: a value is both accepted and pending")
    for k, col in (("enrolled_by", "enrolled_at"), ("active_through", "removed_at")):
        if t[k]:
            if not UTC_SECOND.fullmatch(t[k]):
                raise Refused(f"terms: {k} must be \"\" or UTC to the second, as 2026-12-01T00:00:00Z")
            if not cols[col]:
                raise Refused(f"terms: {k} needs the {col} column")
    es = t["expected_serials"]
    if es:
        if not cols["serial_numbers"]:
            raise Refused("terms: expected_serials needs the serial_numbers column")
        if set(es) - set(t["nodes"]) or not all(_strs(v) for v in es.values()):
            raise Refused("terms: expected_serials maps subject nodes to distinct serial numbers")
    if cols["serial_numbers"] and not t["list_separator"]:
        raise Refused("terms: list_separator is empty but serial_numbers is read")
    _no_floats(t, "terms")
    return t


def _float_refused(text):
    raise Refused(f"terms: {text} is not an integer or a string")


# ------------------------------------------------------------------ the CSV
def read_csv(raw: bytes, columns: dict):
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise Refused("csv: not UTF-8")
    bom = text.startswith("﻿")
    rows = list(csv.reader(io.StringIO(text[1:] if bom else text, newline="")))
    rows = [r for r in rows if r != []]
    if not rows:
        raise Refused("csv: empty")
    header = rows[0]
    if len(set(header)) != len(header):
        raise Refused("csv: header names a column twice")
    idx = {}
    for key, label in columns.items():
        if label:
            if label not in header:
                raise Refused(f"csv: header has no column {label!r} (terms map {key} to it)")
            idx[key] = header.index(label)
    out = []
    for n, r in enumerate(rows[1:], start=2):
        if len(r) != len(header):
            raise Refused(f"csv line {n}: {len(r)} fields, header has {len(header)}")
        out.append({key: r[i] for key, i in idx.items()})
    return out, bom, len(header)


def _utc_seconds(text: str):
    """RFC 3339 time to whole UTC seconds since 1970, or None when the text is empty."""
    if text == "":
        return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00") if text.endswith("Z") else text)
    except ValueError:
        raise Refused(f"csv: {text!r} is not an RFC 3339 time")
    if dt.tzinfo is None:
        raise Refused(f"csv: {text!r} has no time zone")
    return int(dt.astimezone(timezone.utc).timestamp() // 1)


# ------------------------------------------------------------------ evaluation
def evaluate(csv_name, csv_bytes, bundle_bytes, key_der, sig_info, terms):
    cols = terms["columns"]
    rows, bom, header_width = read_csv(csv_bytes, cols)
    subject = terms["nodes"]
    subject_set = set(subject)
    by_node = {}
    for r in rows:
        by_node.setdefault(r["node_id"], []).append(r)
    sep = terms["list_separator"]
    enrolled_by = _utc_seconds(terms["enrolled_by"]) if terms["enrolled_by"] else None
    active_through = _utc_seconds(terms["active_through"]) if terms["active_through"] else None

    incomplete, findings, nodes_out, gpus_meeting = [], [], [], 0
    serial_owner = {}
    for n in subject:
        fails, row_out = [], {}
        got = by_node.get(n, [])
        if not got:
            fails.append("absent-from-report")
        elif len(got) > 1:
            fails.append(f"listed-{len(got)}-times")
        r = got[0] if len(got) == 1 else None
        count = 0
        if r is not None:
            if r["gpu_type"] != terms["gpu_type"]:
                fails.append("gpu-type-differs")
            if not re.fullmatch(r"0|[1-9][0-9]{0,5}", r["gpu_count"]):
                raise Refused(f"csv: GPU count {r['gpu_count']!r} for {n} is not a whole number")
            count = int(r["gpu_count"])
            if count < terms["gpus_per_node"]:
                fails.append(f"gpu-count:{count}-of-{terms['gpus_per_node']}")
            elif count > terms["gpus_per_node"]:
                findings.append({"code": "more-gpus-than-contracted", "node": n, "gpu_count": count})
            row_out = {"gpu_type": r["gpu_type"], "gpu_count": count}
            if cols["attestation"]:
                a = r["attestation"]
                row_out["attestation"] = a
                if a in terms["pending_attestation"]:
                    incomplete.append({"code": "attestation-pending", "node": n, "value": a})
                elif terms["accept_attestation"] and a not in terms["accept_attestation"]:
                    fails.append("attestation-not-accepted")
            if cols["firmware_check"]:
                f = r["firmware_check"]
                row_out["firmware_check"] = f
                if terms["accept_firmware_check"] and f not in terms["accept_firmware_check"]:
                    fails.append("firmware-check-not-accepted")
            if cols["enrolled_at"]:
                e = _utc_seconds(r["enrolled_at"])
                row_out["enrolled_at"] = r["enrolled_at"]
                if enrolled_by is not None and (e is None or e > enrolled_by):
                    fails.append("enrolled-after-terms" if e is not None else "enrolled-at-missing")
            if cols["removed_at"]:
                rm = _utc_seconds(r["removed_at"])
                row_out["removed_at"] = r["removed_at"]
                if active_through is not None and rm is not None and rm <= active_through:
                    fails.append("removed-before-terms")
            if cols["serial_numbers"]:
                serials = [s.strip() for s in r["serial_numbers"].split(sep) if s.strip()]
                row_out["serial_numbers"] = sorted(serials)
                if len(set(serials)) != len(serials):
                    findings.append({"code": "serial-repeated-in-node", "node": n})
                if len(set(serials)) != count:
                    findings.append({"code": "serial-count-differs", "node": n, "serials": len(set(serials)),
                                     "gpu_count": count})
                for s in set(serials):
                    if s in serial_owner and serial_owner[s] != n:
                        findings.append({"code": "serial-on-two-nodes", "serial": s,
                                         "nodes": sorted([serial_owner[s], n])})
                    serial_owner.setdefault(s, n)
                expected = terms["expected_serials"].get(n)
                if expected is not None:
                    missing = sorted(set(expected) - set(serials))
                    extra = sorted(set(serials) - set(expected))
                    row_out["serials_missing"] = missing
                    row_out["serials_not_in_terms"] = extra
                    if missing:
                        fails.append(f"serials-missing:{len(missing)}")
        counted = min(count, terms["gpus_per_node"]) if not fails else 0
        gpus_meeting += counted
        nodes_out.append({"node": n, "report_row": row_out, "node_findings": sorted(set(fails)),
                          "gpus_meeting": counted, "meets": not fails and counted == terms["gpus_per_node"]})

    if incomplete:
        outcome = "incomplete"
    else:
        outcome = "met" if gpus_meeting >= terms["minimum_gpus"] else "not-met"
    return {
        "format": EVALUATION_FORMAT,
        "terms": {"terms_id": terms["terms_id"], "terms_digest": canonical_digest(terms),
                  "agreement_clause": terms["agreement_clause"], "subject_id": terms["subject_id"]},
        "instrument": dict({"name": INSTRUMENT, "csv_name": csv_name, "csv_sha256": digest(csv_bytes),
                            "csv_bytes": len(csv_bytes), "csv_rows": len(rows), "csv_columns": header_width,
                            "csv_bom": bom, "bundle_sha256": digest(bundle_bytes),
                            "signing_key_spki_sha256": digest(key_der), "signature": "verified"}, **sig_info),
        "columns_read": {k: v for k, v in sorted(cols.items()) if v},
        "nodes": nodes_out,
        "nodes_outside_subject": len(set(by_node) - subject_set),
        "tally": {"subject_nodes": len(subject), "gpus_contracted": len(subject) * terms["gpus_per_node"],
                  "gpus_meeting": gpus_meeting, "minimum_gpus": terms["minimum_gpus"]},
        "incomplete": incomplete,
        "findings": sorted(findings, key=lambda f: canonical_bytes(f)),
        "outcome": outcome,
    }


def receipt(evaluation, csv_bytes, args):
    norm = canonical_digest(evaluation)
    return {
        "evidence_receipt_id": "EVR-ATT-N" + norm[len("sha256:"):][:10].upper(),
        "case_id": args.case_id,
        "claim_ref": args.claim_ref,
        "evidence_type": EVIDENCE_TYPE,
        "source_system_id": SOURCE_SYSTEM,
        "source_identity_ref": args.source_identity,
        "source_signature_ref": "",
        "redaction_applied": False,
        "raw_evidence_digest": digest(csv_bytes),
        "normalized_evidence_digest": norm,
        "captured_at": args.captured_at,
    }


def build(args):
    if not UTC_SECOND.fullmatch(args.captured_at or ""):
        raise Refused("--captured-at must be UTC, as 2026-12-14T09:00:00Z")
    for flag in ("case_id", "claim_ref", "source_identity"):
        if not getattr(args, flag):
            raise Refused(f"--{flag.replace('_', '-')} is required")
    terms = read_terms(Path(args.terms))
    try:
        key_bytes = Path(args.key).read_bytes()
    except OSError as e:
        raise Refused(f"key: cannot be read ({e})")
    point, key_der = read_public_key(key_bytes)
    if digest(key_der) != terms["signing_key_spki_sha256"]:
        raise Refused(f"key: fingerprint {digest(key_der)} is not the one the terms pin")
    csv_name, csv_bytes, _bundle_name, bundle_bytes = read_report(Path(args.report))
    sig_info = verify_bundle(csv_bytes, bundle_bytes, point)
    ev = evaluate(csv_name, csv_bytes, bundle_bytes, key_der, sig_info, terms)
    rc = receipt(ev, csv_bytes, args)
    return {"evaluation.json": canonical_bytes(ev), "evidence_receipt.json": canonical_bytes(rc)}, ev, rc


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("command", choices=("convert", "check"))
    ap.add_argument("report"); ap.add_argument("key"); ap.add_argument("terms"); ap.add_argument("out")
    ap.add_argument("--case-id", default=""); ap.add_argument("--claim-ref", default="")
    ap.add_argument("--source-identity", default=""); ap.add_argument("--captured-at", default="")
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
