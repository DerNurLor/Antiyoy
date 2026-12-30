"""Additive diagnostics for accepted real PPO rollouts, never a promotion score.

A learner means a recording seat, not every neural opponent. Mixed matches
and all-learner self-play have distinct denominators; round-limit leaders
are not reported as actual victories.
"""
from collections import Counter
import math

CURRICULA = ("standard", "opening_rush", "fortified_rush", "neural_pressure", "autonomous_self", "autonomous_duel")
MAPS = (1, 2, 4, 9, 16, 36, 64)
COUNTS = ("learner_seats", "survivors", "contested_games", "territory_wins",
          "actual_finishes", "actual_wins", "rush_seats", "opening_towers")
SUMS = ("land_sum", "farm_sum", "defense_sum")


def validated(result):
    size, factions, curriculum = (result.get(k) for k in ("map_size", "factions", "curriculum"))
    row = result.get("rollout_outcome")
    if (type(size) is not int or size not in MAPS or type(factions) is not int or not 2 <= factions <= 6
            or curriculum not in CURRICULA or not isinstance(row, dict) or set(row) != set(COUNTS + SUMS)):
        return None
    if any(type(row[k]) is not int or row[k] < 0 for k in COUNTS):
        return None
    seats = row["learner_seats"]
    contested = int(seats < factions)
    if not (1 <= seats <= factions and row["survivors"] <= seats and row["contested_games"] == contested
            and (curriculum!="autonomous_self" or contested==0)
            and (curriculum!="autonomous_duel" or contested==1)
            and row["territory_wins"] <= contested and row["actual_finishes"] <= contested
            and row["actual_wins"] <= min(row["territory_wins"], row["actual_finishes"])
            and row["rush_seats"] <= factions - seats and row["opening_towers"] <= 1_000_000
            and (row["rush_seats"] > 0) == (curriculum in ("opening_rush", "fortified_rush"))
            and (row["rush_seats"] or not row["opening_towers"])):
        return None
    for name in SUMS:
        v = row[name]
        limit = 1 if name == "land_sum" else seats
        if type(v) not in (int, float) or not 0 <= v <= limit + 1e-6 or not math.isfinite(v):
            return None
    return size, factions, curriculum, row


class RolloutStats:
    def __init__(self):
        self.by_curriculum = {}
        self.by_scenario = {}
        self.games = 0
        self.missing = 0

    def add(self, result):
        # The coordinator calls this only when a packet member was accepted;
        # discarded speculative rollouts must not count twice.
        v = validated(result)
        if v is None:
            self.missing += 1
            return
        size, factions, curriculum, row = v
        self.games += 1
        for table, key in ((self.by_curriculum, curriculum), (self.by_scenario, f"{size}:{factions}")):
            target = table.setdefault(key, Counter())
            target.update(row)
            target["games"] += 1

    def snapshot(self):
        def clean(table):
            return {k: {name: round(v, 8) if name in SUMS else v for name, v in row.items()}
                    for k, row in sorted(table.items())}
        return dict(version=1, games=self.games, missing=self.missing,
                    curriculum=clean(self.by_curriculum), scenarios=clean(self.by_scenario))
