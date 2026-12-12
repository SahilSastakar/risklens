"""In-process model scoring with ONNX Runtime.

The same `feature_vector` function is used by training and serving, so the
two cannot disagree on feature order or encoding.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

import numpy as np

from risklens.common.schemas import Features, Transaction

log = logging.getLogger(__name__)

HIGH_RISK_CATEGORIES = frozenset({"gift_cards", "crypto", "electronics", "money_transfer"})

FEATURE_ORDER: tuple[str, ...] = (
    "attempts_1m",
    "attempts_5m",
    "attempts_60m",
    "distinct_merchants_device_60m",
    "log_amount_over_avg",
    "first_seen_device",
    "country_mismatch",
    "impossible_travel",
    "log_amount",
    "is_online",
    "high_risk_category",
    "is_first_time_merchant",
)


def feature_vector(txn: Transaction, f: Features) -> list[float]:
    return [
        float(f.attempts_1m),
        float(f.attempts_5m),
        float(f.attempts_60m),
        float(f.distinct_merchants_device_60m),
        float(np.log1p(max(f.amount_over_avg, 0.0))),
        float(f.first_seen_device),
        float(f.country_mismatch),
        float(f.impossible_travel),
        float(np.log1p(txn.amount)),
        float(txn.channel == "online"),
        float(txn.merchant_category in HIGH_RISK_CATEGORIES),
        float(txn.is_first_time_merchant),
    ]


class Model:
    """Wraps an ONNX classifier. If no model file exists, scoring is skipped (rules only)."""

    def __init__(self, path: str) -> None:
        self.session = None
        self.version = "none"
        self.input_name = ""
        self.prob_output = ""
        self.weights: dict = {}
        model_file = Path(path)
        if not model_file.exists():
            log.info("no model at %s, running rules only", path)
            return
        import onnxruntime as ort

        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 1
        self.session = ort.InferenceSession(
            str(model_file), opts, providers=["CPUExecutionProvider"]
        )
        self.input_name = self.session.get_inputs()[0].name
        outputs = [o.name for o in self.session.get_outputs()]
        self.prob_output = "probabilities" if "probabilities" in outputs else outputs[-1]
        meta_file = model_file.with_suffix(".json")
        if meta_file.exists():
            meta = json.loads(meta_file.read_text())
            self.version = meta.get("version", model_file.stem)
            if "coef" in meta:
                self.weights = meta
        else:
            self.version = model_file.stem
        log.info("loaded model %s", self.version)

    @property
    def loaded(self) -> bool:
        return self.session is not None

    def score(self, vector: list[float]) -> float | None:
        if self.session is None:
            return None
        x = np.asarray([vector], dtype=np.float32)
        (probs,) = self.session.run([self.prob_output], {self.input_name: x})
        row = probs[0]
        # skl2onnx with zipmap disabled gives an array [p0, p1].
        return float(row[1] if np.ndim(row) else row)

    def top_factors(self, vector: list[float], count: int = 3) -> list[str]:
        """The features that pushed this score up the most.

        For a linear model, coef * (value - mean) / scale is the exact SHAP value.
        """
        if not self.weights:
            return []
        w = self.weights
        parts = zip(FEATURE_ORDER, vector, w["coef"], w["mean"], w["scale"], strict=True)
        pushes = [(coef * (x - mean) / scale, name) for name, x, coef, mean, scale in parts]
        return [name for push, name in sorted(pushes, reverse=True)[:count] if push > 0]
