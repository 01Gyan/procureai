# ProcureAI specialist benchmarks

> **SYNTHETIC benchmark — constructed cases, not real-world performance.**

Run: 2026-12-05T12:30:33+00:00 · Python 3.13.7 · 0.028 s · fully offline, no database.

## T24 semantic SpecCheck
Dataset `speccheck_semantic@1.0` (n=36). Hand-written by the ProcureAI team (2026-12-05) from typical LV electrical BOQ wording. Labels are the expected engineering verdict, written BEFORE running the classifier. Not drawn from any real supplier or project.

- Accuracy **100.00%** · ECE (5-bin) 0.1597 · escalation rate 33%
- Caveat: this set was used to find and fix two parser bugs (mm² normalisation, one-sided units), so it is NOT a held-out test set; expect lower accuracy on new wording.

| class | precision | recall | F1 | support |
|---|---|---|---|---|
| COMPLIANT | 1.00 | 1.00 | 1.00 | 18 |
| DEVIATION | 1.00 | 1.00 | 1.00 | 12 |
| MISSING | 1.00 | 1.00 | 1.00 | 2 |
| UNCLEAR | 1.00 | 1.00 | 1.00 | 4 |

## T25 match re-ranking
Dataset `match_rerank@1.0` (n=8). Hand-constructed candidate sets (2026-12-05). Each set has one labelled correct quote line; signals mimic what matching + SpecCheck produce. Designed to include lexical traps (high similarity, wrong spec). Not real supplier data.

| ranking | top-1 | MRR |
|---|---|---|
| similarity only (baseline) | 0.38 | 0.69 |
| re-ranked | 1.00 | 1.00 |

## T20 lead-time ranges
Generated in benchmarks/run.py: 300 supplier-category series, lognormal(σ∈[.15,.5]) around a median of 14–90 days; one held-out next delivery per series. Nominal p10–p90 interval coverage is 80% when the model is right.

| basis | n | 80% interval coverage | MAE (days) | mean confidence | review rate |
|---|---|---|---|---|---|
| overall | 300 | 0.88 | 16.64 | 0.609 | 52% |
| category_history | 110 | 0.95 | 13.78 | 0.472 | 100% |
| supplier_category_history | 190 | 0.83 | 18.29 | 0.689 | 24% |

Ranges are 80% log-normal prediction intervals (Student-t, inflated by √(1+1/n)). The previous empirical p10–p90 / min–max range covered 0.68 overall (0.61 for supplier history). Caveat: these synthetic histories are log-normal, which is exactly what the interval assumes, so this is a favourable test; category_history over-covers because other suppliers' deliveries are wider than this supplier's. Real delivery data has not been measured.

## T22 pre-qualification rules
Hand-written rule cases (expiry, completeness); one per rule branch. Accuracy 100% (n=7).

## Not benchmarked
- T23 schedule risk, T26 evidence location, T29 OCR quality: no labelled dataset yet (OCR also needs Tesseract installed).
- No real-world or production data was used.
