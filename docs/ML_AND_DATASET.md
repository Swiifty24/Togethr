# ML feature & dataset (plain-language, for the teacher)

This document covers **(5)** the machine-learning feature and **(6)** its dataset.
All numbers below are copied from `ml/metrics.json` and `ml/feature_importances.txt`;
none are invented. The pipeline in `ml/` was built in an earlier phase and is only
*integrated* here. No UI redesign is part of the ML itself.

---

## (5) The ML feature: "Suggest activity ideas"

### Purpose
Help a person creating an activity get a few **aggregate** suggestions for what kind
of activity their group might like, **without ever revealing any individual's
preferences**. It is a "nice-to-have": the app works fine with no suggestions.

### Where it appears
On the **Create Activity** page, a "**Suggest activity ideas**" card. Clicking
**Suggest ideas** asks the server; clicking a returned idea only **fills in** the
`title`, `category`, and `budget` fields. It never submits the form. Results are
rendered safely (`textContent`, never `innerHTML`) inside an `aria-live` region.

### Inputs (request)
Login-required, CSRF-protected `POST /activities/suggest/`, **rate limited**, with:
- `invitee_ids`: chosen invitees. The server **re-validates** every id against the
  same rule as `activities.views.invite` (active + email-verified users; organizer
  excluded) and **ignores/rejects any id not in that allowed set**; ids are never
  trusted from the browser. If none are chosen, it falls back to people the host
  can invite ("friends/members"; this project has no separate friends table, so
  "friends/members" = users matching the invite rule).
- `group_size`: number of people in the plan.
- `area`: area/city for the plan.

