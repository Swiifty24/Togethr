"""Project-root relative paths so every ML script works from the project root."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DATASET_DIR = ROOT / "ml" / "dataset"
DATASET_PATH = DATASET_DIR / "preferences.csv"
SURVEY_DATASET_PATH = DATASET_DIR / "survey_preferences.csv"
MODEL_PATH = ROOT / "ml" / "recommender_model.pkl"
METRICS_PATH = ROOT / "ml" / "metrics.json"
IMPORTANCES_PATH = ROOT / "ml" / "feature_importances.txt"
