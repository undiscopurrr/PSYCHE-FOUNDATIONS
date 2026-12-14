# NVIDIA Fleet Intelligence signed inventory report to SQCD-1 evidence receipt

`fleetint_sqcd1.py` reads the signed inventory report that NVIDIA Fleet Intelligence produces, checks
NVIDIA's signature on it, applies the inventory terms the two parties fixed beforehand, and writes two files:
`evaluation.json`, and an evidence receipt under the `evidence_receipt` schema deposited with SQCD-1
Version 1.2 (Annex 5). It needs nothing beyond the Python standard library and was tested with Python 3.13.
MIT licence (`LICENSE`).

```
python3 fleetint_sqcd1.py convert REPORT KEY.pem terms.json OUT_DIR \
    --case-id CASE --claim-ref CLAIM --source-identity ID --captured-at 2026-12-14T09:00:00Z
python3 fleetint_sqcd1.py check REPORT KEY.pem terms.json OUT_DIR  (same flags)
```

`check` recomputes both files and compares them with the files in `OUT_DIR` byte for byte. Exit code 0 means
written or identical, 1 means a file differs, 2 means the input was refused.

## The signed report

Fleet Intelligence added signed reports in version 1.5. NVIDIA's documentation (Reports page and API
reference, read on 14 December 2026) describes them as follows. A signed inventory report is a zip archive
holding the inventory as a `.csv` file and a Sigstore bundle (`.sig.bundle`). The API returns one for
`GET /v1/reports/inventory?format=csv&signed=true`; the `nvfleetint` CLI writes one with
`nvfleetint report inventory --format csv --signed`. NVIDIA serves the verification key, a PEM-encoded
ECDSA P-256 key, at `https://api.fleet-intelligence.nvidia.com/.well-known/signing-key.pub`, and names
`cosign verify-blob --key signing-key.pub --bundle *.sig.bundle --insecure-ignore-tlog *.csv` as the
third-party check. NVIDIA does not publish report signatures to a transparency log. Regenerating a report
yields byte-identical CSV.

`REPORT` is the zip as downloaded, or a directory holding its two files. The tool refuses a report that
holds anything other than exactly one `.csv` and one `.sig.bundle`, an entry that is not a top-level file, an
encrypted entry, or an entry larger than 256 MiB. It then checks the bundle as `cosign verify-blob` does for a
key-signed blob:

1. the `mediaType` is a Sigstore bundle (v0.1, v0.2 or v0.3) and the bundle holds a `messageSignature`;
   a DSSE envelope is refused;
2. when the bundle states a `messageDigest`, it is SHA2_256 and equals the SHA-256 of the CSV bytes;
3. the DER ECDSA signature verifies over SHA-256(CSV) under the pinned key.

Transparency-log entries and RFC 3161 timestamps in the bundle are counted in the evaluation and not
verified, which is what NVIDIA's own verifier in `fleet-intelligence-client` (`nvfleetint/verify`) does.
The ECDSA check is about sixty lines in this file. The tests check it against the RFC 6979 vector for P-256
with SHA-256, against a signature made with LibreSSL 3.3.6, and against signatures made with the Python
`cryptography` package when it is installed.

A verified signature shows that NVIDIA Fleet Intelligence produced these exact CSV bytes and that they have
not changed since. The CSV names nodes, GPUs and attestation states. The terms supply the contract: which
nodes, which GPU type, how many GPUs, by when, under which clause. The bundle's time is not verified, so
`captured_at` is the time the filer claims (SQCD-1 E1).

## The key

The terms pin the key by the SHA-256 of its DER SubjectPublicKeyInfo, and the tool refuses any other key.
The key NVIDIA served on 14 December 2026 has the fingerprint
`sha256:4ca6645978f11eff37a1a959274d086625abbbff5352f2684cac5974982cacea`.
NVIDIA says it rotates the key only if it is compromised. Its API reference says reports signed under a
previous key cease to verify after a rotation and must be downloaded again; its Reports page says they keep
verifying with the previous key. Either way, the terms pin whichever key signed the report the parties rely on.

## The terms

One JSON object, `terms_format` `psyche.fleetint-inventory-terms/1`, every key present, every number an
integer. The evaluation names the terms by their canonical digest.

