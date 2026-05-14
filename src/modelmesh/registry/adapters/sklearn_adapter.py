"""scikit-learn model adapter using joblib."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import joblib


class SklearnAdapter:
    """Serialize / load scikit-learn models with joblib."""

    framework = "sklearn"
    extension = ".joblib"

    def save(self, model: Any, path: Path) -> Path:
        path = Path(path).with_suffix(self.extension)
        path.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(model, path)
        return path

    def load(self, path: Path) -> Any:
        return joblib.load(Path(path))

    def predict(self, model: Any, inputs: Any) -> Any:
        """Call ``predict_proba`` if available, otherwise ``predict``."""
        if hasattr(model, "predict_proba"):
            try:
                return model.predict_proba(inputs)
            except Exception:
                # Some classifiers/regressors may raise on missing proba
                return model.predict(inputs)
        return model.predict(inputs)
