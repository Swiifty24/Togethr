"""Convert a Google Forms CSV export into ml/dataset/preferences.csv schema.

Anonymous: no names are read, stored, or invented; person_id is assigned
sequentially (survey_0001, ...). The exact questions to paste into the form are
in docs/SURVEY_QUESTIONS.md and match the QUESTION_* constants below.

Usage from the project root:
    python ml/survey_to_dataset.py path/to/forms_export.csv [output.csv]
"""
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from activities.choices import (  # noqa: E402
    AVAILABILITY_CHOICES,
    BUDGET_CHOICES,
    GROUP_SIZE_CHOICES,
    INTERESTS,
)
from ml.activity_catalog import ACTIVITY_TYPES  # noqa: E402
from ml.features import CSV_COLUMNS, LABEL_COLUMN, build_row  # noqa: E402
from ml.paths import ROOT, SURVEY_DATASET_PATH  # noqa: E402

QUESTION_CONSENT = ("Consent: I agree to take part in this anonymous survey. I understand that no "
                    "name or email is collected and that I can stop at any time.")
QUESTION_INTERESTS = "Which activities are you interested in? (select all that apply)"
QUESTION_BUDGET = "What is your usual budget per person?"
QUESTION_AVAILABILITY = "When are you usually free? (select all that apply)"
QUESTION_AREA = "Which area are you usually in?"
QUESTION_GROUP_SIZE = "What group size do you prefer?"
QUESTION_JOINED = "Which of these activities have you joined in the past 3 months? (select all that apply)"

QUESTIONS = {
    QUESTION_CONSENT: "consent",
    QUESTION_INTERESTS: "interests",
    QUESTION_BUDGET: "budget",
    QUESTION_AVAILABILITY: "availability",
    QUESTION_AREA: "area",
    QUESTION_GROUP_SIZE: "group_size",
    QUESTION_JOINED: "joined",
}
# Short header aliases also work if you rename the columns in the export.
ALIASES = {
    "consent": "consent", "interests": "interests", "budget": "budget",
    "availability": "availability", "area": "area", "group_size": "group_size",
    "preferred group size": "group_size", "joined": "joined", "location": "area",
}

AREAS = ["Manila", "Quezon City", "Pasig", "Makati", "Taguig", "Cebu", "Davao", "Not sure"]
AREA_LABELS = {label.lower(): "" if label.lower() in ("not sure", "notsure", "") else label.lower()
               for label in AREAS}

INTEREST_LABELS = {label.lower(): key for key, label in INTERESTS}
BUDGET_LABELS = {label.lower(): key for key, label in BUDGET_CHOICES}
AVAILABILITY_LABELS = {label.lower(): key for key, label in AVAILABILITY_CHOICES}
GROUP_LABELS = {label.lower(): key for key, label in GROUP_SIZE_CHOICES}
NAME_LABELS = {activity["name"].lower(): activity["name"] for activity in ACTIVITY_TYPES}


def keys_from_answer(answer, label_map):
    """Split a Google Forms multi-answer cell (', '-separated) into known keys."""
    if not answer:
        return []
    found = []
    for part in str(answer).split(","):
        key = label_map.get(part.strip().lower())
        if key is not None and key not in found:
            found.append(key)
    return found


def key_from_answer(answer, label_map):
    return keys_from_answer(answer, label_map)[0] if keys_from_answer(answer, label_map) else ""


def build_header_map(fieldnames):
    header_map = {}
    for header in fieldnames or []:
        normalized = header.strip().lower()
        key = QUESTIONS.get(header.strip(), ALIASES.get(normalized))
        if key:
            header_map[header] = key
    return header_map


def lookup(raw_row, header_map, key, default=""):
    for header, mapped in header_map.items():
        if mapped == key and raw_row.get(header, "").strip():
            return raw_row[header].strip()
    return default


def convert(input_path, output_path):
    with open(input_path, newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        header_map = build_header_map(reader.fieldnames)
        raw_rows = list(reader)

    rows = []
    person_number = 0
    for raw_row in raw_rows:
        consent = lookup(raw_row, header_map, "consent").strip().lower()
        if consent not in ("yes", "i agree", "agree", "true", "1"):
            continue  # no consent, no data
        person_number += 1
        person_id = f"survey_{person_number:04d}"

        joined_lower = {name.lower() for name in keys_from_answer(
            lookup(raw_row, header_map, "joined"), NAME_LABELS)}
        area_answer = lookup(raw_row, header_map, "area").strip().lower()
        user = {
            "interests": keys_from_answer(lookup(raw_row, header_map, "interests"), INTEREST_LABELS),
            "budget": key_from_answer(lookup(raw_row, header_map, "budget"), BUDGET_LABELS),
            "availability": keys_from_answer(lookup(raw_row, header_map, "availability"), AVAILABILITY_LABELS),
            "area": AREA_LABELS.get(area_answer, area_answer if area_answer not in ("not sure", "") else ""),
            "group_size": key_from_answer(lookup(raw_row, header_map, "group_size"), GROUP_LABELS),
        }

        for activity in ACTIVITY_TYPES:
            joined = int(activity["name"].lower() in joined_lower)
            rows.append(build_row(person_id, {**activity, "area": "anywhere"}, user, joined=joined))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)

    return person_number, rows


def main():
    if len(sys.argv) < 2:
        raise SystemExit("usage: python ml/survey_to_dataset.py <forms_export.csv> [output.csv]")
    input_path = Path(sys.argv[1])
    output_path = Path(sys.argv[2]) if len(sys.argv) > 2 else SURVEY_DATASET_PATH
    if not output_path.is_absolute():
        output_path = ROOT / output_path

    people, rows = convert(input_path, output_path)
    total = len(rows)
    joined = sum(row[LABEL_COLUMN] for row in rows)
    print(f"Converted {people} consenting respondents -> {total} rows at {output_path}")
    if total:
        print(f"joined=1: {joined} ({joined / total:.1%})  |  joined=0: {total - joined} ({1 - joined / total:.1%})")
    else:
        print("No consenting respondents found; nothing to train on.")


if __name__ == "__main__":
    main()
