"""Disk-backed model store.

Artifacts are saved under ``<artifact_dir>/<name>/<version>/model.<ext>``.
Metadata for a model lives in the SQL ``models`` table; this class is
strictly responsible for the bytes on disk.
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

from modelmesh.config import get_settings
from modelmesh.registry.adapters import get_adapter


@dataclass
class StoredArtifact:
    """The result of saving an artifact to disk."""

    framework: str
    artifact_path: str
    name: str
    version: str


class ModelStore:
    """Filesystem-backed storage for serialized models."""

    def __init__(self, root: Optional[Path] = None) -> None:
        self.root = Path(root or get_settings().artifact_path())
        self.root.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------
    # paths
    # ------------------------------------------------------------------
    def model_dir(self, name: str, version: str) -> Path:
        return self.root / name / version

    def artifact_path(self, name: str, version: str, ext: str) -> Path:
        return self.model_dir(name, version) / f"model{ext}"

    # ------------------------------------------------------------------
    # crud
    # ------------------------------------------------------------------
    def save(self, name: str, version: str, framework: str, model: Any) -> StoredArtifact:
        adapter = get_adapter(framework)
        target = self.artifact_path(name, version, adapter.extension)
        adapter.save(model, target)
        return StoredArtifact(
            framework=adapter.framework,
            artifact_path=str(target),
            name=name,
            version=version,
        )

    def load(self, framework: str, artifact_path: str) -> Any:
        return get_adapter(framework).load(Path(artifact_path))

    def predict(self, framework: str, model: Any, inputs: Any) -> Any:
        return get_adapter(framework).predict(model, inputs)

    def delete(self, name: str, version: str) -> bool:
        d = self.model_dir(name, version)
        if d.exists():
            shutil.rmtree(d)
            return True
        return False

    def list_versions(self, name: str) -> list[str]:
        d = self.root / name
        if not d.exists():
            return []
        return sorted([p.name for p in d.iterdir() if p.is_dir()])

    def list_models(self) -> list[str]:
        if not self.root.exists():
            return []
        return sorted([p.name for p in self.root.iterdir() if p.is_dir()])


@lru_cache(maxsize=1)
def get_store() -> ModelStore:
    """Process-wide cached :class:`ModelStore`."""
    return ModelStore()
