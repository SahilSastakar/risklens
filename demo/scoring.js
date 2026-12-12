// Browser copy of the scorer: the same features, rules and model weights as the API.
// demo/check_parity.py compares this with the Python code on the recorded ledger.
(function (root) {
  const HIGH_RISK = new Set(["gift_cards", "crypto", "electronics", "money_transfer"]);

  const RULES = [
    ["R_BLOCKED_MERCHANT", "decline", "Merchant is on the blocked list",
      (t) => t.merchant_id === "m_blocked_001"],
    ["R_VELOCITY_1M", "decline", "5 or more earlier attempts on this card in the last minute",
      (t, f) => f.attempts_1m >= 5],
    ["R_CARD_TESTING", "decline", "8 or more attempts in 5 minutes with a small amount",
      (t, f) => f.attempts_5m >= 8 && t.amount < 5],
    ["R_IMPOSSIBLE_TRAVEL", "step_up", "Card used from a different country within the last hour",
      (t, f) => f.impossible_travel],
    ["R_GEO_HIGH_AMOUNT", "step_up", "Foreign IP country and amount above 1,000",
      (t, f) => f.country_mismatch && t.amount > 1000],
    ["R_NEW_DEVICE_HIGH_AMOUNT", "step_up", "New device and amount over 5x the card average",
      (t, f) => f.first_seen_device && f.amount_over_avg > 5],
  ];

  const SEVERITY = { approve: 0, step_up: 1, decline: 2 };
  const strictest = (a, b) => (SEVERITY[a] >= SEVERITY[b] ? a : b);

  function emptyState() {
    return { events: [], devices: new Set() };
  }

  // Features as they stood before this payment.
  function features(state, t) {
    const within = (seconds) => state.events.filter((e) => e.ts >= t.ts - seconds);
    const sameDevice = state.events.filter((e) => e.device_id === t.device_id && e.ts >= t.ts - 3600);
    const total = state.events.reduce((sum, e) => sum + e.amount, 0);
    const average = state.events.length ? total / state.events.length : 0;
    const last = state.events[state.events.length - 1];
    return {
      attempts_1m: within(60).length,
      attempts_5m: within(300).length,
      attempts_60m: within(3600).length,
      distinct_merchants_device_60m: new Set(sameDevice.map((e) => e.merchant_id)).size,
      amount_over_avg: average ? Math.round((t.amount / average) * 10000) / 10000 : 1,
      first_seen_device: state.devices.size > 0 && !state.devices.has(t.device_id),
      country_mismatch: t.ip_country !== t.home_country,
      impossible_travel: Boolean(last && last.ip_country !== t.ip_country && t.ts - last.ts <= 3600),
    };
  }

  function remember(state, t) {
    state.events.push(t);
    state.devices.add(t.device_id);
  }

  function vector(t, f) {
    return [
      f.attempts_1m, f.attempts_5m, f.attempts_60m, f.distinct_merchants_device_60m,
      Math.log1p(Math.max(f.amount_over_avg, 0)),
      +f.first_seen_device, +f.country_mismatch, +f.impossible_travel,
      Math.log1p(t.amount),
      +(t.channel === "online"),
      +HIGH_RISK.has(t.merchant_category),
      +t.is_first_time_merchant,
    ];
  }

  function probability(model, x) {
    let z = model.intercept;
    for (let i = 0; i < x.length; i++) z += model.coef[i] * ((x[i] - model.mean[i]) / model.scale[i]);
    return 1 / (1 + Math.exp(-z));
  }

  // degraded = the feature store is down: rules only, on what the payment itself says.
  function decide(model, t, f, degraded) {
    const used = degraded
      ? {
          attempts_1m: 0, attempts_5m: 0, attempts_60m: 0, distinct_merchants_device_60m: 0,
          amount_over_avg: 1, first_seen_device: false,
          country_mismatch: t.ip_country !== t.home_country, impossible_travel: false,
        }
      : f;
    let action = "approve";
    const fired = [];
    for (const [code, ruleAction, text, check] of RULES) {
      if (check(t, used)) {
        fired.push({ code, text });
        action = strictest(action, ruleAction);
      }
    }
    let score = null;
    if (!degraded) {
      score = probability(model, vector(t, used));
      const modelAction = score >= 0.8 ? "decline" : score >= 0.3 ? "step_up" : "approve";
      if (modelAction !== "approve") fired.push({ code: "MODEL_HIGH_RISK", text: "Model score is high" });
      action = strictest(action, modelAction);
    }
    return { decision: action, score, reasons: fired, features: used, degraded };
  }

  const api = { emptyState, features, remember, vector, probability, decide };
  if (typeof module !== "undefined") module.exports = api;
  else root.Scorer = api;
})(typeof window !== "undefined" ? window : globalThis);
