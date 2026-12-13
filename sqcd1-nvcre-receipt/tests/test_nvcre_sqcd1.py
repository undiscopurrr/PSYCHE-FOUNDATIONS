# SPDX-License-Identifier: MIT
# Copyright (c) 2026 PSYCHE
"""Run with: python3 -m unittest discover -s tests   (from the folder holding nvcre_sqcd1.py).
The receipt is checked against the deposited SQCD-1 evidence_receipt schema when jsonschema is installed and
the schema is found at ../sqcd1-schemas/ or under $SQCD1_SCHEMAS."""
import contextlib
import copy
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import nvcre_sqcd1 as tool  # noqa: E402
import fixture  # noqa: E402

FLAGS = ["--case-id", "SYN-CASE-1", "--claim-ref", "SYN-F1-R07", "--source-identity", "syn-provider/acceptance",
         "--captured-at", "2026-12-13T09:00:00Z", "--nvcre-version", "v0.15.0"]
NVCRE_EMPTY_TRUNCATION_SHA256 = "34c5e03f3b664051fd27259a2d27bfdf290c92422d8daa11fe745f338d42a103"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def bundle(self, spec=None, edit=None, name="bundle"):
        return fixture.write_bundle(self.dir / name, spec, edit)

    def terms(self, change=None, name="terms.json"):
        t = fixture.example_terms()
        if change:
            change(t)
        p = self.dir / name
        p.write_text(json.dumps(t), encoding="utf-8")
        return p

    def run_tool(self, cmd, bundle, terms, out, flags=FLAGS):
        err, outp = io.StringIO(), io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(outp):
            code = tool.main([cmd, str(bundle), str(terms), str(out)] + flags)
        return code, outp.getvalue(), err.getvalue()

    def convert(self, spec=None, terms_change=None, edit=None, out="out"):
        b = self.bundle(spec, edit, name=f"bundle-{out}")
        t = self.terms(terms_change, name=f"terms-{out}.json")
        code, o, e = self.run_tool("convert", b, t, self.dir / out)
        ev = json.loads((self.dir / out / "evaluation.json").read_bytes()) if code == 0 else None
        return code, ev, e


class TestFixtureMatchesNvcreLayout(Base):
    def test_empty_truncation_file_has_the_digest_nvcre_records(self):
        b = self.bundle()
        self.assertEqual(hashlib.sha256((b / "truncation.json").read_bytes()).hexdigest(), NVCRE_EMPTY_TRUNCATION_SHA256)


class TestCanonical(Base):
    def test_bytes(self):
        self.assertEqual(tool.canonical_bytes({"b": 1, "a": "é\u007f", "c": [True, None, 0]}),
                         b'{"a":"\\u00e9\\u007f","b":1,"c":[true,null,0]}')

    def test_float_has_no_canonical_form(self):
        with self.assertRaises(tool.Refused):
            tool.canonical_bytes({"a": 1.5})

    def test_micro(self):
        from decimal import Decimal
        self.assertEqual(tool.to_micro(Decimal("1460.00"), "x"), 1_460_000_000)
        self.assertEqual(tool.busbw_micro("412.37 GB/s", "x"), 412_370_000)
        with self.assertRaises(tool.Refused):
            tool.to_micro(Decimal("1.0000001"), "x")
        with self.assertRaises(tool.Refused):
            tool.busbw_micro("412.37GB/s", "x")


