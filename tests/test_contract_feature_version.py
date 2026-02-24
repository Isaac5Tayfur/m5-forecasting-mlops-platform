from __future__ import annotations

import pytest
import pandas as pd

from src.monitoring.monitor import _contract_check_feature_version


def test_contract_fails_when_preds_missing_feature_version():
    preds = pd.DataFrame({"yhat": [1.0, 2.0]})
    with pytest.raises(RuntimeError, match="missing feature_version"):
        _contract_check_feature_version(preds, expected_feature_version="v1", reference=None)


def test_contract_fails_when_preds_feature_version_mismatch():
    preds = pd.DataFrame({"yhat": [1.0], "feature_version": ["v2"]})
    with pytest.raises(RuntimeError, match="preds feature_version"):
        _contract_check_feature_version(preds, expected_feature_version="v1", reference=None)


def test_contract_fails_when_reference_feature_version_mismatch():
    preds = pd.DataFrame({"yhat": [1.0], "feature_version": ["v1"]})
    reference = {"feature_version": "v2"}
    with pytest.raises(RuntimeError, match="training reference feature_version"):
        _contract_check_feature_version(preds, expected_feature_version="v1", reference=reference)


def test_contract_ok_when_versions_match():
    preds = pd.DataFrame({"yhat": [1.0], "feature_version": ["v1"]})
    reference = {"feature_version": "v1"}
    ok, msg = _contract_check_feature_version(preds, expected_feature_version="v1", reference=reference)
    assert ok is True
    assert "Contract OK" in msg
