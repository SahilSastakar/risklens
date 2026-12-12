"""Compare models on the same time split, gate a candidate, and write the monitoring report.

  deployed     logistic regression (what the API serves)
  champion     LightGBM candidate
  scorecard    binned logistic regression, the kind a risk team reads line by line

The replay gate scores the recorded test window with a candidate. It fails if
recall at a 1 percent review rate drops, or if the score PSI is red.

  uv run --group train python training/compare.py
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import lightgbm as lgb
import numpy as np
import onnxruntime as ort
import pandas as pd
from onnxmltools import convert_lightgbm
from onnxmltools.convert.common.data_types import FloatTensorType
from scipy.stats import ks_2samp
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import KBinsDiscretizer, StandardScaler
from train import LEDGER, at_review_rate, band, build_matrix, load_labels, psi

from risklens.scoring_api.model import FEATURE_ORDER

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "evidence" / "model"
REVIEW_RATE = 0.01
# Assumed cost of stepping up a genuine payment. A missed fraud costs its amount.
FRICTION_AUD = 5.0


def interval(y: np.ndarray, scores: np.ndarray, rounds: int = 500) -> tuple[float, float]:
    """95 percent bootstrap interval for PR-AUC."""
    rng = np.random.default_rng(7)
    values = []
    for _ in range(rounds):
        index = rng.integers(0, len(y), len(y))
        if y[index].any():
            values.append(average_precision_score(y[index], scores[index]))
    low, high = np.percentile(values, [2.5, 97.5])
    return float(low), float(high)


def summary(name: str, y: np.ndarray, scores: np.ndarray) -> str:
    low, high = interval(y, scores)
    auc = roc_auc_score(y, scores)
    recall, precision = at_review_rate(y, scores, REVIEW_RATE)
    ks = ks_2samp(scores[y], scores[~y]).statistic
    return (
        f"{name:10s} PR-AUC {average_precision_score(y, scores):.3f} "
        f"(95% {low:.3f} to {high:.3f})  Gini {2 * auc - 1:.3f}  KS {ks:.3f}  "
        f"Brier {brier_score_loss(y, scores):.5f}  recall@1% {recall:.2f}  "
        f"precision@1% {precision:.2f}"
    )


def best_threshold(y: np.ndarray, scores: np.ndarray, amount: np.ndarray) -> float:
    grid = np.arange(0.02, 0.96, 0.02)
    cost = [
        amount[y & (scores < t)].sum() + FRICTION_AUD * (~y & (scores >= t)).sum() for t in grid
    ]
    return float(grid[int(np.argmin(cost))])


def edges_of(values: np.ndarray) -> np.ndarray:
    return np.unique(np.quantile(values, np.linspace(0.1, 0.9, 9)))


def main() -> None:
    labels = load_labels()
    ledger = pd.read_parquet(LEDGER)
    ledger = ledger[ledger.transaction_id.isin(labels.keys()) & ~ledger.degraded]
    ledger = ledger.sort_values("event_time", kind="stable").reset_index(drop=True)
    y = ledger.transaction_id.map(labels).to_numpy(dtype=bool)
    x = build_matrix(ledger)
    amount = ledger.amount.to_numpy()
    cut = int(len(ledger) * 0.7)
    x_train, x_test, y_train, y_test = x[:cut], x[cut:], y[:cut], y[cut:]

    models = {
        "deployed": Pipeline(
            [("scale", StandardScaler()), ("lr", LogisticRegression(max_iter=2000, C=0.5))]
        ),
        "champion": lgb.LGBMClassifier(
            n_estimators=60,
            num_leaves=7,
            learning_rate=0.05,
            min_child_samples=50,
            reg_lambda=5.0,
            random_state=7,
            verbose=-1,
        ),
        "scorecard": Pipeline(
            [
                ("bins", KBinsDiscretizer(n_bins=5, encode="onehot", strategy="uniform")),
                ("lr", LogisticRegression(max_iter=2000, C=0.5)),
            ]
        ),
    }
    scores = {}
    for name, model in models.items():
        model.fit(x_train, y_train)
        scores[name] = (model.predict_proba(x_train)[:, 1], model.predict_proba(x_test)[:, 1])

    onnx_model = convert_lightgbm(
        models["champion"].booster_,
        initial_types=[("features", FloatTensorType([None, len(FEATURE_ORDER)]))],
        zipmap=False,
    )
    candidate = ROOT / "models" / "candidates" / "champion.onnx"
    candidate.parent.mkdir(exist_ok=True)
    candidate.write_bytes(onnx_model.SerializeToString())
    session = ort.InferenceSession(onnx_model.SerializeToString())
    onnx_scores = session.run(None, {"features": x_test})[1][:, 1]
    parity = float(np.max(np.abs(onnx_scores - scores["champion"][1])))

    base_recall = at_review_rate(y_test, scores["deployed"][1], REVIEW_RATE)[0]
    report = [
        "Model comparison on the same time split (synthetic data)",
        f"run at: {datetime.now(UTC).isoformat(timespec='seconds')}",
        f"train {cut} rows ({int(y_train.sum())} fraud), "
        f"test {len(y_test)} rows ({int(y_test.sum())} fraud)",
        "",
        *[summary(name, y_test, s[1]) for name, s in scores.items()],
        "",
        f"champion ONNX vs LightGBM, largest score difference: {parity:.6f}",
        "",
        f"replay gate (recall@1% not below {base_recall:.2f}, score PSI not red):",
    ]
    for name in ("champion", "scorecard"):
        recall = at_review_rate(y_test, scores[name][1], REVIEW_RATE)[0]
        drift = psi(scores[name][0], scores[name][1], edges_of(scores[name][0]))
        verdict = "PASS" if recall >= base_recall and drift < 0.25 else "BLOCKED"
        report.append(f"  {name}: recall {recall:.2f}, PSI {drift:.4f} -> {verdict}")

    report += [
        "",
        f"thresholds from a cost matrix (missed fraud = its amount, "
        f"genuine step up = {FRICTION_AUD:.0f} AUD), chosen on train, costed on test:",
    ]
    for name, (train_scores, test_scores) in scores.items():
        t = best_threshold(y_train, train_scores, amount[:cut])
        missed = amount[cut:][y_test & (test_scores < t)].sum()
        friction = int((~y_test & (test_scores >= t)).sum())
        report.append(
            f"  {name}: threshold {t:.2f}, missed fraud {missed:,.0f} AUD, "
            f"genuine payments stepped up {friction}"
        )

    # Test-window scores for the independent check in R (data/ is not committed).
    pd.DataFrame({"fraud": y_test.astype(int), **{n: s[1] for n, s in scores.items()}}).to_csv(
        ROOT / "data" / "test_scores.csv", index=False
    )

    contributions = models["champion"].booster_.predict(x_test, pred_contrib=True)[:, :-1]
    importance = sorted(
        zip(FEATURE_ORDER, np.abs(contributions).mean(axis=0), strict=True), key=lambda p: -p[1]
    )
    report += ["", "champion, mean absolute SHAP value per feature:"]
    report += [f"  {name}: {value:.3f}" for name, value in importance]
    (OUT / "model-comparison.txt").write_text("\n".join(report) + "\n")
    print("\n".join(report))

    train_scores, test_scores = scores["deployed"]
    score_psi = psi(train_scores, test_scores, edges_of(train_scores))
    monitoring = [
        "Monitoring report for the deployed model (synthetic data)",
        f"run at: {datetime.now(UTC).isoformat(timespec='seconds')}",
        "baseline: train window. current: test window. Bins frozen on the baseline.",
        "",
        f"score PSI {score_psi:.4f} ({band(score_psi)})",
        "",
        "CSI per input:",
    ]
    for i, name in enumerate(FEATURE_ORDER):
        value = psi(x_train[:, i], x_test[:, i], edges_of(x_train[:, i]))
        monitoring.append(f"  {name}: {value:.4f} ({band(value)})")
    monitoring += ["", "fraud rate by score band (test window):"]
    bands = [0, 0.001, 0.005, 0.02, 0.1, 0.3, 0.8, 1.01]
    for low, high in zip(bands[:-1], bands[1:], strict=True):
        inside = (test_scores >= low) & (test_scores < high)
        if inside.any():
            monitoring.append(
                f"  {low:.3f} to {min(high, 1):.3f}: {int(inside.sum()):6d} payments, "
                f"fraud rate {y_test[inside].mean():.4f}, "
                f"mean score {test_scores[inside].mean():.4f}"
            )
    (OUT / "monitoring-report.txt").write_text("\n".join(monitoring) + "\n")
    print("\n" + "\n".join(monitoring))


if __name__ == "__main__":
    main()