### Output (response)
JSON `{ok, code, suggestions, note}`; up to **top 5** suggestions, each
`{name/title, category_key, category_id, budget, reason, match}`. `category_id` is
the value the form's category select expects; `budget` is the suggested
activity-level budget key; `match` is a coarse **5%-band** estimate (5–95, never
the raw probability). `reason` is a **short aggregate** string (e.g. "Fits most of
the group's availability", "Matches what most of the group enjoys"). `code` tells
the page which state to show (`ok`, `too_few`, `no_match`, `other_text`,
`no_model`, `rate_limited`). **No scores, counts, or any individual's
interests/budget/availability/area/group-size are returned**, and no individual is
named.

### When suggestions are produced / graceful fallback
Suggestions are produced **only when at least 3 people in the group** (organizer +
invitees) **have filled in preferences** (any of interests, budget, availability,
area, preferred group size). Otherwise a friendly note is shown:
**"Not enough member preferences yet. At least 3 opted-in members need to share
their interests, budget, availability or area."**. Plain top-overall suggestions
use `recommend(...)`; a chosen category and/or typed title/"Other" word first
narrows the catalog with `ml.recommender.select_activities(...)` and then the
same model ranks those candidates via `ml.recommender.suggest(...)`. If the
trained model file `ml/recommender_model.pkl` is **missing** (or cannot be
loaded), or anything goes wrong, it shows **"Suggestions aren't available right
now. You can still create your activity."** and **never breaks the page**; you
can still create the activity normally. (Rate-limit responses return a friendly
"Too many requests" note.)

### Underlying ML
`ml.recommender.recommend(users_preferences, group_context, top_n=3)` scores every
activity type in `ml/activity_catalog.py` (**80 types across the same 11 interest
keys**), predicts **each person's probability of joining**, **averages across the
group**, and returns the top N. A chosen category or typed title/"Other" word first
narrows the catalog with `ml.recommender.select_activities(...)` (keywords,
synonyms and descriptions from the catalog), then the same model ranks those
candidates via `ml.recommender.suggest(...)`. Blank profiles are handled with
neutral defaults. **One shared feature builder** (`ml.features.build_features`,
called with `build_raw`/`build_row`) is used by `train.py`, `recommender.py`,
`survey_to_dataset.py`, and `make_dataset.py`, so training and prediction use
identical features. Inference needs no internet, no names, and no personally
identifying data.

### Algorithm (from `ml/metrics.json`)
**RandomForestClassifier** (`n_estimators=150`, `max_depth=8`, `min_samples_leaf=5`,
`max_features="sqrt"`, `random_state=42`, `n_jobs=1`); **LogisticRegression**
(`max_iter=1000`, `random_state=42`) is trained as a comparison. The saved model is
`ml/recommender_model.pkl` (joblib; pinned `scikit-learn==1.9.1`; small limited-depth
model, `sklearn_version=1.9.1`).

### Features (`feature_columns`, all 0.0–1.0; count = 6)
`interest_match`, `budget_fit`, `schedule_fit`, `group_fit`, `area_match`,
`is_outdoor`. (`person_id` is **not** a feature.) Budget uses the PHP bands
`budget_low` / `budget_medium` / `budget_high`; group size uses `size_small` /
`size_medium` / `size_large`; availability keys are `mon_morning`…`sun_evening`
(21). Category keys equal activity `Category.slug`s from `activities.choices`.

### Limits / honesty
- Suggestions are **estimates**, not guarantees; "Estimates based on member
  preferences" is shown.
- The shipped model is trained on a **seeded synthetic** dataset (see §6), not real
  user data yet; accuracy on real data will differ. Real anonymous data can replace
  it via `docs/SURVEY_QUESTIONS.md` + `ml/survey_to_dataset.py` + retraining.
- It can't know unlisted tastes, exact free time beyond the grid, real budget
  amounts beyond bands, or who actually shows up; blank preferences reduce signal.
- Aggregate-only output + strict allowed-invitee checks + CSRF + login + rate
  limiting protect privacy; no per-person detail leaks.

---

## (6) The dataset

### Source / provenance
Currently **synthetic only**, generated by `ml/make_dataset.py` (seeded, no real
users); the schema also accepts **real anonymous survey** data via
`ml/survey_to_dataset.py`. `ml/metrics.json` reports `rows=6000`, `people=75`,
`seed=42`, `positive_share=0.3668`.

### Person archetypes (synthetic)
People are sampled from 10 archetypes so the data is not one flat "average user":
**homebody, adventurer, foodie, gamer, sporty, creative, studious, social butterfly,
budget-minded, mixed**. Each archetype leans toward certain interests, budgets,
time slots and group sizes, with occasional cross-over and noise; a hidden
per-person sociability trait plus Gaussian noise keeps labels from being a pure
function of the features. All data is **synthetic** and generated from
`seed=42`.

### Columns (schema; `ml.features.CSV_COLUMNS`)
**One row per (person, activity type).** `person_id`, `activity_type`, `category`,
`activity_budget`, `activity_group_size`, `indoor_outdoor`, `best_days`,
`best_times`, `activity_area`, `user_interests`, `user_budget`, `user_availability`,
`user_area`, `user_group_size`, then derived `interest_match`, `budget_fit`,
`schedule_fit`, `group_fit`, `area_match`, `is_outdoor`, and label `joined` (1/0).
`person_id` is synthetic (`synthetic_0001`, …) or `survey_0001`, …; `best_*` and
`user_*` lists are `|`-separated; `user_area` is free text (not identifying here).

### Collection
- **Synthetic:** `python ml/make_dataset.py` writes `ml/dataset/preferences.csv`.
- **Real:** `docs/SURVEY_QUESTIONS.md` gives the exact anonymous Google Form
  questions (consent line, **no names/emails**); export CSV and run
  `python ml/survey_to_dataset.py data/forms_export.csv ml/dataset/preferences.csv`.
  Output path documented there; no personal data is read or stored.

### Cleaning
Unknown/blank choices map to neutral defaults; only allowed stable keys are kept;
labels→keys for budget/group/availability/interests; non-consenting rows are
dropped; `NaN`/empty cells are treated as blank; derived features recomputed by the
one shared builder. Feature targets are 0.0–1.0.

### Preparation / split
Features are built with `ml.features.build_features`. **Train/test split is BY
PERSON**: `GroupShuffleSplit` on `person_id`, 80/20, `random_state=42`; **no
person appears in both** (`ml/metrics.json`: `train_rows=4800`, `test_rows=1200`,
`train_people=60`, `test_people=15`, `test_size=0.2`). Label `joined` is not a
deterministic function of features (added noise + per-person effect); positives
are about 30–50% (`positive_share=0.3668`; `test_positive_share=0.3508`).

### Training
`python ml/train.py [dataset.csv]`. Commands to rebuild everything are at the top
of `ml/README.md`. Saves `ml/recommender_model.pkl`, `ml/metrics.json`,
`ml/feature_importances.txt`. No migrations/pip/training are run by this feature.

### Results (copied verbatim from `ml/metrics.json`; not invented)
Class share: `positive_share` `0.3668` (joined=1) overall; `test_positive_share=0.3508`, `test_size=1200`.
Majority baseline (always predict the bigger class): **`0.6332` accuracy** — the
models are compared against this, not against 50%.

Random Forest (`confusion_matrix` `[[TN,FP],[FN,TP]]`, labels 0,1):
- accuracy `0.7042`, precision `0.6667`, recall `0.3135`, F1 `0.4265`, confusion `[[713,66],[289,132]]`

Logistic Regression (comparison; `confusion_matrix` `[[TN,FP],[FN,TP]]`):
- accuracy `0.7158`, precision `0.6942`, recall `0.3397`, F1 `0.4561`, confusion `[[716,63],[278,143]]`

Note honestly: with the larger 80-activity catalog the Random Forest's accuracy
(`0.7042`) is **above the 0.6332 majority baseline but lower than the previous
30-activity run** (`0.7317`); precision rose (`0.6667` vs `0.6146`) while recall
stayed low (`0.3135`). The small 6-feature model is not tuned to inflate numbers.

Feature importances (Random Forest, `ml/feature_importances.txt`):
`interest_match` `0.515926`, `schedule_fit` `0.218090`, `area_match` `0.082911`,
`group_fit` `0.077941`, `budget_fit` `0.070686`, `is_outdoor` `0.034446`.

Logistic-regression coefficients (`ml/feature_importances.txt`): `interest_match`
`+1.465296`, `schedule_fit` `+0.747597`, `area_match` `+0.385746`, `group_fit`
`+0.353462`, `budget_fit` `+0.332135`, `is_outdoor` `-0.057505`, intercept
`-1.629026`.

### Privacy & consent
- No names, emails, or personally identifying data are collected; `person_id` is
  synthetic. Individual preferences are **visible only to the owner** in the app
  and are used **only in aggregate**; recommendations expose no individual detail.
- Real survey collection requires **informed consent**; the exact consent line is
  in `docs/SURVEY_QUESTIONS.md`, participation is optional, no name/email is asked,
  `person_id` is assigned sequentially, and non-consenting rows are ignored.
- The same invite rule is enforced server-side; ids from the browser are validated.

### Synthetic vs real
Current shipped model uses **synthetic** data (clearly labelled `seed=42`);
real anonymous survey data is supported by the same schema but is not included.
