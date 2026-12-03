# Activity recommender — ML pipeline

## Rebuild commands (run from the project root)

```sh
python -m pip install -r requirements.txt          # install pinned deps once (scikit-learn, pandas, joblib)
python ml/make_dataset.py                          # seeded synthetic data -> ml/dataset/preferences.csv (~3000 rows, 33.8% joined=1)
python ml/train.py                                 # -> ml/recommender_model.pkl + ml/metrics.json + ml/feature_importances.txt
python manage.py test ml                           # recommender + feature tests
```

Real anonymous data instead of synthetic data:

```sh
python ml/survey_to_dataset.py data/forms_export.csv ml/dataset/preferences.csv
python ml/train.py ml/dataset/preferences.csv
```

Exact Google Form questions (with consent line, no names) that map to the CSV
columns are in `docs/SURVEY_QUESTIONS.md`.

## Notes

- `python ml/train.py [dataset.csv]`; all paths are relative to the project root.
- Split is **by person** (`GroupShuffleSplit` on `person_id`, 80/20); no person is in both train and test.
- One shared feature builder `ml.features.build_features` is used by `make_dataset.py`, `survey_to_dataset.py`, `train.py`, and `recommender.py`.
- `ml.recommender.recommend(users_preferences, group_context, top_n=3)`; returns `[]` if `recommender_model.pkl` is missing.
- Model is small: 150 trees, `max_depth=8`, `min_samples_leaf=5`; pickled with `joblib`. Pinned versions in `requirements.txt`.
- No names, emails, or personally identifying data are collected; `person_id` is synthetic.
