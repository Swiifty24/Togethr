# Anonymous activity-preference survey → training data

Goal: collect **real** anonymous data for `ml/recommender.py` instead of only the
seeded synthetic set. **No names, emails, or contact details are collected.**

## Rebuild commands (run from the project root)

```sh
python -m pip install -r requirements.txt            # install once (pinned versions)
python ml/make_dataset.py                            # synthetic demo data -> ml/dataset/preferences.csv
python ml/train.py                                   # -> ml/recommender_model.pkl + ml/metrics.json + ml/feature_importances.txt
# Real data instead:
python ml/survey_to_dataset.py data/forms_export.csv ml/dataset/preferences.csv
python ml/train.py ml/dataset/preferences.csv
python manage.py test ml                             # recommender + feature tests
```

`ml/survey_to_dataset.py` converts a **Google Forms CSV export** into exactly the
`ml/dataset/preferences.csv` schema (`ml.features.CSV_COLUMNS`) and uses the same
`ml.features.build_features` as training. `person_id` is assigned sequentially
(`survey_0001`, …); nothing identifying is read.

## Form setup

- Create a Google Form with the questions below, **in this order**.
- Do **not** collect names, emails, student IDs, or any identifier.
- The script matches questions by their **exact text** (the strings in
  `ml/survey_to_dataset.py`); short header aliases `interests`, `budget`,
  `availability`, `area`, `group_size`, `joined`, `consent` also work if you
  rename columns in the export.
- Leave non-required questions blank; blank is treated as "no preference".
- **Checkbox** answers export comma-separated; none of the option labels contain
  a comma, so conversion is safe.

### Consent (required first question)

> **Consent: I agree to take part in this anonymous survey. I understand that no name or email is collected and that I can stop at any time.**
> Options (single choice, required): **Yes** / No
>
> *The script keeps only rows answered **Yes** and ignores everything else.*

### Questions (no name or email anywhere)

1. **Which activities are you interested in? (select all that apply)** — checkbox
   - Options: Movies & Film; Outdoors & Adventure; Food & Drinks; Sports & Fitness;
     Games & Hangouts; Arts & Culture; Music & Events; Study & Learning;
     Travel & Road Trips; Volunteering; Other
   - → `user_interests` (stable keys; semicolon/pipe separated in CSV)
2. **What is your usual budget per person?** — single choice, optional
   - Options: Low · up to ₱300 per person; Medium · ₱301–₱800 per person; High · ₱801+ per person
   - → `user_budget` (`budget_low` / `budget_medium` / `budget_high` / blank)
3. **When are you usually free? (select all that apply)** — checkbox, optional
   - Options (day × morning/afternoon/evening): Monday Morning, Monday Afternoon,
     Monday Evening, Tuesday Morning, Tuesday Afternoon, Tuesday Evening,
     Wednesday Morning, Wednesday Afternoon, Wednesday Evening, Thursday Morning,
     Thursday Afternoon, Thursday Evening, Friday Morning, Friday Afternoon,
     Friday Evening, Saturday Morning, Saturday Afternoon, Saturday Evening,
     Sunday Morning, Sunday Afternoon, Sunday Evening
   - → `user_availability` (keys `mon_morning`…`sun_evening`, pipe separated in CSV)
4. **Which area are you usually in?** — single choice, optional
   - Options: Manila; Quezon City; Pasig; Makati; Taguig; Cebu; Davao; Not sure
   - → `user_area` ("Not sure"/blank → empty)
5. **What group size do you prefer?** — single choice, optional
   - Options: Small · 2–4 people; Medium · 5–8 people; Large · 9+ people
   - → `user_group_size` (`size_small` / `size_medium` / `size_large` / blank)
6. **Which of these activities have you joined in the past 3 months? (select all that apply)** — checkbox, optional; list every name from `ml/activity_catalog.py` (`ACTIVITY_NAMES`)
   - → `joined=1` for those activity types, `joined=0` otherwise

## Output schema (one row per person × activity type)

`person_id, activity_type, category, activity_budget, activity_group_size,
indoor_outdoor, best_days, best_times, activity_area, user_interests,
user_budget, user_availability, user_area, user_group_size, interest_match,
budget_fit, schedule_fit, group_fit, area_match, is_outdoor, joined`

- `joined` ∈ {0,1} is the label. Features are produced by `ml.features.build_features`.
- Activity attributes come from `ml/activity_catalog.py`, not the survey.
- Train/test split is **by person_id** (`GroupShuffleSplit`), never by random row.
