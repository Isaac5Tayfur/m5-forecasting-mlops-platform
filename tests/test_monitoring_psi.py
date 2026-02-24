from __future__ import annotations

import numpy as np

from src.monitoring.monitor import _psi


def test_psi_is_zero_for_identical_distributions():
    rng = np.random.default_rng(0)
    x = rng.normal(0.0, 1.0, size=50_000)
    psi = _psi(expected=x, actual=x.copy(), bins=10)
    assert psi < 1e-10


def test_psi_detects_shift():
    rng = np.random.default_rng(1)
    expected = rng.normal(0.0, 1.0, size=50_000)
    actual = expected + 2.0
    psi = _psi(expected=expected, actual=actual, bins=10)
    assert psi > 0.10


def test_psi_returns_nan_for_degenerate_expected():
    expected = np.zeros(10_000, dtype=float)
    actual = np.ones(10_000, dtype=float)
    psi = _psi(expected=expected, actual=actual, bins=10)
    assert np.isnan(psi)