| Key | Meaning |
|---|---|
| `terms_id`, `agreement_clause`, `subject_id` | which terms, the clause they implement, the delivery group |
| `signing_key_spki_sha256` | NVIDIA's key, pinned |
| `columns` | the CSV header label for each of `node_id`, `gpu_type`, `gpu_count`, `serial_numbers`, `attestation`, `firmware_check`, `enrolled_at`, `removed_at`; `""` leaves a column unread; the first three are required |
| `list_separator` | how serial numbers are separated inside their cell |
| `nodes`, `gpu_type`, `gpus_per_node`, `minimum_gpus` | the contracted nodes, GPU type and count per node, and the fewest GPUs for the outcome `met` |
| `accept_attestation`, `pending_attestation` | attestation states that pass, and states that leave the outcome `incomplete` |
| `accept_firmware_check` | firmware-check values that pass |
| `enrolled_by`, `active_through` | a node must be enrolled by the first time and not removed on or before the second (UTC, or `""`) |
| `expected_serials` | serial numbers per node from the purchase order or bill of materials |

NVIDIA publishes the JSON field names of the inventory report (`nodeUUID`, `gpuType`, `gpuCount`,
`serialNumbers`, `verificationCheck`, `firmwareCheck`, `enrolledAt`, `removedAt`) and says the CSV uses a
header specific to the data source, for example `Agent Version` for the in-band agent and `Collector Version`
for the out-of-band collector. It does not publish the full CSV header. The parties copy the labels from
their first signed report into `columns`. The tool reads only the columns the terms name. The report also
carries location columns; they stay in the signed file and out of the evaluation.

The attestation states NVIDIA documents are `Full Attestation`, `Partial Attestation`, `Verification Failed`,
`Verified`, `Unverified`, `Degraded`, `Pending`, `Unsupported` and `Unknown` in the API reference, and
`Unavailable` and `Evidence Not Collected` in the client's tests.

## The evaluation

For each node of the subject the evaluation lists the report row as read and the node's findings: absent from
the report, listed more than once, another GPU type, fewer GPUs than contracted, an attestation state or
firmware check the terms do not accept, enrolled after `enrolled_by`, removed on or before `active_through`,
or a serial number from `expected_serials` that the report does not list. A node with any finding contributes
no GPUs. A node that passes contributes its contracted count. Other observations are recorded without failing
a node: more GPUs than contracted, a serial count that differs from the GPU count, a serial number listed under
two nodes.

`outcome` is `incomplete` when a node's attestation state is one of `pending_attestation`; otherwise `met`
when the GPUs contributed reach `minimum_gpus`, and `not-met` when they do not. The outcome is evidence for the
party that decides. Acceptance remains that party's signed decision (SQCD-1 F2, F3).

## The receipt

| Field | Value |
|---|---|
| `evidence_type` | `accelerator_attestation` |
| `source_system_id` | `nvidia.fleet-intelligence` |
| `raw_evidence_digest` | SHA-256 of the CSV bytes NVIDIA signed; the zip's own bytes can differ between downloads |
| `normalized_evidence_digest` | SHA-256 of `evaluation.json`, which is canonical JSON |
| `case_id`, `claim_ref`, `source_identity_ref`, `captured_at` | from the flags |
| `source_signature_ref` | empty: the filer signs the filed set with its own key (D1, D4) |
| `redaction_applied` | `false` |

Canonical JSON follows SQCD-1 Annex 5: keys sorted by code point, compact separators, characters outside
U+0020 to U+007E escaped with lowercase `\uXXXX`, integers only. The filer then includes the signed receipt
in a published log head (E2) and names it from the Delivery Claim it supports (F1).

## The example

`examples/` holds a synthetic signed report for four nodes of eight H100 GPUs, signed with the test key in
`examples/test-key.pem` (not NVIDIA's key), the terms, and the output. One node reads seven GPUs, so 24 of 32
GPUs meet the terms and with `minimum_gpus` 32 the outcome is `not-met`. The CSV header in the example is
written for the tests. `python3 examples/build_example.py` writes the example again, byte for byte.

## Tests

`python3 -m unittest discover -s tests` runs 42 tests. One of them validates the receipt against the deposited
schema when `jsonschema` is installed and the schema sits at `../sqcd1-schemas/` or under `$SQCD1_SCHEMAS`.

NVIDIA Fleet Intelligence is an NVIDIA service; its client, `fleet-intelligence-client`, is published by NVIDIA
under the Apache License 2.0. This folder contains none of NVIDIA's code.