class TestConvert(Base):
    def test_min_statistic_counts_the_dip(self):
        code, ev, _ = self.convert()
        self.assertEqual(code, 0)
        self.assertEqual(ev["tally"], {"subject_nodes": 4, "gpus_contracted": 16, "gpus_meeting": 15, "minimum_gpus": 16})
        self.assertEqual(ev["outcome"], "not-met")
        n3 = [n for n in ev["nodes"] if n["node"] == "syn-node-03"][0]
        dip = [g for g in n3["gpus"] if g["index"] == 2][0]["readings"][0]
        self.assertEqual((dip["value_micro"], dip["samples"], dip["meets"]), (1_388_500_000, 3, False))
        self.assertEqual(ev["reports"][0]["result"], "PASSED")

    def test_minimum_quantity(self):
        code, ev, _ = self.convert(terms_change=lambda t: t.update(minimum_gpus=15))
        self.assertEqual((code, ev["outcome"], ev["tally"]["gpus_meeting"]), (0, "met", 15))

    def test_max_statistic(self):
        code, ev, _ = self.convert(terms_change=lambda t: t["component_floors"][0].update(statistic="max"))
        self.assertEqual((ev["outcome"], ev["tally"]["gpus_meeting"]), ("met", 16))

    def test_deterministic_and_receipt_names_evaluation(self):
        self.convert(out="a")
        self.convert(out="b")
        a, b = self.dir / "a", self.dir / "b"
        for name in ("evaluation.json", "evidence_receipt.json"):
            self.assertEqual((a / name).read_bytes(), (b / name).read_bytes())
        rc = json.loads((a / "evidence_receipt.json").read_bytes())
        ev_bytes = (a / "evaluation.json").read_bytes()
        self.assertEqual(rc["normalized_evidence_digest"], "sha256:" + hashlib.sha256(ev_bytes).hexdigest())
        self.assertEqual(rc["raw_evidence_digest"],
                         "sha256:" + hashlib.sha256((self.dir / "bundle-a" / "manifest.json").read_bytes()).hexdigest())
        self.assertEqual(tool.canonical_bytes(json.loads(ev_bytes)), ev_bytes)
        self.assertEqual(rc["source_signature_ref"], "")

    def test_receipt_validates_against_deposited_schema(self):
        try:
            import jsonschema
        except ImportError:
            self.skipTest("jsonschema not installed")
        cands = [Path(os.environ.get("SQCD1_SCHEMAS", "")) / "evidence_receipt.schema.json",
                 HERE.parent.parent / "sqcd1-schemas" / "evidence_receipt.schema.json"]
        path = next((p for p in cands if p.is_file()), None)
        if path is None:
            self.skipTest("deposited schema not found")
        self.convert()
        rc = json.loads((self.dir / "out" / "evidence_receipt.json").read_bytes())
        jsonschema.validate(rc, json.loads(path.read_bytes()))

    def test_check(self):
        b, t, out = self.bundle(), self.terms(), self.dir / "chk"
        self.assertEqual(self.run_tool("convert", b, t, out)[0], 0)
        self.assertEqual(self.run_tool("check", b, t, out)[0], 0)
        ev = out / "evaluation.json"
        ev.write_bytes(ev.read_bytes().replace(b'"gpus_meeting":15', b'"gpus_meeting":16'))
        code, o, _ = self.run_tool("check", b, t, out)
        self.assertEqual(code, 1)
        self.assertIn("DIFFERS  evaluation.json", o)

    def test_out_dir_must_be_empty(self):
        b, t, out = self.bundle(), self.terms(), self.dir / "full"
        out.mkdir()
        (out / "x").write_text("x")
        self.assertEqual(self.run_tool("convert", b, t, out)[0], 2)


class TestNodeAndGroup(Base):
    def test_excluded_node_counts_zero(self):
        spec = fixture.example_spec()
        spec["report"]["excludedNodes"] = ["syn-node-04"]
        code, ev, _ = self.convert(spec, terms_change=lambda t: t.update(minimum_gpus=0))
        n4 = [n for n in ev["nodes"] if n["node"] == "syn-node-04"][0]
        self.assertIn("excluded-by-nvcre", n4["node_findings"])
        self.assertEqual((n4["gpus_meeting"], ev["tally"]["gpus_meeting"]), (0, 11))

    def test_group_below_floor_fails_its_nodes(self):
        code, ev, _ = self.convert(terms_change=lambda t: t["group_busbw_floors"][0].update(floor_micro=450_000_000))
        self.assertEqual((ev["tally"]["gpus_meeting"], ev["outcome"]), (0, "not-met"))

    def test_failed_category(self):
        spec = fixture.example_spec()
        spec["report"]["categories"][0]["status"] = "Failed"
        spec["report"]["result"] = "FAILED"
        code, ev, _ = self.convert(spec, terms_change=lambda t: t.update(minimum_gpus=0))
        self.assertEqual(ev["outcome"], "not-met")
        self.assertEqual({f["code"] for f in ev["findings"]}, {"result-not-accepted", "category-not-succeeded"})

    def test_missing_gpu(self):
        spec = fixture.example_spec()
        spec["components"][0]["rows"] = [r for r in spec["components"][0]["rows"] if "GPU-SYN-0103" not in r]
        code, ev, _ = self.convert(spec, terms_change=lambda t: t.update(minimum_gpus=0))
        n1 = ev["nodes"][0]
        self.assertIn("components-read:3-of-4", n1["node_findings"])
        self.assertEqual(n1["gpus_meeting"], 0)


