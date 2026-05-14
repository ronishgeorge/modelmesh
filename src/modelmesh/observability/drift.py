"""Data drift detection.

We expose two industry-standard checks:

* **PSI** (Population Stability Index): a single-number summary of how
  much a feature's distribution has moved between a *reference* sample
  (training-time) and a *current* sample (production). PSI > 0.2 is
  generally treated as "significant drift".
* **KS test**: the two-sample Kolmogorov-Smirnov test from SciPy, which
  also surfaces a p-value.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Deque, List, Optional, Sequence

import numpy as np


def psi(
    reference: Sequence[float],
    current: Sequence[float],
    *,
    n_bins: int = 10,
    eps: float = 1e-6,
) -> float:
    """Compute the Population Stability Index between two samples.

    The bin edges are derived from quantiles of the *reference* series so
    that empty reference bins are impossible (which would blow up the log
    term).
    """
    ref = np.asarray(reference, dtype=float)
    cur = np.asarray(current, dtype=float)
    if ref.size == 0 or cur.size == 0:
        return 0.0
    quantiles = np.linspace(0, 1, n_bins + 1)
    edges = np.unique(np.quantile(ref, quantiles))
    if edges.size < 2:
        return 0.0
    edges[0] = -np.inf
    edges[-1] = np.inf
    ref_hist, _ = np.histogram(ref, bins=edges)
    cur_hist, _ = np.histogram(cur, bins=edges)
    ref_pct = ref_hist / max(ref.size, 1) + eps
    cur_pct = cur_hist / max(cur.size, 1) + eps
    return float(np.sum((cur_pct - ref_pct) * np.log(cur_pct / ref_pct)))


def ks_statistic(reference: Sequence[float], current: Sequence[float]) -> tuple[float, float]:
    """Two-sample KS statistic and p-value.

    Falls back to a pure-NumPy implementation if SciPy isn't installed.
    """
    try:
        from scipy import stats

        result = stats.ks_2samp(reference, current)
        return float(result.statistic), float(result.pvalue)
    except ImportError:  # pragma: no cover
        a = np.sort(np.asarray(reference, dtype=float))
        b = np.sort(np.asarray(current, dtype=float))
        if a.size == 0 or b.size == 0:
            return 0.0, 1.0
        all_vals = np.concatenate([a, b])
        cdf_a = np.searchsorted(a, all_vals, side="right") / a.size
        cdf_b = np.searchsorted(b, all_vals, side="right") / b.size
        return float(np.max(np.abs(cdf_a - cdf_b))), float("nan")


@dataclass
class DriftReport:
    feature: str
    psi: float
    ks: float
    ks_pvalue: float
    drifted: bool


class DriftDetector:
    """Maintain a rolling window of feature values and compare to a reference."""

    def __init__(
        self,
        reference: dict[str, Sequence[float]],
        window_size: int = 1000,
        psi_threshold: float = 0.2,
    ) -> None:
        self.reference = {k: np.asarray(v, dtype=float) for k, v in reference.items()}
        self.window_size = int(window_size)
        self.psi_threshold = float(psi_threshold)
        self._buffers: dict[str, Deque[float]] = {
            k: deque(maxlen=window_size) for k in self.reference
        }

    def observe(self, features: dict[str, float]) -> None:
        for k, v in features.items():
            if k in self._buffers:
                try:
                    self._buffers[k].append(float(v))
                except (TypeError, ValueError):
                    continue

    def report(self) -> List[DriftReport]:
        out: List[DriftReport] = []
        for name, ref in self.reference.items():
            cur = np.asarray(self._buffers[name], dtype=float)
            if cur.size == 0:
                continue
            score = psi(ref, cur)
            ks, p = ks_statistic(ref, cur)
            out.append(
                DriftReport(
                    feature=name,
                    psi=score,
                    ks=ks,
                    ks_pvalue=p,
                    drifted=score > self.psi_threshold,
                )
            )
        return out

    def drifted_features(self) -> List[str]:
        return [r.feature for r in self.report() if r.drifted]

    def reset(self) -> None:
        for buf in self._buffers.values():
            buf.clear()
