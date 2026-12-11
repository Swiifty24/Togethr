"""Generate a seeded SYNTHETIC training set (~6,000 rows, no real users).

One row per (person, activity type). People come from varied archetypes (homebody,
adventurer, foodie, gamer, sporty, creative, studious, social butterfly,
budget-minded, mixed) and the label is a believable rule plus per-person noise, so
accuracy stays realistic (never 100%). Output is ml/dataset/preferences.csv. No
names are used; person_id is a synthetic stable id.

Usage from the project root:
    python ml/make_dataset.py
"""
import csv
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from activities.choices import INTEREST_KEYS  # noqa: E402
from ml.activity_catalog import ACTIVITY_TYPES  # noqa: E402
from ml.features import CSV_COLUMNS, LABEL_COLUMN, build_row  # noqa: E402
from ml.paths import DATASET_DIR, DATASET_PATH, ROOT  # noqa: E402

SEED = 42
PEOPLE = 75  # 75 people x 80 activity types = ~6,000 rows (seed keeps it stable)
AREAS = ["manila", "quezon city", "pasig", "makati", "taguig", "cebu", "davao"]
DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
SLOTS = ["morning", "afternoon", "evening"]

# Archetypes: different tastes, budgets, schedules and social drive. "any" means
# the archetype is not picky, so those people are sampled from all interest keys.
ARCHETYPES = {
    "homebody": {
        "interests": ["movies", "games-hangouts", "study-learning", "other"],
        "budget": ["budget_low"], "slots": ["evening"], "group": ["size_small"],
        "sociability": -0.06,
    },
    "adventurer": {
        "interests": ["outdoors-adventure", "travel-road-trips", "sports-fitness"],
        "budget": ["budget_medium", "budget_high"], "slots": ["morning", "afternoon"],
        "group": ["size_medium", "size_large"], "sociability": 0.05,
    },
    "foodie": {
        "interests": ["food-drinks", "other", "arts-culture"],
        "budget": ["budget_low", "budget_medium"], "slots": ["afternoon", "evening"],
        "group": ["size_small", "size_medium"], "sociability": 0.03,
    },
    "gamer": {
        "interests": ["games-hangouts", "movies", "study-learning"],
        "budget": ["budget_low"], "slots": ["afternoon", "evening"], "group": ["size_small"],
        "sociability": -0.02,
    },
    "sporty": {
        "interests": ["sports-fitness", "outdoors-adventure", "games-hangouts"],
        "budget": ["budget_low", "budget_medium"], "slots": ["morning", "afternoon"],
        "group": ["size_medium", "size_large"], "sociability": 0.04,
    },
    "creative": {
        "interests": ["arts-culture", "music-events", "movies"],
        "budget": ["budget_medium"], "slots": ["afternoon", "evening"],
        "group": ["size_small", "size_medium"], "sociability": 0.02,
    },
    "studious": {
        "interests": ["study-learning", "arts-culture", "volunteering"],
        "budget": ["budget_low"], "slots": ["morning", "afternoon"],
        "group": ["size_small", "size_medium"], "sociability": -0.03,
    },
    "social_butterfly": {
        "interests": ["music-events", "food-drinks", "games-hangouts", "travel-road-trips"],
        "budget": ["budget_medium", "budget_high"], "slots": ["afternoon", "evening"],
        "group": ["size_medium", "size_large"], "sociability": 0.09,
    },
    "budget_minded": {
        "interests": "any", "budget": ["budget_low"], "slots": ["morning", "afternoon"],
        "group": ["size_small", "size_medium"], "sociability": 0.00,
    },
    "mixed": {
        "interests": "any", "budget": ["budget_low", "budget_medium", "budget_high"],
        "slots": ["morning", "afternoon", "evening"],
        "group": ["size_small", "size_medium", "size_large"], "sociability": 0.00,
    },
}

# Equal weight per archetype keeps the mix balanced and reproducible.
ARCHETYPE_NAMES = tuple(ARCHETYPES)


def _interests(profile, rng):
    pool = list(INTEREST_KEYS) if profile["interests"] == "any" else profile["interests"]
    picked = rng.sample(pool, rng.randint(1, min(3, len(pool))))
    if rng.random() < 0.15:  # a little cross-over keeps people from being stereotypes
        extra = rng.choice([key for key in INTEREST_KEYS if key not in picked])
        picked.append(extra)
    return picked


def make_person(rng):
    """One synthetic person (archetype-driven), with all preferences optional."""
    name = rng.choice(ARCHETYPE_NAMES)
    profile = ARCHETYPES[name]

    availability = []
    if rng.random() >= 0.12:
        combos = [f"{day}_{slot}" for day in DAYS for slot in profile["slots"]]
        availability = rng.sample(combos, min(rng.randint(2, 6), len(combos)))

    return {
        "interests": [] if rng.random() < 0.10 else _interests(profile, rng),
        "budget": "" if rng.random() < 0.20 else rng.choice(profile["budget"]),
        "availability": availability,
        "area": "" if rng.random() < 0.15 else rng.choice(AREAS),
        "group_size": "" if rng.random() < 0.20 else rng.choice(profile["group"]),
        "sociability": profile["sociability"] + rng.uniform(-0.03, 0.03),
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
        sociability = user.pop("sociability", 0.0)  # hidden trait, never a feature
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
    print(f"people={PEOPLE}, activity types={len(ACTIVITY_TYPES)}, archetypes={len(ARCHETYPES)}; "
          "person_id keeps people intact for the split.")


if __name__ == "__main__":
    main()
