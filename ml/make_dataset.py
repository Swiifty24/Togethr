"""Generate a seeded SYNTHETIC training set (~3000 rows, no real users).

One row per (person, activity type). Believable rules plus noise keep accuracy
realistic (never 100%). Output is ml/dataset/preferences.csv. No names are used;
person_id is a synthetic stable id.

Usage from the project root:
    python ml/make_dataset.py
"""
import csv
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from activities.choices import (  # noqa: E402
    AVAILABILITY_KEYS,
    BUDGET_KEYS,
    GROUP_SIZE_KEYS,
    INTEREST_KEYS,
)
from ml.activity_catalog import ACTIVITY_TYPES  # noqa: E402
from ml.features import CSV_COLUMNS, LABEL_COLUMN, build_row  # noqa: E402
from ml.paths import DATASET_DIR, DATASET_PATH, ROOT  # noqa: E402

SEED = 42
PEOPLE = 100  # 100 persons x 30 activity types = ~3000 rows
AREAS = ["manila", "quezon city", "pasig", "makati", "taguig", "cebu", "davao"]


def make_person(rng):
    """One synthetic person with all preferences optional (sometimes blank)."""
    return {
        "interests": [] if rng.random() < 0.10 else rng.sample(INTEREST_KEYS, rng.randint(1, 4)),
        "budget": "" if rng.random() < 0.20 else rng.choice(BUDGET_KEYS),
        "availability": [] if rng.random() < 0.12 else rng.sample(AVAILABILITY_KEYS, rng.randint(2, 6)),
        "area": "" if rng.random() < 0.15 else rng.choice(AREAS),
        "group_size": "" if rng.random() < 0.20 else rng.choice(GROUP_SIZE_KEYS),
    }


def join_probability(row, sociability, rng):
    """Believable rule + per-person latent trait + random noise (never deterministic)."""
    probability = (
        0.05
        + 0.38 * row["interest_match"]
        + 0.14 * row["budget_fit"]
        + 0.14 * row["schedule_fit"]
        + 0.10 * row["group_fit"]
        + 0.10 * row["area_match"]
        + sociability
        + rng.gauss(0.0, 0.10)  # noise stays; the label is not a pure function of features
    )
    return min(0.90, max(0.02, probability))


def generate(people=PEOPLE, seed=SEED):
    rng = random.Random(seed)
    rows = []
    for index in range(1, people + 1):
        user = make_person(rng)
        sociability = rng.uniform(-0.10, 0.10)  # hidden person effect, realistic noise
        for activity in ACTIVITY_TYPES:
            act = dict(activity)
            act["area"] = "anywhere" if rng.random() < 0.35 else rng.choice(AREAS)
            row = build_row(f"synthetic_{index:04d}", act, user)
            row[LABEL_COLUMN] = int(rng.random() < join_probability(row, sociability, rng))
            rows.append(row)
    return rows


def main():
    rows = generate()
    DATASET_DIR.mkdir(parents=True, exist_ok=True)
    with DATASET_PATH.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)

    total = len(rows)
    joined = sum(row[LABEL_COLUMN] for row in rows)
    print(f"Wrote {total} rows to {DATASET_PATH.relative_to(ROOT)} (seed={SEED}, synthetic data).")
    print(f"joined=1: {joined} ({joined / total:.1%})  |  joined=0: {total - joined} ({1 - joined / total:.1%})")
    print(f"people={PEOPLE}, activity types={len(ACTIVITY_TYPES)}; person_id keeps people intact for the split.")


if __name__ == "__main__":
    main()
