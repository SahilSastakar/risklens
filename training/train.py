"""Train the fraud model from the decision ledger and export it to ONNX.

Inputs are the features as they stood at decision time, read from the silver
export. Nothing is recomputed from later events. Labels are rebuilt from the
generator seeds used by the load runs, the way chargebacks arrive separately.

The split is by time: train on the earlier 70 percent, test on the later 30.

  uv run --group train python training/train.py
"""

from __future__ import annotations

import itertools
import json
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import onnxruntime as ort
import pandas as pd
from scipy.stats import ks_2samp
from skl2onnx import convert_sklearn
from skl2onnx.common.data_types import FloatTensorType
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, roc_auc_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from risklens.common.schemas import Features, Transaction
from risklens.generator.synthetic import SyntheticGenerator
from risklens.scoring_api.model import FEATURE_ORDER, feature_vector
from risklens.scoring_api.settings import Settings

ROOT = Path(__file__).resolve().parents[1]
LEDGER = ROOT / "data" / "export" / "silver_decisions.parquet"
# Seeds passed to the load generator during the recorded runs.
SEEDS = (7, 101, 201, 202, 203, 204, 205, 206)
EVENTS_PER_SEED = 37_000


def load_labels() -> dict[str, bool]:
    labels: dict[str, bool] = {}
    for seed in SEEDS:
        events = SyntheticGenerator(seed=seed).events()
        for item in itertools.islice(events, EVENTS_PER_SEED):
            labels[str(item.txn.transaction_id)] = item.is_fraud
    return labels


def build_matrix(ledger: pd.DataFrame) -> np.ndarray:
    rows = []
    for record in ledger.to_dict("records"):
        txn = Transaction(**{k: record[k] for k in Transaction.model_fields if k in record})
        features = Features(**{k: record[k] for k in Features.model_fields})
        rows.append(feature_vector(txn, features))
    return np.asarray(rows, dtype=np.float32)


def psi(expected: np.ndarray, actual: np.ndarray, edges: np.ndarray) -> float:
    """Population Stability Index over frozen bin edges."""
    e = np.bincount(np.searchsorted(edges, expected), minlength=len(edges) + 1) / len(expected)
    a = np.bincount(np.searchsorted(edges, actual), minlength=len(edges) + 1) / len(actual)
    e, a = np.clip(e, 1e-6, None), np.clip(a, 1e-6, None)
    return float(np.sum((a - e) * np.log(a / e)))


def band(value: float) -> str:
    return "green" if value < 0.10 else "amber" if value < 0.25 else "red"


def at_review_rate(y: np.ndarray, scores: np.ndarray, rate: float) -> tuple[float, float]:
    """Recall and precision when only the top `rate` share of payments is reviewed."""
    k = max(1, int(len(y) * rate))
    top = np.argsort(-scores, kind="stable")[:k]
    return float(y[top].sum() / y.sum()), float(y[top].mean())


def confusion(y: np.ndarray, flagged: np.ndarray) -> str:
    tp = int((flagged & y).sum())
    fp = int((flagged & ~y).sum())
    precision = tp / (tp + fp) if tp + fp else 0.0
    return (
        f"flagged {int(flagged.sum())}, fraud caught {tp} of {int(y.sum())} "
        f"(recall {tp / y.sum():.2f}, precision {precision:.2f})"
    )


