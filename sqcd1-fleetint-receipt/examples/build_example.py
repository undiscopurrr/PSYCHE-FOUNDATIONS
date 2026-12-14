# SPDX-License-Identifier: MIT
# Copyright (c) 2026 PSYCHE
"""Write the synthetic example: a signed inventory report for four nodes of eight H100s, signed with the
test key (not NVIDIA's), the terms, and the converter's output.

    python3 examples/build_example.py
"""
import json
import shutil
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tests"))
import fixture as X  # noqa: E402
import fleetint_sqcd1 as F  # noqa: E402

rows = [X.node_row(1), X.node_row(2), X.node_row(3), X.node_row(4, gpus=7)]
csv_data = X.csv_bytes(rows)
bundle_data = X.bundle(csv_data)

report = HERE / "synthetic-inventory-report.zip"
with zipfile.ZipFile(report, "w", zipfile.ZIP_DEFLATED) as z:
    for name, data in (("inventory-report.csv", csv_data), ("inventory-report.csv.sig.bundle", bundle_data)):
        info = zipfile.ZipInfo(name, date_time=(2026, 12, 14, 0, 0, 0))
        info.compress_type = zipfile.ZIP_DEFLATED
        info.external_attr = 0o644 << 16
        z.writestr(info, data)
(HERE / "test-key.pem").write_bytes(X.public_pem(X.TEST_KEY))
(HERE / "terms.json").write_text(json.dumps(X.terms(), indent=2) + "\n")

out = HERE / "out"
if out.exists():
    shutil.rmtree(out)
sys.exit(F.main(["convert", str(report), str(HERE / "test-key.pem"), str(HERE / "terms.json"), str(out),
                 "--case-id", "CASE-EXAMPLE-1", "--claim-ref", "F1-EXAMPLE-1",
                 "--source-identity", "id:example-operator-key", "--captured-at", "2026-12-14T09:00:00Z"]))
