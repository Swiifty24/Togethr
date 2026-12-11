"""Train the activity recommender: person-level split + Random Forest vs LogReg.

Reads ml/dataset/preferences.csv (rebuild with `python ml/make_dataset.py`, or
`python ml/survey_to_dataset.py <export.csv>` for real data), recomputes features
with the SAME ml.features.build_features used at inference time, splits train/test
BY PERSON (GroupShuffleSplit on person_id) so nobody appears in both, prints full
metrics, saves ml/recommender_model.pkl, ml/metrics.json and
ml/feature_importances.txt. All paths are relative to the project root.

Usage from the project root:
    python ml/train.py [dataset.csv]
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import joblib  # noqa: E402
import pandas as pd  # noqa: E402
import sklearn  # noqa: E402
from sklearn.ensemble import RandomForestClassifier  # noqa: E402
from sklearn.linear_model import LogisticRegression  # noqa: E402
from sklearn.metrics import (  # noqa: E402
    accuracy_score,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
)
from sklearn.model_selection import GroupShuffleSplit  # noqa: E402

from ml.activity_catalog import ACTIVITY_NAMES  # noqa: E402
from ml.features import (  # noqa: E402
    FEATURE_COLUMNS,
    LABEL_COLUMN,
    PERSON_COLUMN,
    build_features,
)
from ml.paths import (  # noqa: E402
    DATASET_PATH,
    IMPORTANCES_PATH,
    METRICS_PATH,
    MODEL_PATH,
    ROOT,
)

SEED = 42
TEST_SIZE = 0.2
RANDOM_FOREST_PARAMS = dict(n_estimators=150, max_depth=8, min_samples_leaf=5,
                            max_features="sqrt", random_state=SEED, n_jobs=1)


def load_dataset(path):
    frame = pd.read_csv(path)
    # Recompute features through the one shared builder -> train == predict.
    features = pd.DataFrame([build_features(row) for row in frame.to_dict(orient="records")])
    return frame, features


def score(model, x_test, y_test):
    predicted = model.predict(x_test)
    return {
        "accuracy": round(accuracy_score(y_test, predicted), 4),
        "precision": round(precision_score(y_test, predicted, zero_division=0), 4),
        "recall": round(recall_score(y_test, predicted, zero_division=0), 4),
        "f1": round(f1_score(y_test, predicted, zero_division=0), 4),
        "confusion_matrix": confusion_matrix(y_test, predicted, labels=[0, 1]).tolist(),
        "test_positive_share": round(float(y_test.mean()), 4),
        "test_size": int(len(y_test)),
    }


def report(title, metrics):
    matrix = metrics["confusion_matrix"]
    print(f"\n=== {title} ===")
    print(f"accuracy={metrics['accuracy']}  precision={metrics['precision']}  "
          f"recall={metrics['recall']}  F1={metrics['f1']}")
    print(f"confusion matrix [labels 0,1]: {matrix}")
    print(f"test size={metrics['test_size']}  positive share in test={metrics['test_positive_share']}")


def main():
    dataset_path = Path(sys.argv[1]) if len(sys.argv) > 1 else DATASET_PATH
    if not dataset_path.is_absolute():
        dataset_path = ROOT / dataset_path
    frame, x = load_dataset(dataset_path)
    y = frame[LABEL_COLUMN].astype(int)
    groups = frame[PERSON_COLUMN].astype(str)

    positives = int(y.sum())
    total = int(len(y))
    positive_share = positives / total if total else 0.0
    majority_baseline = max(positive_share, 1 - positive_share)
    print(f"Dataset: {dataset_path}")
    print(f"rows={total}  people={groups.nunique()}  activity types={len(ACTIVITY_NAMES)}")
    print(f"joined=1: {positives} ({positive_share:.1%})  |  joined=0: {total - positives} "
          f"({1 - positive_share:.1%})")
    print(f"majority baseline (always predict the bigger class) = {majority_baseline:.4f}")

    # Split BY PERSON: no person_id appears in both train and test.
    splitter = GroupShuffleSplit(n_splits=1, test_size=TEST_SIZE, random_state=SEED)
    train_idx, test_idx = next(splitter.split(x[FEATURE_COLUMNS], y, groups))
    x_train, x_test = x.iloc[train_idx][FEATURE_COLUMNS], x.iloc[test_idx][FEATURE_COLUMNS]
    y_train, y_test = y.iloc[train_idx], y.iloc[test_idx]
    train_people = groups.iloc[train_idx].nunique()
    test_people = groups.iloc[test_idx].nunique()
    print(f"person-level 80/20 split: train={len(train_idx)} rows ({train_people} people), "
          f"test={len(test_idx)} rows ({test_people} people)")

    random_forest = RandomForestClassifier(**RANDOM_FOREST_PARAMS)
    random_forest.fit(x_train, y_train)
    rf_metrics = score(random_forest, x_test, y_test)
    report("RandomForestClassifier", rf_metrics)

    logistic = LogisticRegression(max_iter=1000, random_state=SEED)
    logistic.fit(x_train, y_train)
    lr_metrics = score(logistic, x_test, y_test)
    report("LogisticRegression (comparison)", lr_metrics)

    importances = sorted(
        ((name, float(value)) for name, value in zip(FEATURE_COLUMNS, random_forest.feature_importances_)),
        key=lambda item: item[1], reverse=True,
    )
    print("\nFeature importances (Random Forest):")
    for name, value in importances:
        print(f"  {name:16s} {value:.4f}")

    coefficients = sorted(
        ((name, float(value)) for name, value in zip(FEATURE_COLUMNS, logistic.coef_[0])),
        key=lambda item: abs(item[1]), reverse=True,
    )

    lines = ["Activity recommender — feature importances (Random Forest, GroupShuffleSplit by person_id)",
             "=" * 80, ""]
    lines += [f"{name:16s} {value:.6f}" for name, value in importances]
    lines += ["", "Logistic regression coefficients (same features, comparison model)", "-" * 80]
    lines += [f"{name:16s} {value:+.6f}" for name, value in coefficients]
    lines += ["", f"Logistic intercept: {float(logistic.intercept_[0]):+.6f}", ""]
    IMPORTANCES_PATH.write_text("\n".join(lines), encoding="utf-8")

    metrics = {
        "seed": SEED,
        "test_size": TEST_SIZE,
        "split": "GroupShuffleSplit by person_id; no person in both train and test",
        "rows": total,
        "people": int(groups.nunique()),
        "positive_share": round(positive_share, 4),
        "majority_baseline": round(majority_baseline, 4),
        "train_rows": len(train_idx),
        "test_rows": len(test_idx),
        "train_people": int(train_people),
        "test_people": int(test_people),
        "feature_columns": FEATURE_COLUMNS,
        "model_params": {"random_forest": RANDOM_FOREST_PARAMS,
                         "logistic_regression": {"max_iter": 1000, "random_state": SEED}},
        "models": {"random_forest": rf_metrics, "logistic_regression": lr_metrics},
        "feature_importances": dict(importances),
        "sklearn_version": sklearn.__version__,
    }
    METRICS_PATH.write_text(json.dumps(metrics, indent=2), encoding="utf-8")

    bundle = {"model": random_forest, "feature_columns": FEATURE_COLUMNS,
              "sklearn_version": sklearn.__version__, "activity_names": list(ACTIVITY_NAMES)}
    MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(bundle, MODEL_PATH)
    size_mb = MODEL_PATH.stat().st_size / (1024 * 1024)

    print(f"\nSaved model -> {MODEL_PATH.relative_to(ROOT)} ({size_mb:.2f} MB)")
    print(f"Saved metrics -> {METRICS_PATH.relative_to(ROOT)}")
    print(f"Saved feature importances -> {IMPORTANCES_PATH.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
