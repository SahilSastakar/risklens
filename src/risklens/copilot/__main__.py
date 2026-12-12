"""Ask the investigator a question, or build the policy index.

uv run --group copilot python -m risklens.copilot index
uv run --group copilot python -m risklens.copilot "What is the decline rate in AU-VIC?"
"""

from __future__ import annotations

import sys

from risklens.copilot.agent import ask
from risklens.copilot.data import connect
from risklens.copilot.search import build_index, openai_client


def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    client = openai_client()
    if sys.argv[1] == "index":
        print(f"indexed {build_index(client)} policy documents")
        return
    answer = ask(connect(), client, " ".join(sys.argv[1:]))
    print(answer.text)
    print(f"[tools: {', '.join(answer.calls) or 'none'}; {answer.seconds:.1f}s]")


if __name__ == "__main__":
    main()
