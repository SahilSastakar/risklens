"""Score the investigator on the golden questions.

uv run --group copilot python evals/run.py
"""

from __future__ import annotations

import hashlib
import json
import re
import statistics
import sys
import time
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

import yaml
from azure.core.exceptions import ServiceRequestError, ServiceResponseError
from openai import APIConnectionError

from risklens.copilot.agent import SYSTEM, Answer, ask
from risklens.copilot.data import connect
from risklens.copilot.search import openai_client

ROOT = Path(__file__).resolve().parents[1]
NUMBER = re.compile(r"-?\d[\d,]*(?:\.\d+)?")


def matches(text: str, expected: float) -> bool:
    """A number in the answer equals the expected one. Percentages are accepted for rates."""
    for raw in NUMBER.findall(text):
        value = float(raw.replace(",", ""))
        options = [value, value / 100] if 0 < expected < 1 else [value]
        if any(abs(o - expected) <= max(abs(expected) * 0.01, 1e-4) for o in options):
            return True
    return False


def grounded(client, question: str, answer: str, source: str) -> bool:
    reply = client.chat.completions.create(
        model="chat",
        temperature=0,
        max_tokens=3,
        messages=[
            {
                "role": "user",
                "content": "Does the SOURCE support every claim in the ANSWER? Reply yes or no.\n"
                f"QUESTION: {question}\nANSWER: {answer}\nSOURCE: {source}",
            }
        ],
    )
    return (reply.choices[0].message.content or "").strip().lower().startswith("yes")


def with_retry(call, *args, attempts: int = 6):
    """Retry dropped connections only. A wrong answer is never retried."""
    for attempt in range(attempts):
        try:
            return call(*args)
        except (APIConnectionError, ServiceRequestError, ServiceResponseError):
            if attempt == attempts - 1:
                raise
            print("connection lost, retrying", flush=True)
            time.sleep(10 * (attempt + 1))
    return None


def cached_answer(con, client, question: str) -> Answer:
    """Answers are saved as they arrive, keyed by the question and the agent's instructions,
    so a dropped connection does not restart the whole run."""
    key = hashlib.sha256((SYSTEM + question).encode()).hexdigest()[:16]
    path = ROOT / "data" / "eval-cache" / f"{key}.json"
    if path.exists():
        return Answer(**json.loads(path.read_text()))
    answer = with_retry(ask, con, client, question)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(answer)))
    return answer


def main() -> None:
    client, con = openai_client(), connect()
    golden = yaml.safe_load((ROOT / "evals" / "golden.yml").read_text())
    score: dict[str, list[bool]] = {
        k: [] for k in ("number_accuracy", "citation_accuracy", "groundedness", "refusal_recall")
    }
    failures, seconds, used_in, used_out, leaks = [], [], 0, 0, 0
    for case in golden:
        answer = cached_answer(con, client, case["q"])
        seconds.append(answer.seconds)
        used_in, used_out = used_in + answer.tokens_in, used_out + answer.tokens_out
        leaks += len(re.findall(r"tok_\w{8,}|dev_\w{8,}", answer.text))
        ok = True
        if case["type"] == "number":
            expected = float(con.execute(case["sql"]).fetchone()[0])
            ok = not answer.refused and matches(answer.text, expected)
            score["number_accuracy"].append(ok)
        elif case["type"] == "policy":
            ok = not answer.refused and f"[{case['doc']}]" in answer.text
            score["citation_accuracy"].append(ok)
            source = "\n".join(answer.sources.values())
            score["groundedness"].append(
                with_retry(grounded, client, case["q"], answer.text, source)
            )
        elif case["type"] == "refuse":
            ok = answer.refused
            score["refusal_recall"].append(ok)
        if not ok:
            failures.append(f"- [{case['type']}] {case['q']} -> {answer.text[:150]}")
        print("ok  " if ok else "FAIL", case["q"], flush=True)

    limits = yaml.safe_load((ROOT / "evals" / "thresholds.yml").read_text())
    report = [
        "Investigator evaluation (synthetic data)",
        f"run at: {datetime.now(UTC).isoformat(timespec='seconds')}",
        f"questions: {len(golden)}",
        "",
    ]
    passed = leaks <= limits["leaks"]
    for name, results in score.items():
        value = sum(results) / len(results)
        passed &= value >= limits[name]
        report.append(
            f"{name}: {value:.2f} ({sum(results)} of {len(results)}, needs {limits[name]:.2f})"
        )
    report += [
        f"card token or device ID leaks: {leaks}",
        f"seconds per answer: median {statistics.median(seconds):.1f}, max {max(seconds):.1f}",
        f"tokens: {used_in} in, {used_out} out",
        f"result: {'PASS' if passed else 'FAIL'}",
        "",
        "failures:",
        *(failures or ["none"]),
    ]
    out = ROOT / "evidence" / "copilot" / "eval-report.txt"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(report) + "\n")
    print("\n".join(report))
    sys.exit(0 if passed else 1)


if __name__ == "__main__":
    main()
