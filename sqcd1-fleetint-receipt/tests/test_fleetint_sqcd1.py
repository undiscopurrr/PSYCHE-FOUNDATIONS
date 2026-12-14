# SPDX-License-Identifier: MIT
# Copyright (c) 2026 PSYCHE
import base64
import contextlib
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fixture as X  # noqa: E402
import fleetint_sqcd1 as F  # noqa: E402

FLAGS = ["--case-id", "CASE-1", "--claim-ref", "F1-CLAIM-1", "--source-identity", "id:operator-key-1",
         "--captured-at", "2026-12-14T09:00:00Z"]

# A signature made with LibreSSL 3.3.6 (`openssl dgst -sha256 -sign`) on 2026-12-14.
OPENSSL_PEM = (b"-----BEGIN PUBLIC KEY-----\nMFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAEqT7q+mSVNiAaSX1TgELXDu1wtvgS\n"
               b"6tVhzIIxrO6G4aHX7Xj0CAHP1g8v5uyOJL8s08CYo8MwBLXfC3vcIy8KcQ==\n-----END PUBLIC KEY-----\n")
OPENSSL_SIG = bytes.fromhex("3044022060b98b9088c6be8525ac44b59fddf9ad3b450d17da42965159e443a7de98674a0220"
                            "7abe3a2f53dbbf3d21a098977515472e97dd406d6f74d58f099862c0cc8f2153")
OPENSSL_MSG = b"Node UUID,GPU Count\nnode-001,8\n"

# The key NVIDIA served at https://api.fleet-intelligence.nvidia.com/.well-known/signing-key.pub on 2026-12-14.
NVIDIA_PEM_2026_12_14 = (b"-----BEGIN PUBLIC KEY-----\nMFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAE2GEFNB3/QYrASB/1P2/SA1GT8H3v\n"
                         b"4rl+onWLbUqrznuUWHAp4jVxNTYuCY9vkcQuXjuDtFRMJUsQRQCIR7Eo2g==\n-----END PUBLIC KEY-----\n")


class Run:
    """One temporary working folder: a report, NVIDIA's key (here the test key), the terms, an output dir."""

    def __init__(self, tmp, rows=None, terms=None, csv_data=None, bundle_data=None, extra=None, as_dir=False,
                 key_pem=None):
        self.tmp = Path(tmp)
        self.csv = csv_data if csv_data is not None else X.csv_bytes(rows or [X.node_row(i) for i in range(1, 5)])
        self.report = X.write_report(self.tmp / ("report" if as_dir else "report.zip"), self.csv, bundle_data,
                                     extra, as_dir)
        self.key = self.tmp / "key.pem"
        self.key.write_bytes(key_pem or X.public_pem(X.TEST_KEY))
        self.terms = self.tmp / "terms.json"
        self.terms.write_text(json.dumps(terms if terms is not None else X.terms()))
        self.out = self.tmp / "out"

    def main(self, command="convert", extra_flags=()):
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            code = F.main([command, str(self.report), str(self.key), str(self.terms), str(self.out), *FLAGS,
                           *extra_flags])
        return code, err.getvalue()

    def evaluation(self):
        return json.loads((self.out / "evaluation.json").read_bytes())

    def receipt(self):
        return json.loads((self.out / "evidence_receipt.json").read_bytes())


