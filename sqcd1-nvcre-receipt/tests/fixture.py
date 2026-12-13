# SPDX-License-Identifier: MIT
# Copyright (c) 2026 PSYCHE
"""Synthetic NVCRE result bundles in the version-1 layout, for the tests and the example.

Every name and number here is synthetic. The layout follows NVCRE's ADR-090 and pkg/bundle: results.json,
components/*.ndjson, truncation.json, schema/component-row.schema.json, and manifest.json written last
with a sha256 and byte count per file, sorted by path. JSON is indented by two spaces with a final newline,
as Go's json.MarshalIndent output is written there; the empty truncation file this produces has the
SHA-256 that NVCRE's own test data records for it.
"""
import copy
import hashlib
import json
from pathlib import Path

NODES = ["syn-node-01", "syn-node-02", "syn-node-03", "syn-node-04"]
RACK = "SYN-R07"
CERT = "syn-cert-1"


def indent(obj) -> bytes:
    return (json.dumps(obj, indent=2) + "\n").encode("utf-8")


def row_schema() -> bytes:
    """A schema stating the version-1 row fields, written for these tests."""
    t = {"node": "string", "componentID": "string", "index": "integer", "name": "string", "value": "number",
         "unit": "string", "sample": "integer", "timestamp": "string", "outcome": "string"}
    return indent({"type": "object", "additionalProperties": False,
                   "required": ["node", "componentID", "index", "name", "value"],
                   "properties": {k: {"type": v} for k, v in t.items()}})


def gemm_samples():
    """Three samples per GPU, four GPUs per node. One GPU on syn-node-03 dips below 1,400 TFLOPS once."""
    out = {}
    for n_i, node in enumerate(NODES, start=1):
        for g in range(4):
            base = 1455 + n_i * 2 + g
            vals = [f"{base + 0.25:.2f}", f"{base + 6.50:.2f}", f"{base + 3.75:.2f}"]
            if node == "syn-node-03" and g == 2:
                vals = ["1462.25", "1388.50", "1459.75"]
            out[(node, f"GPU-SYN-{n_i:02d}{g:02d}", g)] = vals
    return out


def example_spec():
    rows = []
    for (node, cid, idx), vals in gemm_samples().items():
        for s, v in enumerate(vals):
            rows.append('{"node":"%s","componentID":"%s","index":%d,"name":"achievedTFLOPS","value":%s,'
                        '"unit":"TFLOPS","sample":%d}' % (node, cid, idx, v, s))
    report = {
        "name": CERT, "platform": "onprem", "gpu": "SYNTHETIC", "totalNodes": 4,
        "categories": [
            {"domain": "compute", "variant": "cutlass-gemm", "status": "Succeeded"},
            {"domain": "communication", "variant": "nccl-all-reduce", "status": "Succeeded",
             "groupBandwidth": [{"groupName": "group-0", "nodes": list(NODES), "busBW": "412.37 GB/s",
                                 "belowMin": False, "failed": False}]},
        ],
        "failedNodes": [], "result": "PASSED",
        "nodeResults": [{"name": n, "group": "group-0", "rack": RACK, "status": "Passed"} for n in NODES],
    }
    return {
        "report": report,
        "components": [{"scope": CERT, "domain": "compute", "variant": "cutlass-gemm",
                        "file": f"{CERT}-compute-cutlass-gemm-wf0.ndjson", "rows": rows,
                        "shardCount": 1, "final": True, "truncatedRowCount": 0}],
        "truncations": [],
    }


def example_terms():
    return {
        "terms_format": "psyche.nvcre-acceptance-terms/1",
        "terms_id": "SYN-T-1",
        "agreement_clause": "Synthetic Order 1, acceptance test clause",
        "subject_id": RACK,
        "nodes": list(NODES),
        "gpus_per_node": 4,
        "minimum_gpus": 16,
        "accept_results": ["PASSED"],
        "required_categories": [{"domain": "compute", "variant": "cutlass-gemm"},
                                {"domain": "communication", "variant": "nccl-all-reduce"}],
        "component_floors": [{"domain": "compute", "variant": "cutlass-gemm", "name": "achievedTFLOPS",
                              "unit": "TFLOPS", "statistic": "min", "floor_micro": 1_400_000_000}],
        "group_busbw_floors": [{"domain": "communication", "variant": "nccl-all-reduce",
                                "floor_micro": 400_000_000}],
        "require_final": True,
        "max_truncated_rows": 0,
        "allow_provisional": False,
    }


def write_bundle(root: Path, spec=None, manifest_edit=None):
    """Write a bundle and return its root. manifest_edit(manifest) may alter the manifest before it is written."""
    spec = copy.deepcopy(spec or example_spec())
    root.mkdir(parents=True, exist_ok=True)
    files, comps = {}, []
    files["results.json"] = indent(spec["report"])
    for c in spec["components"]:
        rel = "components/" + c["file"]
        files[rel] = ("\n".join(c["rows"]) + "\n").encode("utf-8") if c["rows"] else b""
        entry = {"scope": c["scope"], "domain": c["domain"], "variant": c["variant"], "path": rel,
                 "shardCount": c["shardCount"], "rowCount": len(c["rows"]), "final": c["final"]}
        if c.get("truncatedRowCount"):
            entry["truncatedRowCount"] = c["truncatedRowCount"]
        comps.append(entry)
    files["truncation.json"] = indent({"formatVersion": 1, "truncations": spec["truncations"]})
    files["schema/component-row.schema.json"] = row_schema()
    for rel, b in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b)
    manifest = {"formatVersion": 1, "fileCount": len(files),
                "files": [{"path": rel, "sha256": hashlib.sha256(b).hexdigest(), "bytes": len(b)}
                          for rel, b in sorted(files.items())],
                "components": comps}
    if manifest_edit:
        manifest_edit(manifest)
    (root / "manifest.json").write_bytes(indent(manifest))
    return root
