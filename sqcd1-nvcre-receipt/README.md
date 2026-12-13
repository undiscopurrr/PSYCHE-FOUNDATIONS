# NVCRE result bundle to SQCD-1 evidence receipt

`nvcre_sqcd1.py` reads the result bundle that NVIDIA's Cluster Readiness Engine (NVCRE) writes with
`--results-bundle`, applies the acceptance terms the two parties fixed before the test, and writes two files:
`evaluation.json`, and an evidence receipt under the `evidence_receipt` schema deposited with SQCD-1
Version 1.2 (Annex 5). It needs nothing beyond the Python standard library and was tested with Python 3.13. MIT licence (`LICENSE`).

```
python3 nvcre_sqcd1.py convert BUNDLE_DIR terms.json OUT_DIR \
    --case-id CASE --claim-ref CLAIM --source-identity ID \
    --captured-at 2026-12-13T09:00:00Z --nvcre-version v0.15.0
python3 nvcre_sqcd1.py check BUNDLE_DIR terms.json OUT_DIR  (same flags)
```

`check` recomputes both files from the bundle and the terms and compares them with the files in `OUT_DIR`
byte for byte. Exit code 0 means written or identical, 1 means a file differs, 2 means the input was refused.

## The bundle

NVCRE added the bundle in v0.12.0 (16 November 2026): `results.json`, the per-GPU result rows as NDJSON
under `components/`, `truncation.json`, `schema/component-row.schema.json`, and `manifest.json`, written
last, with a SHA-256 and a byte count for every other file. This tool reads layout version 1 only. It
refuses the bundle when the manifest is missing or names another layout version, when the file count
disagrees, when a listed path leaves the directory or names the manifest itself, when a file on disk is
unlisted or a listed file is missing, when a digest or size differs, when any entry is a link, and when the
row schema states fields other than the nine of version 1.

A manifest shows that the files are the ones the writer hashed. It names neither the party that ran the test
nor the time it ran. `results.json` carries no run time and no NVCRE version. The receipt therefore takes the
version from the filer (`--nvcre-version`), and `captured_at` is the time the filer claims (SQCD-1 E1).

## The terms

One JSON object, `terms_format` `psyche.nvcre-acceptance-terms/1`, every key present and every number an
integer. The parties fix it before the test; the evaluation names it by its canonical digest.

| Key | Meaning |
|---|---|
| `terms_id`, `agreement_clause`, `subject_id` | which terms, the clause of the agreement they implement, the rack or delivery group |
| `nodes` | the node names that make up the subject |
| `gpus_per_node`, `minimum_gpus` | GPUs contracted per node; the fewest GPUs meeting the terms for the outcome `met` |
| `accept_results` | the values of NVCRE's `result` field the parties accept, for example `["PASSED"]` |
| `required_categories` | the NVCRE categories that must be present, each `{domain, variant}` |
| `component_floors` | per-GPU floors on result rows: `name`, `unit`, `statistic` (`min` over the samples, or `max`), `floor_micro` |
| `group_busbw_floors` | floors on the bus bandwidth NVCRE reports per node group, in millionths of GB/s |
| `require_final`, `max_truncated_rows`, `allow_provisional` | how much incompleteness the parties tolerate |

The bus bandwidth a group floor is compared with is the group figure `results.json` carries, the value at
the largest message size. NVCRE's own threshold check takes the maximum across message sizes; NVCRE issue
#472, open since 10 October 2026, records the difference. Terms that set a bandwidth floor should name
which of the two figures the agreement means.

## The evaluation

For each node of the subject the evaluation lists every GPU NVCRE measured, the statistic over its samples,
the floor, and whether it meets the floor; the node's own findings (absent from the report, excluded by NVCRE,
listed as failed, a group below its bandwidth floor, fewer GPUs read than contracted); and the GPUs it
contributes. A node with any finding contributes none. Values are integers in millionths of NVCRE's units:
1460.00 TFLOPS is `1460000000`.

`outcome` is one of three values:

- `incomplete`: the bundle cannot decide the terms. A required category is absent, a component set is not
  final, more rows were lost than the terms allow, a bandwidth figure is provisional, or a report is still
  `RUNNING`.
- `not-met`: an NVCRE result the terms do not accept, a required category that did not succeed, or fewer
  GPUs meeting the terms than `minimum_gpus`.
- `met`: none of the above.

The outcome is evidence for the party that decides. Acceptance remains that party's signed decision
(SQCD-1 F2, F3).

## The receipt

| Field | Value |
|---|---|
| `evidence_type` | `acceptance_validation_report` |
| `source_system_id` | `nvidia.cluster-readiness-engine` |
| `raw_evidence_digest` | SHA-256 of `manifest.json` as found, which fixes every file in the bundle |
| `normalized_evidence_digest` | SHA-256 of `evaluation.json`, which is canonical JSON |
| `case_id`, `claim_ref`, `source_identity_ref`, `captured_at` | from the flags |
| `source_signature_ref` | empty: the filer signs the filed set with its own key (D1, D4) |
| `redaction_applied` | `false`: node names and GPU identifiers are carried as NVCRE wrote them |

Canonical JSON follows SQCD-1 Annex 5: keys sorted by code point, compact separators, characters outside
U+0020 to U+007E escaped with lowercase `\uXXXX`, integers only. The filer then includes the signed receipt
in a published log head (E2) and names it from the Delivery Claim it supports (F1).

## The example

`examples/` holds a synthetic bundle (four nodes, four GPUs each, three CUTLASS GEMM samples per GPU, one NCCL
all-reduce group), the terms, and the output. NVCRE's report says `PASSED`. One GPU's samples are 1462.25,
1388.50 and 1459.75 TFLOPS. Under a floor of 1400 TFLOPS on the minimum sample, 15 of 16 GPUs meet the
terms, so with `minimum_gpus` 16 the outcome is `not-met`. `python3 examples/build_example.py` writes it again.

## Tests

`python3 -m unittest discover -s tests` runs 34 tests. One of them validates the receipt against the deposited
schema when `jsonschema` is installed and the schema sits at `../sqcd1-schemas/` or under `$SQCD1_SCHEMAS`.
Another checks that the fixture's empty `truncation.json` has the SHA-256 recorded in NVCRE's own test data,
`34c5e03f…a103`.

NVCRE is published by NVIDIA under the Apache License 2.0. This folder contains none of its code; the row
schema in the fixture is written for these tests.
