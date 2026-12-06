"""T21 benchmark harness — metric correctness + dataset honesty (no DB).

Tests the ``prf`` / ``ece`` metric functions in ``benchmarks/run.py`` and the
integrity of the shipped benchmark datasets (every set must declare itself
synthetic — the harness must never present constructed cases as real-world
accuracy). Does not run the full benchmark or write any results file.
"""

from __future__ import annotations

import json

from benchmarks import run


# ---- precision / recall / F1 --------------------------------------------


def test_prf_perfect_prediction():
    out = run.prf(["a", "a", "b"], ["a", "a", "b"], ("a", "b"))
    assert out["a"] == {"precision": 1.0, "recall": 1.0, "f1": 1.0, "support": 2}
    assert out["b"]["support"] == 1


def test_prf_unpredicted_class_has_none_precision_not_zero():
    out = run.prf(["a"], ["b"], ("a", "b", "c"))
    # 'a' was never predicted -> precision undefined (None), recall 0, support 1.
    assert out["a"]["precision"] is None
    assert out["a"]["recall"] == 0.0
    # 'c' never appears at all -> everything undefined, support 0.
    assert out["c"] == {"precision": None, "recall": None, "f1": None, "support": 0}


# ---- expected calibration error -----------------------------------------


def test_ece_zero_when_perfectly_calibrated():
    assert run.ece([0.0, 1.0], [False, True]) == 0.0


def test_ece_max_when_overconfident_and_wrong():
    assert run.ece([1.0], [False]) == 1.0


# ---- dataset honesty -----------------------------------------------------


def test_shipped_datasets_declare_themselves_synthetic():
    for name in ("speccheck_v1.json", "rerank_v1.json"):
        ds = json.loads((run.DATA / name).read_text(encoding="utf-8"))
        assert ds["synthetic"] is True
        assert ds["provenance"].strip()
        assert ds["cases"]


def test_speccheck_dataset_labels_are_valid_statuses():
    ds = json.loads((run.DATA / "speccheck_v1.json").read_text(encoding="utf-8"))
    for c in ds["cases"]:
        assert c["label"] in run.STATUSES


def test_rerank_dataset_correct_key_exists_in_candidates():
    ds = json.loads((run.DATA / "rerank_v1.json").read_text(encoding="utf-8"))
    for c in ds["cases"]:
        keys = {cand["key"] for cand in c["candidates"]}
        assert c["correct"] in keys
