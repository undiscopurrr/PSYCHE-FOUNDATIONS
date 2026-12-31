# Coordinated fabrication (A10) in three synthetic worlds

Section 3.4 of [Signed in Advance](../yang-signed-in-advance.pdf) puts coordinated fabrication outside
the design: two parties who both sign a false record as the window runs defeat it. The files here play one
day of GPU delivery three ways. They hold what each party files in each world and the result Sigma,
PSYCHE's verifier, recorded for it.

| World | Delivered | Provider files | Customer files | Result | Reason code |
|---|---|---|---|---|---|
| A | the contracted level | what it read | what it read | `claim-supported` | `SIGMA.SUPPORTED` |
| B | 40% of that level | the contracted level | the contracted level | `claim-supported` | `SIGMA.SUPPORTED` |
| C | 40% of that level | the contracted level | what it read | `requires-review` | `XER.DIVERGENCE` |

`filings/A.json` and `filings/B.json` hold the same bytes, and `shasum -a 256 filings/*.json` prints one
digest for both. `worlds.json` states the delivered share of each world; no filing carries it.

In world C the two availability series part, at about 40% and 100% of the contracted level. The record marks
the divergence, and the case goes to a party with authority to decide.

## Rebuild the filings

```
python3 a10_worlds.py check
python3 a10_worlds.py file --delivered-percent 0 --provider contracted --customer contracted
```

`check` builds the three filings from `worlds.json`, compares them with `filings/` byte for byte and compares
their digests with `results.json`. `file` prints the digest for any other world. The second command is a day
on which nothing was delivered and both parties filed the contracted level; its digest is world A's. The script
uses the Python standard library alone and was tested with Python 3.9 and 3.13.

## What the files hold

The window is 24 hours in 900-second intervals, 96 readings per series, each in millionths of the contracted
level. The provider files availability, memory bandwidth and facility power; the customer files availability,
the one channel here on which two filings can part. The parties and the readings are invented.

Sigma's input also held an instrument calibration, a model identity record, an accelerator attestation and two
spot checks answered in time. They are synthetic, state no delivered quantity and are the same in all three
worlds.

## What the results say

PSYCHE ran Sigma on 27 December 2026 under its Profile `compute-delivery-warranty/2`. The implementation is
private for now, so a reader rebuilds the filings here and takes the results from PSYCHE.

`claim-supported` says that this evidence supports this claim under this standard. It is no warranty of the
physical fact.

Under a live contract, world B leaves two named signers on a false day. SQCD-1 Version 1.3, K5, bars a
filing party from relying on a contrary fact against a third party that relied on its signed filing under an
access grant. The bar lifts where the filing party shows that the third party, when it relied, had received
the filing party's correction, or had notice of a non-conformity caused by a person other than the filing
party and anyone acting for it. K6 states the general case of world B: where every party with a reading signs
the same false one, nothing in the record contradicts it.

MIT licence (`LICENSE`).
