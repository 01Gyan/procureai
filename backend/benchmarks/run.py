"""T21 — ProcureAI specialist benchmarks (offline, no database).

    cd backend && .venv\\Scripts\\python.exe -m benchmarks.run

Writes ``benchmarks/results/latest.json`` and ``benchmarks/results/REPORT.md``.
ALL datasets are SYNTHETIC (see each dataset's ``provenance``). Results show
how the rules behave on constructed cases; they are NOT real-world accuracy.
"""

from __future__ import annotations

import json
import platform
import random
import statistics
import time
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from app.services.leadtime import estimate_lead_time
from app.services.prequalification import CredentialFacts, assess_category
from app.services.rerank import CandidateSignals, score_candidate
from app.services.semantic_speccheck import STATUSES, classify

ROOT = Path(__file__).parent
DATA = ROOT / "datasets"
OUT = ROOT / "results"
LEADTIME_SEED = 20261205
SYNTHETIC_NOTICE = "SYNTHETIC benchmark — constructed cases, not real-world performance."


def prf(labels: list[str], preds: list[str], classes: tuple[str, ...]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for c in classes:
        tp = sum(1 for y, p in zip(labels, preds) if y == c and p == c)
        fp = sum(1 for y, p in zip(labels, preds) if y != c and p == c)
        fn = sum(1 for y, p in zip(labels, preds) if y == c and p != c)
        prec = tp / (tp + fp) if tp + fp else None
        rec = tp / (tp + fn) if tp + fn else None
        f1 = 2 * prec * rec / (prec + rec) if prec and rec else (0.0 if prec is not None and rec is not None else None)
        out[c] = {"precision": prec, "recall": rec, "f1": f1, "support": tp + fn}
    return out


def ece(confs: list[float], correct: list[bool], bins: int = 5) -> float:
    total, err = len(confs), 0.0
    for b in range(bins):
        lo, hi = b / bins, (b + 1) / bins
        idx = [i for i, c in enumerate(confs) if lo <= c < hi or (b == bins - 1 and c == 1.0)]
        if idx:
            acc = sum(correct[i] for i in idx) / len(idx)
            conf = sum(confs[i] for i in idx) / len(idx)
            err += len(idx) / total * abs(acc - conf)
    return round(err, 4)


def bench_speccheck() -> dict[str, Any]:
    ds = json.loads((DATA / "speccheck_v1.json").read_text(encoding="utf-8"))
    labels, preds, confs, review, errors = [], [], [], [], []
    for c in ds["cases"]:
        f = classify(c["attribute"], c["required"], c["quoted"], mandatory=c["mandatory"])
        labels.append(c["label"])
        preds.append(f.status)
        confs.append(f.confidence)
        review.append(f.review_required)
        if f.status != c["label"]:
            errors.append({"case": c, "predicted": f.status, "reason": f.reason})
    correct = [y == p for y, p in zip(labels, preds)]
    return {
        "dataset": f"{ds['dataset']}@{ds['version']}", "synthetic": ds["synthetic"], "provenance": ds["provenance"],
        "n": len(labels), "accuracy": round(sum(correct) / len(correct), 4),
        "per_class": prf(labels, preds, STATUSES),
        "confusion": dict(Counter(f"{y}->{p}" for y, p in zip(labels, preds))),
        "ece_5bin": ece(confs, correct), "escalation_rate": round(sum(review) / len(review), 4),
        "errors": errors,
    }


def bench_rerank() -> dict[str, Any]:
    ds = json.loads((DATA / "rerank_v1.json").read_text(encoding="utf-8"))
    rr_base, rr_new, top_base, top_new, changed = [], [], 0, 0, []
    for case in ds["cases"]:
        cands = case["candidates"]
        base = [c["key"] for c in sorted(cands, key=lambda c: -c["similarity"])]
        scored = []
        for c in cands:
            rs = score_candidate(CandidateSignals(
                similarity=c["similarity"], finding_statuses=c["findings"], mandatory_statuses=c["mandatory"],
                located=c["located"], locatable=c["locatable"], quantity_mismatch=c["qty"],
                unit_mismatch=c["unit"], warnings=c["warnings"], persisted=[tuple(p) for p in c["persisted"]],
            ))
            scored.append((c["key"], rs.score))
        new = [k for k, _ in sorted(scored, key=lambda t: -t[1])]
        rr_base.append(1 / (base.index(case["correct"]) + 1))
        rr_new.append(1 / (new.index(case["correct"]) + 1))
        top_base += base[0] == case["correct"]
        top_new += new[0] == case["correct"]
        if base != new:
            changed.append(case["id"])
    n = len(ds["cases"])
    return {
        "dataset": f"{ds['dataset']}@{ds['version']}", "synthetic": ds["synthetic"], "provenance": ds["provenance"],
        "n": n,
        "similarity_only": {"top1": round(top_base / n, 4), "mrr": round(sum(rr_base) / n, 4)},
        "reranked": {"top1": round(top_new / n, 4), "mrr": round(sum(rr_new) / n, 4)},
        "reordered_cases": changed,
    }


def bench_leadtime() -> dict[str, Any]:
    """Seeded synthetic histories: lognormal delivery days per supplier-category."""
    rng = random.Random(LEADTIME_SEED)
    rows = []
    for _ in range(300):
        median = rng.uniform(14, 90)
        sigma = rng.uniform(0.15, 0.5)
        draw = lambda m=median, s=sigma: max(1, round(rng.lognormvariate(0, s) * m))  # noqa: E731
        n_hist = rng.choice([0, 1, 2, 3, 5, 8, 12, 20])
        hist = [draw() for _ in range(n_hist)]
        cat_pool = [max(1, round(rng.lognormvariate(0, 0.4) * median * rng.uniform(0.8, 1.25))) for _ in range(10)]
        quoted = rng.choice([None, max(1, round(median / 7))])
        est = estimate_lead_time(supplier_category=hist, supplier_any=hist, category_any=cat_pool, quoted_weeks=quoted)
        actual = draw()
        rows.append((est, actual))
    by_basis: dict[str, list[tuple[Any, int]]] = {}
    for est, actual in rows:
        by_basis.setdefault(est.basis, []).append((est, actual))

    def summarize(items: list[tuple[Any, int]]) -> dict[str, Any]:
        ranged = [(e, a) for e, a in items if e.min_days is not None and e.max_days is not None]
        pointed = [(e, a) for e, a in items if e.expected_days is not None]
        return {
            "n": len(items),
            "interval_coverage": round(sum(e.min_days <= a <= e.max_days for e, a in ranged) / len(ranged), 4)
            if ranged else None,
            "mae_days": round(statistics.fmean(abs(e.expected_days - a) for e, a in pointed), 2) if pointed else None,
            "mean_confidence": round(statistics.fmean(e.confidence for e, _ in items), 3),
            "review_rate": round(sum(bool(e.review_reasons) for e, _ in items) / len(items), 4),
        }
    return {
        "dataset": f"leadtime_lognormal_seed{LEADTIME_SEED}", "synthetic": True,
        "provenance": "Generated in benchmarks/run.py: 300 supplier-category series, lognormal(σ∈[.15,.5]) around "
                      "a median of 14–90 days; one held-out next delivery per series. Nominal 80% interval "
                      "coverage is 80% when the model is right.",
        "overall": summarize(rows),
        "by_basis": {k: summarize(v) for k, v in sorted(by_basis.items())},
    }


def bench_prequal() -> dict[str, Any]:
    as_of = date(2026, 12, 5)
    from uuid import uuid4
    def cred(until: date | None, issuer: str | None = "Issuer", ref: str | None = "REF-1") -> CredentialFacts:
        return CredentialFacts(uuid4(), "Record", issuer, ref, until, None)
    cases = [
        ([], "INSUFFICIENT_EVIDENCE"),
        ([cred(date(2026, 1, 1))], "FAIL"),
        ([cred(date(2026, 12, 20))], "FLAG"),
        ([cred(None)], "FLAG"),
        ([cred(date(2027, 6, 1), issuer=None)], "FLAG"),
        ([cred(date(2027, 6, 1))], "PASS"),
        ([cred(date(2026, 1, 1)), cred(date(2027, 6, 1))], "PASS"),
    ]
    preds = [assess_category("license", c, as_of).status for c, _ in cases]
    labels = [y for _, y in cases]
    return {"dataset": "prequal_rules@1.0", "synthetic": True,
            "provenance": "Hand-written rule cases (expiry, completeness); one per rule branch.",
            "n": len(cases), "accuracy": round(sum(p == y for p, y in zip(preds, labels)) / len(cases), 4)}


def render(report: dict[str, Any]) -> str:
    s, r, lt, pq = report["speccheck"], report["rerank"], report["leadtime"], report["prequal"]
    lines = [
        "# ProcureAI specialist benchmarks", "",
        f"> **{SYNTHETIC_NOTICE}**", "",
        f"Run: {report['run_at']} · Python {report['python']} · {report['elapsed_s']} s · fully offline, no database.", "",
        "## T24 semantic SpecCheck", f"Dataset `{s['dataset']}` (n={s['n']}). {s['provenance']}", "",
        f"- Accuracy **{s['accuracy']:.2%}** · ECE (5-bin) {s['ece_5bin']} · escalation rate {s['escalation_rate']:.0%}",
        "- Caveat: this set was used to find and fix two parser bugs (mm² normalisation, one-sided units), "
        "so it is NOT a held-out test set; expect lower accuracy on new wording.",
        "", "| class | precision | recall | F1 | support |", "|---|---|---|---|---|",
    ]
    fmt = lambda v: "—" if v is None else f"{v:.2f}"  # noqa: E731
    for c, m in s["per_class"].items():
        lines.append(f"| {c} | {fmt(m['precision'])} | {fmt(m['recall'])} | {fmt(m['f1'])} | {m['support']} |")
    if s["errors"]:
        lines += ["", "Misclassified cases (known gaps):"]
        lines += [f"- `{e['case']['attribute']}` {e['case']['required']!r} vs {e['case']['quoted']!r}: "
                  f"expected {e['case']['label']}, got {e['predicted']} ({e['reason']})" for e in s["errors"]]
    lines += [
        "", "## T25 match re-ranking", f"Dataset `{r['dataset']}` (n={r['n']}). {r['provenance']}", "",
        "| ranking | top-1 | MRR |", "|---|---|---|",
        f"| similarity only (baseline) | {r['similarity_only']['top1']:.2f} | {r['similarity_only']['mrr']:.2f} |",
        f"| re-ranked | {r['reranked']['top1']:.2f} | {r['reranked']['mrr']:.2f} |",
        "", "## T20 lead-time ranges", f"{lt['provenance']}", "",
        "| basis | n | 80% interval coverage | MAE (days) | mean confidence | review rate |", "|---|---|---|---|---|---|",
    ]
    for k, m in [("overall", lt["overall"]), *lt["by_basis"].items()]:
        lines.append(f"| {k} | {m['n']} | {fmt(m['interval_coverage'])} | {m['mae_days'] if m['mae_days'] is not None else '—'} "
                     f"| {m['mean_confidence']} | {m['review_rate']:.0%} |")
    lines += ["", "Ranges are 80% log-normal prediction intervals (Student-t, inflated by √(1+1/n)). The "
              "previous empirical p10–p90 / min–max range covered 0.68 overall (0.61 for supplier history). "
              "Caveat: these synthetic histories are log-normal, which is exactly what the interval assumes, so "
              "this is a favourable test; category_history over-covers because other suppliers' deliveries are "
              "wider than this supplier's. Real delivery data has not been measured.",
              "", "## T22 pre-qualification rules", f"{pq['provenance']} Accuracy {pq['accuracy']:.0%} (n={pq['n']}).",
              "", "## Not benchmarked", "- T23 schedule risk, T26 evidence location, T29 OCR quality: no labelled "
              "dataset yet (OCR also needs Tesseract installed).", "- No real-world or production data was used."]
    return "\n".join(lines) + "\n"


def main() -> None:
    t0 = time.perf_counter()
    report: dict[str, Any] = {
        "notice": SYNTHETIC_NOTICE, "run_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "python": platform.python_version(),
        "speccheck": bench_speccheck(), "rerank": bench_rerank(), "leadtime": bench_leadtime(), "prequal": bench_prequal(),
    }
    report["elapsed_s"] = round(time.perf_counter() - t0, 3)
    OUT.mkdir(exist_ok=True)
    (OUT / "latest.json").write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    (OUT / "REPORT.md").write_text(render(report), encoding="utf-8")
    print(f"speccheck acc={report['speccheck']['accuracy']} rerank top1 {report['rerank']['similarity_only']['top1']}"
          f"->{report['rerank']['reranked']['top1']} leadtime coverage={report['leadtime']['overall']['interval_coverage']}"
          f" prequal acc={report['prequal']['accuracy']}")


if __name__ == "__main__":
    main()
