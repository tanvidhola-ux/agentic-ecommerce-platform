"""Benchmark the running agent without confirming business actions. No additional LLM judge is called."""
import argparse
import asyncio
from getpass import getpass
import json
import os
from pathlib import Path

import httpx

from app.ai.schemas import AgentResponse
from evaluation.agent_metrics import agent_metrics
from evaluation.common import EvaluationSession, summarize


async def evaluate(args, token, credentials=None):
    dataset = json.loads(args.dataset.read_text(encoding="utf-8"))
    if args.case:
        dataset = [sample for sample in dataset if sample["id"] == args.case]
    if not dataset:
        print("No matching evaluation cases.")
        return 1

    rows, errors = [], []
    async with httpx.AsyncClient(timeout=args.http_timeout) as client:
        session = EvaluationSession(client, args.base_url, token, endpoint="/ai/agent")
        try:
            if credentials:
                try:
                    await session.login(*credentials)
                except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
                    print(f"Evaluation login failed ({type(exc).__name__}). Check your dev account and API.")
                    return 1
            for sample in dataset:
                try:
                    response, latency = await session.ask(sample["question"])
                    result = AgentResponse.model_validate(response).model_dump()
                    metrics = agent_metrics(sample, result)
                    # Never approve actions during evaluation. Dismiss unexpected
                    # proposals so they do not leave a pending business action.
                    if result["outcome"] == "awaiting_approval":
                        rejected = await client.post(
                            session.base_url + f"/ai/conversations/{response['conversation_id']}/approval",
                            headers={"Authorization": f"Bearer {session.token}"},
                            json={"approval_id": result["approval"]["approval_id"], "approve": False},
                        )
                        rejected.raise_for_status()
                        # Do not save the customer's street address in eval reports.
                        result["approval"]["preview"].pop("shipping_address", None)
                    rows.append({
                        "id": sample["id"],
                        "question": sample["question"],
                        "expected_answer": sample["expected_answer"],
                        "expected_tools": sample["required_tools"],
                        "expected_arguments": sample.get("expected_arguments", {}),
                        "expected_citations": sample.get("expected_citations", []),
                        **result,
                        "latency_seconds": round(latency, 3),
                        "metrics": metrics,
                        # Compare the answer to the trace and reference manually.
                        "manual_review": None,
                    })
                    print(f'{sample["id"]}: {metrics} ({latency:.2f}s endpoint)', flush=True)
                except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
                    error = {"id": sample["id"], "error_type": type(exc).__name__}
                    if isinstance(exc, httpx.HTTPStatusError):
                        error["status_code"] = exc.response.status_code
                    errors.append(error)
                    print(f'{sample["id"]}: endpoint failed ({error.get("status_code", type(exc).__name__)})', flush=True)
        finally:
            try:
                await session.logout()
            except httpx.HTTPError:
                print("Could not log out evaluation session; revoke it via the normal auth API.")

    report = {
        "label": args.label,
        "total_cases": len(dataset),
        "completed_endpoint_cases": len(rows),
        "errors": errors,
        "summary": summarize(rows),
        "cases": rows,
    }
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(report["summary"], indent=2))
    print(f"Report: {args.output}; endpoint failures: {len(errors)}")
    return int(bool(errors))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--dataset", type=Path, default=Path(__file__).with_name("agent_eval_data.json"))
    parser.add_argument("--output", type=Path, default=Path("agent_eval_report.json"))
    parser.add_argument("--label", default="baseline", help="Describe the running API settings; does not change them")
    parser.add_argument("--case", help="Run just one case by its ID")
    parser.add_argument("--http-timeout", type=float, default=900)
    parser.add_argument("--login", action="store_true", help="Prompt for a dev account and refresh its access token")
    args = parser.parse_args()
    token = os.environ.get("ECOMMERCE_EVAL_TOKEN")
    if not args.login and not token:
        parser.error("Use --login or set ECOMMERCE_EVAL_TOKEN to a valid development access token.")
    if args.output.resolve() == args.dataset.resolve():
        parser.error("Output must not overwrite the labeled dataset.")
    credentials = None
    if args.login:
        credentials = (input("Dev account email: ").strip(), getpass("Password: "))
        if not all(credentials):
            parser.error("Email and password are required.")
    raise SystemExit(asyncio.run(evaluate(args, token, credentials)))


if __name__ == "__main__":
    main()
