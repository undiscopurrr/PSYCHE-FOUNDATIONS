#!/usr/bin/env python3
"""Rebuild the filings of the three synthetic worlds in this directory.

    python3 a10_worlds.py check
    python3 a10_worlds.py file --delivered-percent 0 --provider contracted --customer contracted

`check` rebuilds each world of worlds.json and compares it with filings/ byte for byte, and
compares the SHA-256 of each file with results.json. `file` prints the SHA-256 of the filings
any other world produces. Exit code 0 means everything matches, 1 means something differs.
Python standard library only.
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
FULL = 1_000_000  # the contracted level, in millionths


def load(name):
    return json.loads((HERE / name).read_text(encoding="utf-8"))


def filings(spec, delivered, reports):
    """What each party files. `delivered` is the delivered share in millionths. A party that
    files "as-read" files the contracted-level series scaled to that share; one that files
    "contracted" files the contracted-level series whatever was delivered."""
    out = {}
    for party, channels in spec["files"].items():
        share = delivered if reports[party] == "as-read" else FULL
        out[party] = {channel: [value * share // FULL
                                for value in spec["contracted_level_series"][channel]]
                      for channel in channels}
    return {"window": spec["window"], "interval_seconds": spec["interval_seconds"],
            "filings": out}


def encode(obj):
    """Canonical JSON: sorted keys, compact separators, ASCII."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def digest(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


def check():
    spec, results, same = load("worlds.json"), load("results.json"), True
    for name, world in sorted(spec["worlds"].items()):
        built = encode(filings(spec, world["delivered"], world["files"]))
        ok = (built == (HERE / "filings" / f"{name}.json").read_bytes()
              and digest(built) == results["worlds"][name]["filings_sha256"])
        same = same and ok
        print(name, digest(built), "matches" if ok else "DIFFERS")
    return 0 if same else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check")
    one = commands.add_parser("file")
    one.add_argument("--delivered-percent", type=int, choices=range(101), metavar="0..100",
                     required=True)
    for party in ("provider", "customer"):
        one.add_argument(f"--{party}", choices=("as-read", "contracted"), required=True)
    args = parser.parse_args()
    if args.command == "check":
        return check()
    print(digest(encode(filings(load("worlds.json"), args.delivered_percent * FULL // 100,
                                {"provider": args.provider, "customer": args.customer}))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