def main() -> None:
    labels = load_labels()
    ledger = pd.read_parquet(LEDGER)
    total = len(ledger)
    ledger = ledger[ledger.transaction_id.isin(labels.keys()) & ~ledger.degraded]
    ledger = ledger.sort_values("event_time", kind="stable").reset_index(drop=True)
    y = ledger.transaction_id.map(labels).to_numpy(dtype=bool)
    x = build_matrix(ledger)

    cut = int(len(ledger) * 0.7)
    x_train, x_test, y_train, y_test = x[:cut], x[cut:], y[:cut], y[cut:]

    pipeline = Pipeline(
        [("scale", StandardScaler()), ("lr", LogisticRegression(max_iter=2000, C=0.5))]
    )
    pipeline.fit(x_train, y_train)

    onnx_model = convert_sklearn(
        pipeline,
        initial_types=[("features", FloatTensorType([None, len(FEATURE_ORDER)]))],
        options={id(pipeline): {"zipmap": False}},
    )
    version = f"logreg-{datetime.now(UTC):%Y%m%d}"
    (ROOT / "models" / "model.onnx").write_bytes(onnx_model.SerializeToString())
    (ROOT / "models" / "model.json").write_text(
        json.dumps(
            {
                "version": version,
                "features": list(FEATURE_ORDER),
                # Also used by the browser demo.
                "mean": pipeline.named_steps["scale"].mean_.tolist(),
                "scale": pipeline.named_steps["scale"].scale_.tolist(),
                "coef": pipeline.named_steps["lr"].coef_[0].tolist(),
                "intercept": float(pipeline.named_steps["lr"].intercept_[0]),
            },
            indent=2,
        )
        + "\n"
    )

    train_scores = pipeline.predict_proba(x_train)[:, 1]
    test_scores = pipeline.predict_proba(x_test)[:, 1]

    # The exported model must agree with the one that was trained.
    session = ort.InferenceSession(onnx_model.SerializeToString())
    onnx_scores = session.run(["probabilities"], {"features": x_test})[0][:, 1]
    parity = float(np.max(np.abs(onnx_scores - test_scores)))

    settings = Settings()
    rules_flag = ledger.decision.to_numpy()[cut:] != "approve"
    model_flag = test_scores >= settings.threshold_step_up

    auc = roc_auc_score(y_test, test_scores)
    recall_1, precision_1 = at_review_rate(y_test, test_scores, 0.01)
    edges = np.unique(np.quantile(train_scores, np.linspace(0.1, 0.9, 9)))
    score_psi = psi(train_scores, test_scores, edges)
    coefs = sorted(
        zip(FEATURE_ORDER, pipeline.named_steps["lr"].coef_[0], strict=True),
        key=lambda item: -abs(item[1]),
    )

    report = [
        "RiskLens model report (synthetic data, so these describe the model, not real fraud)",
        f"run at: {datetime.now(UTC).isoformat(timespec='seconds')}",
        f"version: {version}",
        f"ledger rows: {total}, used: {len(ledger)} (labelled and not degraded)",
        f"split by time: train {cut} rows ({int(y_train.sum())} fraud), "
        f"test {len(ledger) - cut} rows ({int(y_test.sum())} fraud)",
        "",
        f"PR-AUC: {average_precision_score(y_test, test_scores):.3f} "
        f"(fraud base rate {y_test.mean():.4f})",
        f"ROC-AUC: {auc:.3f}   Gini: {2 * auc - 1:.3f}",
        f"KS: {ks_2samp(test_scores[y_test], test_scores[~y_test]).statistic:.3f}",
        f"review top 1 percent: recall {recall_1:.2f}, precision {precision_1:.2f}",
        "",
        f"at step_up threshold {settings.threshold_step_up}:",
        f"  model alone: {confusion(y_test, model_flag)}",
        f"  rules alone: {confusion(y_test, rules_flag)}",
        f"  rules or model: {confusion(y_test, rules_flag | model_flag)}",
        "",
        f"score PSI, train window vs test window: {score_psi:.4f} ({band(score_psi)})",
        f"ONNX vs scikit-learn, largest score difference: {parity:.6f}",
        "",
        "coefficients on standardised features:",
        *[f"  {name}: {value:+.3f}" for name, value in coefs],
    ]
    out = ROOT / "evidence" / "model" / "model-report.txt"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(report) + "\n")
    print("\n".join(report))


if __name__ == "__main__":
    main()