class TestIncomplete(Base):
    def outcome(self, spec, change=None):
        code, ev, e = self.convert(spec, terms_change=change)
        self.assertEqual(code, 0, e)
        return ev["outcome"], {i["code"] for i in ev["incomplete"]}

    def test_not_final(self):
        spec = fixture.example_spec()
        spec["components"][0]["final"] = False
        self.assertEqual(self.outcome(spec), ("incomplete", {"component-set-not-final"}))

    def test_truncated(self):
        spec = fixture.example_spec()
        spec["components"][0]["truncatedRowCount"] = 2
        spec["truncations"] = [{"domain": "compute", "variant": "cutlass-gemm", "reason": "LogPaginated", "count": 2}]
        self.assertEqual(self.outcome(spec), ("incomplete", {"rows-truncated"}))

    def test_running(self):
        spec = fixture.example_spec()
        spec["report"]["result"] = "RUNNING"
        self.assertEqual(self.outcome(spec)[0], "incomplete")

    def test_provisional(self):
        spec = fixture.example_spec()
        spec["report"]["categories"][1]["groupBandwidth"][0]["provisional"] = True
        self.assertEqual(self.outcome(spec), ("incomplete", {"bandwidth-provisional"}))

    def test_category_absent(self):
        spec = fixture.example_spec()
        del spec["report"]["categories"][1]
        self.assertIn("category-absent", self.outcome(spec)[1])


class TestRefusals(Base):
    def refused(self, mutate=None, edit=None, terms_change=None, flags=FLAGS):
        b = self.bundle(edit=edit, name="r")
        if mutate:
            mutate(b)
        t = self.terms(terms_change, name="tr.json")
        code, _, err = self.run_tool("convert", b, t, self.dir / "rout", flags)
        self.assertEqual(code, 2, err)
        self.assertFalse((self.dir / "rout").exists())
        return err

    def test_missing_manifest(self):
        self.assertIn("no manifest.json", self.refused(lambda b: (b / "manifest.json").unlink()))

    def test_unknown_format(self):
        self.refused(edit=lambda m: m.update(formatVersion=2))

    def test_wrong_count(self):
        self.assertIn("fileCount differs", self.refused(edit=lambda m: m.update(fileCount=m["fileCount"] + 1)))

    def test_edited_in_place(self):
        def edit(b):
            p = b / "results.json"
            p.write_bytes(p.read_bytes().replace(b"412.37", b"492.37"))
        self.assertIn("differs from its manifest entry", self.refused(edit))

    def test_unlisted_file(self):
        self.assertIn("not in manifest.json", self.refused(lambda b: (b / "junit.xml").write_text("x")))

    def test_deleted_file(self):
        self.assertIn("not on disk", self.refused(lambda b: (b / "truncation.json").unlink()))

    def test_manifest_lists_itself(self):
        def edit(m):
            m["files"].append({"path": "manifest.json", "sha256": "0" * 64, "bytes": 0})
            m["fileCount"] += 1
        self.refused(edit=edit)

    def test_path_escapes(self):
        def edit(m):
            m["files"][0]["path"] = "../results.json"
        self.assertIn("not inside the bundle", self.refused(edit=edit))

    def test_link(self):
        def mutate(b):
            os.symlink(b / "results.json", b / "components" / "link.ndjson")
        self.assertIn("is a link", self.refused(mutate))

    def test_other_row_format(self):
        def mutate(b):
            p = b / "schema" / "component-row.schema.json"
            s = json.loads(p.read_bytes())
            s["properties"]["temperature"] = {"type": "number"}
            p.write_bytes(fixture.indent(s))
            m = json.loads((b / "manifest.json").read_bytes())
            for f in m["files"]:
                if f["path"] == "schema/component-row.schema.json":
                    f["sha256"] = hashlib.sha256(p.read_bytes()).hexdigest()
                    f["bytes"] = len(p.read_bytes())
            (b / "manifest.json").write_bytes(fixture.indent(m))
        self.assertIn("row format other than", self.refused(mutate))

    def test_float_in_terms(self):
        b = self.bundle(name="rf")
        p = self.dir / "tf.json"
        p.write_text(json.dumps(fixture.example_terms()).replace("1400000000", "1400.5"), encoding="utf-8")
        code, _, err = self.run_tool("convert", b, p, self.dir / "rfout")
        self.assertEqual(code, 2)
        self.assertIn("is not an integer", err)

    def test_terms_extra_key(self):
        self.refused(terms_change=lambda t: t.update(tolerance=5))

    def test_captured_at_format(self):
        flags = list(FLAGS)
        flags[flags.index("--captured-at") + 1] = "2026-12-13 09:00"
        self.refused(flags=flags)

    def test_row_value_finer_than_micro(self):
        spec = fixture.example_spec()
        spec["components"][0]["rows"][0] = spec["components"][0]["rows"][0].replace('"value":1457.25', '"value":1457.2500001')
        b = fixture.write_bundle(self.dir / "fine", spec)
        code, _, err = self.run_tool("convert", b, self.terms(name="tfine.json"), self.dir / "fineout")
        self.assertEqual(code, 2, err)
        self.assertIn("finer than one millionth", err)


if __name__ == "__main__":
    unittest.main()
