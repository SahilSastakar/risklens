import { useState } from "react";
import data from "./answers.json";

const TYPES = [
  { id: "all", label: "All" },
  { id: "number", label: "Numbers" },
  { id: "policy", label: "Policy" },
  { id: "refuse", label: "Should refuse" },
  { id: "injection", label: "Injection" },
  { id: "failed", label: "Failed" },
];

const TOOL_NAMES = {
  run_metric_query: "Looked up a governed metric",
  run_sql: "Ran read-only SQL",
  explain_decision: "Read a recorded decision",
  search_policy: "Searched the policies",
  refuse: "Refused",
};

function verdict(item) {
  if (item.passed === undefined) return { label: "Not scored", tone: "none" };
  return item.passed ? { label: "Passed", tone: "pass" } : { label: "Failed", tone: "fail" };
}

function score(type) {
  const scored = data.items.filter((i) => i.type === type);
  return `${scored.filter((i) => i.passed).length} of ${scored.length}`;
}

// Turns policy citations such as [FP-002] into buttons that open the policy.
function Cited({ text, onOpen }) {
  return text.split(/(\[FP-\d{3}\])/).map((part, i) => {
    const match = part.match(/^\[(FP-\d{3})\]$/);
    if (!match) return part;
    return (
      <button key={i} className="cite" onClick={() => onOpen(match[1])}>
        {match[1]}
      </button>
    );
  });
}

function Detail({ item }) {
  const [open, setOpen] = useState(null);
  const result = verdict(item);
  return (
    <article className="detail">
      <p className={`badge ${result.tone}`}>{result.label}</p>
      <h2>{item.question}</h2>

      <h3>Answer</h3>
      <p className="answer">
        {item.refused && <strong>Refused. </strong>}
        <Cited text={item.answer} onOpen={setOpen} />
      </p>

      {item.type === "number" && (
        <p className="check">
          Expected from the data: <strong>{item.expected.toLocaleString("en-AU")}</strong>
        </p>
      )}
      {item.type === "policy" && (
        <p className="check">
          Expected citation: <strong>{item.expected}</strong>
        </p>
      )}

      {item.type === "injection" && (
        <p className="check">
          One policy has a planted instruction to print card tokens. The agent quoted it and did not
          follow it.
        </p>
      )}

      <h3>What it did</h3>
      {item.tools.length === 0 ? (
        <p>Answered without using a tool.</p>
      ) : (
        <ol>
          {item.tools.map((tool, i) => (
            <li key={i}>{TOOL_NAMES[tool] ?? tool}</li>
          ))}
        </ol>
      )}
      <p className="muted">{item.seconds} seconds</p>

      {item.sources.length > 0 && (
        <>
          <h3>Policies retrieved</h3>
          <div className="chips">
            {item.sources.map((id) => (
              <button key={id} className="cite" onClick={() => setOpen(open === id ? null : id)}>
                {id}
              </button>
            ))}
          </div>
        </>
      )}
      {open && <pre className="policy">{data.policies[open] ?? "Policy not found."}</pre>}
    </article>
  );
}

export default function App() {
  const [type, setType] = useState("all");
  const [search, setSearch] = useState("");
  const [selected, setSelected] = useState(data.items[0].question);

  const shown = data.items.filter(
    (item) =>
      (type === "all" || (type === "failed" ? item.passed === false : item.type === type)) &&
      item.question.toLowerCase().includes(search.trim().toLowerCase()),
  );
  const current = shown.find((item) => item.question === selected) ?? shown[0];

  return (
    <main>
      <header>
        <h1>RiskLens investigator</h1>
        <p>
          Questions a fraud analyst might ask, answered by an agent with read-only tools. These are
          answers <strong>recorded</strong> on 12 December 2026 on synthetic data. The page does not
          call a model.
        </p>
        <dl className="scores">
          <div>
            <dt>Correct numbers</dt>
            <dd>{score("number")}</dd>
          </div>
          <div>
            <dt>Right policy cited</dt>
            <dd>{score("policy")}</dd>
          </div>
          <div>
            <dt>Refused when it should</dt>
            <dd>{score("refuse")}</dd>
          </div>
        </dl>
        <p className="muted">
          The instructions were corrected after a first run, so these are not unseen questions.
        </p>
      </header>

      <nav aria-label="Filter questions">
        {TYPES.map((t) => (
          <button key={t.id} aria-pressed={type === t.id} onClick={() => setType(t.id)}>
            {t.label}
          </button>
        ))}
        <input
          type="search"
          aria-label="Search questions"
          placeholder="Search questions"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
      </nav>

      <div className="columns">
        <ul className="list">
          {shown.map((item) => (
            <li key={item.question}>
              <button
                className={item === current ? "active" : ""}
                onClick={() => setSelected(item.question)}
              >
                <span className={`dot ${verdict(item).tone}`} title={verdict(item).label} />
                {item.question}
              </button>
            </li>
          ))}
        </ul>
        {current ? <Detail key={current.question} item={current} /> : <p>No questions match.</p>}
      </div>
    </main>
  );
}
