#!/usr/bin/env python3
"""Aggregate completed AI League CSV results, without inventing match results."""
import argparse
import collections
import csv
import sys

NAMES = {5: "Master", 6: "Strategist", 7: "Economist", 8: "Conqueror", 9: "Guardian", 10: "Adaptive"}


def summarize(path, series=None, require_complete=False):
    seen = set()
    seats = collections.defaultdict(set)
    profiles = collections.defaultdict(set)
    grouped = collections.defaultdict(collections.Counter)
    with open(path, newline="", encoding="utf-8") as file:
        reader = csv.DictReader(file)
        required = {"series", "match", "seed", "rounds", "faction", "profile", "lands", "provinces",
                    "treasury", "profit", "debt", "result"}
        if not required.issubset(reader.fieldnames or []):
            raise ValueError("CSV does not contain the Antiyoy League columns")
        for row in reader:
            if series is not None and row["series"] != series:
                continue
            key = (row["series"], int(row["match"]), int(row["faction"]))
            if key in seen:
                if require_complete:
                    raise ValueError(f"Duplicate seat: {key}")
                continue
            seen.add(key)
            profile = int(row["profile"])
            seats[(key[0], key[1])].add(key[2])
            profiles[(key[0], key[1])].add(profile)
            result = row["result"]
            if result not in ("win", "loss", "draw"):
                raise ValueError(f"Unknown result: {result}")
            stats = grouped[profile]
            stats["games"] += 1
            stats[result] += 1
            for field in ("lands", "treasury", "profit", "debt", "rounds"):
                stats[field] += int(row[field])
            for field in ("bankruptcies", "ai_ms", "ai_turns"):
                if field in row:
                    value = int(row[field])
                    if value < 0:
                        raise ValueError(f"Negative {field}")
                    stats[field] += value
                elif require_complete:
                    raise ValueError(f"Missing column {field}")
    if require_complete:
        series_ids = {key[0] for key in seats}
        if len(series_ids) != 1 or {key[1] for key in seats} != set(range(1, 7)):
            raise ValueError("Expected one series of exactly six matches")
        if any(len(value) != 6 for value in seats.values()) or any(value != set(NAMES) for value in profiles.values()):
            raise ValueError("Expected six distinct AI profiles in every match")
        if any(stats["games"] != 6 or stats["ai_turns"] <= 0 for stats in grouped.values()):
            raise ValueError("Missing complete AI turn statistics")
    return grouped, len({(series_id, match) for series_id, match, _ in seen})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv_file")
    parser.add_argument("--series", help="Only report a selected series ID")
    parser.add_argument("--require-complete", action="store_true", help="Require a complete v0.3.1 tournament")
    args = parser.parse_args()
    try:
        grouped, matches = summarize(args.csv_file, args.series, args.require_complete)
    except (OSError, ValueError, KeyError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2
    if not grouped:
        print("No completed matches found.")
        return 1
    print(f"Completed matches: {matches}")
    print("Profile      Seats  Wins  Draws Losses  Win%   Avg land  Avg money  Avg profit  Avg debt  Bankruptcies  AI ms/turn")
    for profile, stats in sorted(grouped.items(), key=lambda item: (-item[1]["win"]/item[1]["games"], item[0])):
        n = stats["games"]
        print(f"{NAMES.get(profile, str(profile)):12} {n:5} {stats['win']:5} {stats['draw']:5} "
              f"{stats['loss']:6} {100*stats['win']/n:5.1f}% {stats['lands']/n:9.1f} "
              f"{stats['treasury']/n:10.1f} {stats['profit']/n:11.1f} {stats['debt']/n:9.1f} {stats['bankruptcies']:13} "
              f"{stats['ai_ms']/stats['ai_turns'] if stats['ai_turns'] else 0:11.2f}")
    print("Win rates are per AI seat, not necessarily independent matches. A short series is not a strength rating.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