class Signature(unittest.TestCase):
    def test_openssl_signature_verifies(self):
        pt, _ = F.read_public_key(OPENSSL_PEM)
        r, s = F.read_signature(OPENSSL_SIG)
        self.assertTrue(F.ecdsa_p256_verify(pt, hashlib.sha256(OPENSSL_MSG).digest(), r, s))
        self.assertFalse(F.ecdsa_p256_verify(pt, hashlib.sha256(OPENSSL_MSG + b"x").digest(), r, s))

    def test_rfc6979_vector_verifies(self):
        # RFC 6979 A.2.5, P-256 with SHA-256, message "sample"
        pub = (0x60FED4BA255A9D31C961EB74C6356D68C049B8923B61FA6CE669622E60F29FB6,
               0x7903FE1008B8BC99A41AE9E95628BC64F2F1B20C2D7E9F5177A3C294D4462299)
        r = 0xEFD48B2AACB6A8FD1140DD9CD45E81D69D2C877B56AAF991C34D0EA84EAF3716
        s = 0xF7CB1C942D657C41D436C7A1B6E29F65F3E900DBB9AFF4064DC4AB2F843ACDA8
        self.assertTrue(F.ecdsa_p256_verify(pub, hashlib.sha256(b"sample").digest(), r, s))
        self.assertFalse(F.ecdsa_p256_verify(pub, hashlib.sha256(b"sample").digest(), r, s + 1))

    def test_cross_check_with_cryptography_when_installed(self):
        try:
            from cryptography.hazmat.primitives import hashes, serialization
            from cryptography.hazmat.primitives.asymmetric import ec
        except ImportError:
            self.skipTest("cryptography not installed")
        for i in range(5):
            k = ec.generate_private_key(ec.SECP256R1())
            m = b"row,%d\n" % i
            sig = k.sign(m, ec.ECDSA(hashes.SHA256()))
            pem = k.public_key().public_bytes(serialization.Encoding.PEM,
                                              serialization.PublicFormat.SubjectPublicKeyInfo)
            pt, _ = F.read_public_key(pem)
            r, s = F.read_signature(sig)
            self.assertTrue(F.ecdsa_p256_verify(pt, hashlib.sha256(m).digest(), r, s))

    def test_nvidia_key_of_2026_12_14_reads(self):
        _, der = F.read_public_key(NVIDIA_PEM_2026_12_14)
        self.assertEqual(F.digest(der),
                         "sha256:4ca6645978f11eff37a1a959274d086625abbbff5352f2684cac5974982cacea")

    def test_compressed_point_reads(self):
        x, y = X.public_point(X.TEST_KEY)
        self.assertEqual(F._decode_point(bytes([2 + (y & 1)]) + x.to_bytes(32, "big")), (x, y))

    def test_key_not_on_curve_refused(self):
        pem = X.public_pem(X.TEST_KEY)
        der = bytearray(base64.b64decode(b"".join(pem.split(b"\n")[1:-2])))
        der[-1] ^= 1
        bad = b"-----BEGIN PUBLIC KEY-----\n" + base64.b64encode(bytes(der)) + b"\n-----END PUBLIC KEY-----\n"
        with self.assertRaises(F.Refused):
            F.read_public_key(bad)

    def test_signature_with_trailing_bytes_refused(self):
        with self.assertRaises(ValueError):
            F.read_signature(OPENSSL_SIG + b"\x00")


