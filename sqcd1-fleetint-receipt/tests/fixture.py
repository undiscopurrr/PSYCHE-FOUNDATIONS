# SPDX-License-Identifier: MIT
# Copyright (c) 2026 PSYCHE
"""Synthetic signed inventory reports for the tests and the example.

The signer below exists only to make fixtures: it uses a nonce derived from the key and the message, which is
fine for a test key and nothing else. The CSV header is written for these tests; a real report's header
labels come from NVIDIA and are mapped in the terms.
"""
from __future__ import annotations

import base64
import hashlib
import json
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import fleetint_sqcd1 as F  # noqa: E402

HEADER = ["Node UUID", "Hostname", "GPU Type", "GPU Count", "Serial Numbers", "Attestation",
          "Firmware Check", "Enrolled At", "Removed At", "Location"]
COLUMNS = {"node_id": "Node UUID", "gpu_type": "GPU Type", "gpu_count": "GPU Count",
           "serial_numbers": "Serial Numbers", "attestation": "Attestation", "firmware_check": "Firmware Check",
           "enrolled_at": "Enrolled At", "removed_at": "Removed At"}
TEST_KEY = 0x2A6D1F3C5B4E8A7790C1D2E3F405162738495A6B7C8D9EAFB0C1D2E3F4051627


def public_point(priv: int):
    return F._mul(priv, F.G)


def _der_len(n: int) -> bytes:
    return bytes([n]) if n < 0x80 else bytes([0x81, n])


def _der_int(v: int) -> bytes:
    b = v.to_bytes((v.bit_length() + 7) // 8 or 1, "big")
    if b[0] & 0x80:
        b = b"\x00" + b
    return b"\x02" + _der_len(len(b)) + b


def public_pem(priv: int) -> bytes:
    x, y = public_point(priv)
    point = b"\x04" + x.to_bytes(32, "big") + y.to_bytes(32, "big")
    alg = b"\x06\x07" + F.OID_EC_PUBLIC_KEY + b"\x06\x08" + F.OID_PRIME256V1
    body = b"\x30" + _der_len(len(alg)) + alg + b"\x03" + _der_len(len(point) + 1) + b"\x00" + point
    der = b"\x30" + _der_len(len(body)) + body
    b64 = base64.b64encode(der).decode()
    lines = [b64[i:i + 64] for i in range(0, len(b64), 64)]
    return ("-----BEGIN PUBLIC KEY-----\n" + "\n".join(lines) + "\n-----END PUBLIC KEY-----\n").encode()


def key_fingerprint(priv: int) -> str:
    return F.digest(F.read_public_key(public_pem(priv))[1])


def sign(priv: int, data: bytes) -> bytes:
    h = hashlib.sha256(data).digest()
    e = int.from_bytes(h, "big")
    k = int.from_bytes(hashlib.sha256(priv.to_bytes(32, "big") + h).digest(), "big") % (F.N - 1) + 1
    r = F._mul(k, F.G)[0] % F.N
    s = pow(k, -1, F.N) * (e + r * priv) % F.N
    body = _der_int(r) + _der_int(s)
    return b"\x30" + _der_len(len(body)) + body


def bundle(csv_bytes: bytes, priv: int = TEST_KEY, media_type: str = F.BUNDLE_MEDIA_TYPES[0], **change) -> bytes:
    """A key-signed blob bundle in the JSON shape sigstore-go writes (protobuf JSON, camelCase)."""
    b = {"mediaType": media_type,
         "verificationMaterial": {"publicKey": {"hint": base64.b64encode(
             hashlib.sha256(F.read_public_key(public_pem(priv))[1]).digest()).decode()}},
         "messageSignature": {"messageDigest": {"algorithm": "SHA2_256",
                                                "digest": base64.b64encode(hashlib.sha256(csv_bytes).digest()).decode()},
                              "signature": base64.b64encode(sign(priv, csv_bytes)).decode()}}
    b.update(change)
    return json.dumps(b, indent=2).encode()


def node_row(i: int, gpus: int = 8, attestation: str = "Full Attestation", firmware: str = "Passed",
             enrolled: str = "2026-11-02T08:00:00Z", removed: str = "", gpu_type: str = "NVIDIA-H100-80GB-HBM3"):
    serials = ";".join(f"1652{i:03d}{g:05d}" for g in range(gpus))
    return [f"node-{i:03d}", f"gpu-{i:03d}", gpu_type, str(gpus), serials, attestation, firmware, enrolled,
            removed, "Testville, Nowhere"]


def csv_bytes(rows, header=HEADER) -> bytes:
    import csv
    import io
    s = io.StringIO()
    w = csv.writer(s, lineterminator="\n")
    w.writerow(header)
    for r in rows:
        w.writerow(r)
    return s.getvalue().encode()


def write_report(path: Path, csv_data: bytes, bundle_data: bytes | None = None, extra: dict | None = None,
                 as_dir: bool = False, priv: int = TEST_KEY) -> Path:
    bundle_data = bundle(csv_data, priv) if bundle_data is None else bundle_data
    members = {"inventory-report.csv": csv_data, "inventory-report.csv.sig.bundle": bundle_data}
    members.update(extra or {})
    if as_dir:
        path.mkdir(parents=True)
        for n, b in members.items():
            (path / n).write_bytes(b)
    else:
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            for n, b in members.items():
                z.writestr(n, b)
    return path


def terms(nodes=4, priv: int = TEST_KEY, **change) -> dict:
    t = {
        "terms_format": F.TERMS_FORMAT,
        "terms_id": "TERMS-FLEET-001",
        "agreement_clause": "Schedule 2, clause 4.1 (delivered inventory)",
        "subject_id": "delivery-group-a",
        "signing_key_spki_sha256": key_fingerprint(priv),
        "columns": dict(COLUMNS),
        "list_separator": ";",
        "nodes": [f"node-{i:03d}" for i in range(1, nodes + 1)],
        "gpu_type": "NVIDIA-H100-80GB-HBM3",
        "gpus_per_node": 8,
        "minimum_gpus": nodes * 8,
        "accept_attestation": ["Full Attestation", "Verified"],
        "pending_attestation": ["Pending"],
        "accept_firmware_check": ["Passed"],
        "enrolled_by": "2026-12-01T00:00:00Z",
        "active_through": "2026-12-31T23:59:59Z",
        "expected_serials": {},
    }
    t.update(change)
    return t
