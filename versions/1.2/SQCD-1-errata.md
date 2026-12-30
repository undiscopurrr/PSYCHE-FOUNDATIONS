# SQCD-1 · Errata record

Published against **SQCD-1 · Settlement Quality Compute Data, Version 1.2**,
issued by PSYCHE, identified by the SHA-256 digest of
`SQCD-1-settlement-quality-compute-data.pdf`:

    6e3a25e0c0bb292c2ec76acca3279cfce9472764bde5a278ab648f0617e14de4

Each entry below names the clause, the defect, and its disposition under L6.
The version's digest is unchanged. A record armed under Version 1.2 stays armed
under it. L6.3 makes this record part of the standard, and a reader holding
the version without it holds an incomplete document.

## Entries recorded 2026-11-21

### 1 · SQCD-1 in brief, the line for A10

**Defect.** The brief describes A10 as one commitment over A1 through A9. A10
commits the Profile and the digest of its version's text, as Annex 8.1 row 12
and the A10 row of Annex 5 also state.

**Disposition.** Editorial under L6.2, and the standard governs, as the brief
itself states. The line reads: **A10** Standard digest — one commitment over
the Profile and the digest of its version's text, carried in an event that
precedes the window.

## Entries recorded 2026-12-12

### 2 · Annex 6.1 and 7.1.6, the decoy result

**Defect.** Annex 6.1 reports the source's decoy result as two stages of one
test: round-trip time alone rejecting nine of eleven named decoys, and a
consensus fit then rejecting all eleven. The last sentence of 7.1.6 says that
round-trip time alone left two of eleven decoys standing. The source [ATC]
reports three location measurements and presents no two of them as stages of
one test.

- Against the intersection of speed-of-light disks measured to 30 of 48
  anchored vantage points, on a device the source does not name, its text
  counts eleven decoys with nine rejected. Its Table 4 lists the claimed site,
  Sofia, and ten decoys: nine are rejected and Reykjavik is accepted. The text
  reports a single false accept, resolved by colocation and autonomous-system
  evidence.
- On the B200, a consensus fit discards one of 169 responding probes, and the
  remaining 168 reject eleven of eleven decoys. The source describes no
  consensus fit for the disk-intersection measurement above.
- On the V100, 167 landmarks reject eleven of eleven decoys.

**Disposition.** Editorial under L6.2: the correction changes no requirement,
so 7.1.6 still requires the consensus fit and 7.1.3 still requires the
landmark and decoy sets to be named before the reading. In Annex 6.1, the
two paragraphs that begin "The decoy result, at both of its stages" read:

> **The decoy result.** The source reports three location measurements.
> Against the speed-of-light disks measured to 30 of 48 anchored vantage
> points, nine named decoy datacentre locations are rejected and one remains
> acceptable alongside the claimed site until colocation and autonomous-system
> evidence resolves it; the source's text counts eleven decoys, and its table
> lists ten. On the B200, all eleven decoys are rejected after the consensus
> fit, which discards a probe reporting a physically impossible
> sub-millisecond round trip from a distant registered location. On the V100,
> 167 landmarks reject all eleven.
>
> MP-07 requires the consensus fit, and 7.1.6 states it.

The last sentence of 7.1.6 reads: In the source's disk-intersection
measurement, one named decoy remained acceptable alongside the claimed site
until colocation and autonomous-system evidence resolved it (Annex 6).

## Entries recorded 2026-12-30

### 3 · I.1.4, credit Claims

**Defect.** The second sentence deducts every earlier credit Claim that ended
`accepted`, or `expired` under EX-03. The next says that no credit Claim is
deducted other than one that expired under EX-03. After an accepted credit
Claim the two sentences give two amounts.

**Disposition.** Substantive under L6.1, and corrected in Version 1.3. The
second sentence governs there: the words "no other credit Claim is deducted"
are deleted, and a credit Claim that ended either way is deducted.

### 4 · Annex 2.1.2, `missingDataBehavior`

**Defect.** The row says that the entry's value for an interval no sample
reached is exercised in Section C. Section C fixes the value of such an
interval for every function, and reads none from the entry.

**Disposition.** Editorial under L6.2. The row reads: The function's treatment
of an interval no sample reached, which Section C sets.

### 5 · Annex 2.1.3, F-01 and F-04

**Defect.** The sentence on F-01 and F-04 says "that is why A2 requires one of
them to be named", as if A2 allowed those two alone. A2 allows every function
of Annex 2, and one a party states in full in its Filing Plan.

**Disposition.** Editorial under L6.2, and A2 governs. The sentence reads: F-01
and F-04 over the same samples produce different months, so A2 requires a named
function and A10 commits it before the Window opens.

### 6 · 7.1.1, `coherent_domain_size`

**Defect.** The clause counts accelerators mutually reachable at the link
bandwidth of A8.2. A Profile may state the size of a domain and no link
bandwidth, and the clause then has nothing to compare. Where the stated
bandwidth is a sum over several links, as Annex 4 records for the MI300X, no
pair of accelerators reaches it.

**Disposition.** Substantive under L6.1, and corrected in Version 1.3, where
7.1.1 reads: `coherent_domain_size` is read from MP-02 as the largest set of
accelerators mutually reachable over the interconnect of A8.2. The sentence of
7.2 on MP-02 follows it.
