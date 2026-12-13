# SPDX-License-Identifier: MIT
# Copyright (c) 2026 PSYCHE
"""Write the synthetic example: a bundle, the terms, and the two files the converter makes from them.
Run from the folder holding nvcre_sqcd1.py:  python3 examples/build_example.py"""
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
import fixture  # noqa: E402
import nvcre_sqcd1  # noqa: E402

EX = ROOT / "examples"
for d in ("synthetic-bundle", "out"):
    shutil.rmtree(EX / d, ignore_errors=True)
fixture.write_bundle(EX / "synthetic-bundle")
(EX / "terms.json").write_text(json.dumps(fixture.example_terms(), indent=2) + "\n", encoding="utf-8")
sys.exit(nvcre_sqcd1.main(["convert", str(EX / "synthetic-bundle"), str(EX / "terms.json"), str(EX / "out"),
                           "--case-id", "SYN-CASE-1", "--claim-ref", "SYN-F1-R07",
                           "--source-identity", "syn-provider/acceptance",
                           "--captured-at", "2026-12-13T09:00:00Z", "--nvcre-version", "v0.15.0"]))