class Report(unittest.TestCase):
    def test_met_and_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Run(tmp)
            self.assertEqual(run.main()[0], 0)
            ev, rc = run.evaluation(), run.receipt()
            self.assertEqual(ev["outcome"], "met")
            self.assertEqual(ev["tally"]["gpus_meeting"], 32)
            self.assertEqual(ev["instrument"]["signature"], "verified")
            self.assertEqual(rc["evidence_type"], "accelerator_attestation")
            self.assertEqual(rc["raw_evidence_digest"], F.digest(run.csv))
            self.assertEqual(rc["normalized_evidence_digest"], F.digest((run.out / "evaluation.json").read_bytes()))
            self.assertEqual(rc["source_signature_ref"], "")

    def test_outputs_are_canonical(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Run(tmp)
            run.main()
            for name in ("evaluation.json", "evidence_receipt.json"):
                b = (run.out / name).read_bytes()
                self.assertEqual(b, F.canonical_bytes(json.loads(b)))

    def test_check_matches_and_detects_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Run(tmp)
            run.main()
            self.assertEqual(run.main("check")[0], 0)
            p = run.out / "evaluation.json"
            p.write_bytes(p.read_bytes().replace(b'"met"', b'"not-met"'))
            self.assertEqual(run.main("check")[0], 1)

    def test_convert_refuses_non_empty_out(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Run(tmp)
            run.main()
            self.assertEqual(run.main()[0], 2)

    def test_directory_report_reads(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Run(tmp, as_dir=True)
            self.assertEqual(run.main()[0], 0)

    def test_location_column_is_not_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Run(tmp)
            run.main()
            ev = (run.out / "evaluation.json").read_bytes()
            self.assertNotIn(b"Testville", ev)
            self.assertNotIn(b"Location", ev)

    def test_tampered_csv_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            rows = [X.node_row(i) for i in range(1, 5)]
            good = X.csv_bytes(rows)
            run = Run(tmp, csv_data=good.replace(b",7,", b",8,").replace(b"node-004,gpu-004", b"node-004,gpu-099"),
                      bundle_data=X.bundle(good))
            code, err = run.main()
            self.assertEqual(code, 2)
            self.assertIn("messageDigest differs", err)

    def test_signature_alone_tampered_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            csv_data = X.csv_bytes([X.node_row(i) for i in range(1, 5)])
            b = json.loads(X.bundle(csv_data))
            del b["messageSignature"]["messageDigest"]
            other = X.csv_bytes([X.node_row(i, gpus=7) for i in range(1, 5)])
            b["messageSignature"]["signature"] = base64.b64encode(X.sign(X.TEST_KEY, other)).decode()
            run = Run(tmp, csv_data=csv_data, bundle_data=json.dumps(b).encode())
            code, err = run.main()
            self.assertEqual(code, 2)
            self.assertIn("does not verify", err)

    def test_wrong_key_refused_by_pin(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Run(tmp, key_pem=X.public_pem(X.TEST_KEY + 1))
            code, err = run.main()
            self.assertEqual(code, 2)
            self.assertIn("fingerprint", err)

    def test_signed_by_other_key_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            csv_data = X.csv_bytes([X.node_row(i) for i in range(1, 5)])
            run = Run(tmp, csv_data=csv_data, bundle_data=X.bundle(csv_data, priv=X.TEST_KEY + 7))
            code, err = run.main()
            self.assertEqual(code, 2)
            self.assertIn("does not verify", err)

    def test_dsse_bundle_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            csv_data = X.csv_bytes([X.node_row(1)])
            b = json.loads(X.bundle(csv_data))
            b["dsseEnvelope"] = b.pop("messageSignature")
            run = Run(tmp, csv_data=csv_data, bundle_data=json.dumps(b).encode())
            self.assertEqual(run.main()[0], 2)

    def test_unknown_media_type_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            csv_data = X.csv_bytes([X.node_row(1)])
            run = Run(tmp, csv_data=csv_data, bundle_data=X.bundle(csv_data, media_type="application/json"))
            self.assertEqual(run.main()[0], 2)

    def test_extra_zip_member_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Run(tmp, extra={"notes.txt": b"x"})
            code, err = run.main()
            self.assertEqual(code, 2)
            self.assertIn("exactly one", err)

    def test_zip_path_outside_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Run(tmp, extra={"../evil.csv": b"x"})
            self.assertEqual(run.main()[0], 2)

    def test_unverified_tlog_and_timestamps_are_counted(self):
        with tempfile.TemporaryDirectory() as tmp:
            csv_data = X.csv_bytes([X.node_row(i) for i in range(1, 5)])
            b = json.loads(X.bundle(csv_data))
            b["verificationMaterial"]["tlogEntries"] = [{"logIndex": "1"}]
            b["verificationMaterial"]["timestampVerificationData"] = {"rfc3161Timestamps": [{"signedTimestamp": "AA=="}]}
            run = Run(tmp, csv_data=csv_data, bundle_data=json.dumps(b).encode())
            self.assertEqual(run.main()[0], 0)
            inst = run.evaluation()["instrument"]
            self.assertEqual((inst["tlog_entries_not_verified"], inst["rfc3161_timestamps_not_verified"]), (1, 1))


class Terms(unittest.TestCase):
    def test_missing_key_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = X.terms()
            del t["enrolled_by"]
            self.assertEqual(Run(tmp, terms=t).main()[0], 2)

    def test_float_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Run(tmp)
            run.terms.write_text(run.terms.read_text().replace('"gpus_per_node": 8', '"gpus_per_node": 8.0'))
            self.assertEqual(run.main()[0], 2)

    def test_column_absent_from_header_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = X.terms()
            t["columns"]["gpu_count"] = "GPUs"
            code, err = Run(tmp, terms=t).main()
            self.assertEqual(code, 2)
            self.assertIn("no column 'GPUs'", err)

    def test_unpinned_key_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(Run(tmp, terms=X.terms(signing_key_spki_sha256="")).main()[0], 2)

    def test_attestation_terms_need_the_column(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = X.terms()
            t["columns"]["attestation"] = ""
            self.assertEqual(Run(tmp, terms=t).main()[0], 2)


class Evaluation(unittest.TestCase):
    def outcome(self, rows, **terms_change):
        with tempfile.TemporaryDirectory() as tmp:
            run = Run(tmp, rows=rows, terms=X.terms(**terms_change))
            code, err = run.main()
            self.assertEqual(code, 0, err)
            return run.evaluation()

    def test_short_node_is_not_met(self):
        ev = self.outcome([X.node_row(1), X.node_row(2), X.node_row(3), X.node_row(4, gpus=7)])
        self.assertEqual(ev["outcome"], "not-met")
        self.assertEqual(ev["tally"]["gpus_meeting"], 24)
        self.assertIn("gpu-count:7-of-8", ev["nodes"][3]["node_findings"])

    def test_short_node_met_under_lower_minimum(self):
        ev = self.outcome([X.node_row(1), X.node_row(2), X.node_row(3), X.node_row(4, gpus=7)], minimum_gpus=24)
        self.assertEqual(ev["outcome"], "met")

    def test_absent_node(self):
        ev = self.outcome([X.node_row(1), X.node_row(2), X.node_row(3)])
        self.assertIn("absent-from-report", ev["nodes"][3]["node_findings"])
        self.assertEqual(ev["outcome"], "not-met")

    def test_duplicate_node_rows(self):
        ev = self.outcome([X.node_row(1), X.node_row(1), X.node_row(2), X.node_row(3), X.node_row(4)])
        self.assertIn("listed-2-times", ev["nodes"][0]["node_findings"])

    def test_pending_attestation_is_incomplete(self):
        ev = self.outcome([X.node_row(1), X.node_row(2, attestation="Pending"), X.node_row(3), X.node_row(4)])
        self.assertEqual(ev["outcome"], "incomplete")

    def test_failed_attestation_fails_node(self):
        ev = self.outcome([X.node_row(1), X.node_row(2, attestation="Verification Failed"), X.node_row(3),
                           X.node_row(4)])
        self.assertIn("attestation-not-accepted", ev["nodes"][1]["node_findings"])
        self.assertEqual(ev["outcome"], "not-met")

    def test_firmware_check(self):
        ev = self.outcome([X.node_row(1, firmware="Failed"), X.node_row(2), X.node_row(3), X.node_row(4)])
        self.assertIn("firmware-check-not-accepted", ev["nodes"][0]["node_findings"])

    def test_gpu_type(self):
        ev = self.outcome([X.node_row(1, gpu_type="NVIDIA-H100-PCIE"), X.node_row(2), X.node_row(3), X.node_row(4)])
        self.assertIn("gpu-type-differs", ev["nodes"][0]["node_findings"])

    def test_enrolled_after_terms(self):
        ev = self.outcome([X.node_row(1, enrolled="2026-12-03T00:00:00Z"), X.node_row(2), X.node_row(3),
                           X.node_row(4)])
        self.assertIn("enrolled-after-terms", ev["nodes"][0]["node_findings"])

    def test_removed_within_period(self):
        ev = self.outcome([X.node_row(1, removed="2026-12-20T00:00:00Z"), X.node_row(2), X.node_row(3),
                           X.node_row(4)])
        self.assertIn("removed-before-terms", ev["nodes"][0]["node_findings"])

    def test_removed_after_period_counts(self):
        ev = self.outcome([X.node_row(1, removed="2027-01-05T00:00:00Z"), X.node_row(2), X.node_row(3),
                           X.node_row(4)])
        self.assertEqual(ev["outcome"], "met")

    def test_expected_serials(self):
        expected = {"node-002": [f"1652002{g:05d}" for g in range(7)] + ["1652002XXXXX"]}
        ev = self.outcome([X.node_row(i) for i in range(1, 5)], expected_serials=expected)
        n2 = ev["nodes"][1]
        self.assertEqual(n2["report_row"]["serials_missing"], ["1652002XXXXX"])
        self.assertEqual(n2["report_row"]["serials_not_in_terms"], ["165200200007"])
        self.assertIn("serials-missing:1", n2["node_findings"])

    def test_serial_on_two_nodes_is_a_finding(self):
        r1 = X.node_row(1)
        r2 = X.node_row(2)
        r2[4] = r1[4]
        ev = self.outcome([r1, r2, X.node_row(3), X.node_row(4)])
        self.assertTrue(any(f["code"] == "serial-on-two-nodes" for f in ev["findings"]))

    def test_rows_outside_subject_counted(self):
        ev = self.outcome([X.node_row(i) for i in range(1, 7)])
        self.assertEqual(ev["nodes_outside_subject"], 2)
        self.assertEqual(ev["outcome"], "met")


class Schema(unittest.TestCase):
    def test_receipt_validates_against_deposited_schema(self):
        try:
            import jsonschema
        except ImportError:
            self.skipTest("jsonschema not installed")
        root = Path(os.environ.get("SQCD1_SCHEMAS", Path(__file__).resolve().parents[2] / "sqcd1-schemas"))
        schema_path = root / "evidence_receipt.schema.json"
        if not schema_path.is_file():
            self.skipTest("deposited schema not found")
        with tempfile.TemporaryDirectory() as tmp:
            run = Run(tmp)
            run.main()
            jsonschema.validate(run.receipt(), json.loads(schema_path.read_text()))


if __name__ == "__main__":
    unittest.main()
