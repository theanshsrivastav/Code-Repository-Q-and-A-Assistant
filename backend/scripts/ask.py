"""CLI helper to ask a question against a running API server."""

import argparse
import json
import sys

import httpx


def main() -> None:
    parser = argparse.ArgumentParser(description="Ask a question via the Repo Q&A API.")
    parser.add_argument("--api", default="http://localhost:8000", help="Backend base URL")
    parser.add_argument("--repo-id", required=True, help="Indexed repo_id from /repos")
    parser.add_argument("question", help="Natural language question about the code")
    args = parser.parse_args()

    url = f"{args.api.rstrip('/')}/ask"
    resp = httpx.post(
        url,
        json={"repo_id": args.repo_id, "question": args.question},
        timeout=60.0,
    )
    if resp.status_code >= 400:
        print(f"Error {resp.status_code}: {resp.text}", file=sys.stderr)
        sys.exit(1)

    data = resp.json()
    print("\n=== Answer ===")
    print(data["answer"])
    print("\n=== Citations ===")
    for c in data["citations"]:
        sym = f" ({c['symbol']})" if c.get("symbol") else ""
        print(f"  [{c['number']}] {c['path']}:{c['start_line']}-{c['end_line']}{sym}")
    if data["unverified"]:
        print("\n=== Unverified ===")
        for item in data["unverified"]:
            print(f"  - {item}")
    print(
        f"\nlatency_ms={data['latency_ms']} tokens={data['tokens']} cached={data['cached']}"
    )
    print(json.dumps({"ask_id": data["ask_id"]}))


if __name__ == "__main__":
    main()
