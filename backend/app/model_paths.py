"""Keep downloaded model assets together inside this repository."""

from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
MODEL_ROOT = REPOSITORY_ROOT / "models"
MODEL_METADATA_ROOT = REPOSITORY_ROOT / "backend/models"
