import argparse
import os
import sys
import uuid
from pathlib import Path

from dotenv import load_dotenv
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

from src.deep_agent import compile_graph


def _check_required_env() -> list[str]:
    """Return a list of missing required API key environment variables."""
    required = ("TAVILY_API_KEY",)
    return [key for key in required if not os.getenv(key)]


def _format_analysts(analysts: list[dict]) -> str:
    """Format analyst dicts into a readable summary for terminal review."""
    lines = []
    for idx, analyst in enumerate(analysts, start=1):
        name = analyst.get("name", "Unknown")
        role = analyst.get("role", "Analyst")
        affiliation = analyst.get("affiliation", "Independent")
        description = analyst.get("description", "")
        lines.append(f"  {idx}. {name} — {role} ({affiliation})")
        if description:
            lines.append(f"     {description}")
    return "\n".join(lines)


def _prompt_feedback(analysts: list[dict], auto_approve: bool) -> str:
    """Display generated analysts and collect approval or revision feedback."""
    print("\nGenerated Analyst Panel:")
    print(_format_analysts(analysts))
    if auto_approve:
        print("\n[Ken] Auto-approving analyst panel.")
        return "approved"

    print("\nPress Enter (or type 'yes'/'perfect') to approve, or enter feedback to regenerate:")
    return input("Feedback> ").strip()


def run_research(
    topic: str,
    max_analysts: int = 3,
    output_path: Path | None = None,
    auto_approve: bool = False,
    thread_id: str | None = None,
) -> str:
    """Run the Ken multi-agent research workflow and return the final Markdown report."""
    graph = compile_graph(checkpointer=MemorySaver())
    config = {"configurable": {"thread_id": thread_id or str(uuid.uuid4())}}

    stream_input: dict | Command = {
        "topic": topic,
        "max_analysts": max_analysts,
    }

    print(f"\n[Ken] Starting research on: {topic} (analysts={max_analysts})")

    while True:
        interrupted_payload = None
        for event in graph.stream(stream_input, config, stream_mode="updates"):
            if "__interrupt__" in event:
                interrupts = event["__interrupt__"]
                if interrupts:
                    interrupted_payload = interrupts[0].value
                continue

            for node_name in event:
                print(f"[Ken] Completed step: {node_name}")

        if interrupted_payload is None:
            break

        analysts = interrupted_payload.get("analysts", [])
        feedback = _prompt_feedback(analysts, auto_approve=auto_approve)
        stream_input = Command(resume=feedback)

    state = graph.get_state(config)
    final_report = state.values.get("final_report", "")
    if not final_report:
        raise RuntimeError("Ken finished without producing a final_report.")

    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(final_report, encoding="utf-8")
        print(f"\n[Ken] Report saved to {output_path}")

    return final_report


def build_parser() -> argparse.ArgumentParser:
    """Create the CLI argument parser for Ken."""
    parser = argparse.ArgumentParser(
        prog="ken",
        description="Ken — Multi-agent LangGraph research assistant.",
    )
    parser.add_argument(
        "-t",
        "--topic",
        type=str,
        help="Research topic to investigate.",
    )
    parser.add_argument(
        "-n",
        "--max-analysts",
        type=int,
        default=3,
        help="Number of analyst personas to generate (default: 3).",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        help="Optional file path to save the final Markdown report.",
    )
    parser.add_argument(
        "--auto-approve",
        action="store_true",
        help="Automatically approve generated analysts without prompting.",
    )
    parser.add_argument(
        "--thread-id",
        type=str,
        help="Optional LangGraph thread ID for checkpointing.",
    )
    parser.add_argument(
        "--serve",
        action="store_true",
        help="Start the FastAPI web server instead of the CLI.",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.getenv("PORT", "8000")),
        help="Port for --serve mode (default: 8000 or $PORT).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for Ken."""
    load_dotenv()
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.serve:
        import uvicorn

        uvicorn.run("src.server:app", host="0.0.0.0", port=args.port)
        return 0

    missing = _check_required_env()
    if missing:
        print(
            f"[Ken] Missing required environment variable(s): {', '.join(missing)}.\n"
            "Set them in your environment or a .env file (see .env.example).",
            file=sys.stderr,
        )
        return 1

    topic = args.topic
    if not topic:
        topic = input("Research topic> ").strip()
    if not topic:
        print("[Ken] A research topic is required.", file=sys.stderr)
        return 1

    if args.max_analysts < 1:
        print("[Ken] --max-analysts must be at least 1.", file=sys.stderr)
        return 1

    report = run_research(
        topic=topic,
        max_analysts=args.max_analysts,
        output_path=args.output,
        auto_approve=args.auto_approve,
        thread_id=args.thread_id,
    )
    print("\n" + "=" * 60 + "\n")
    print(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
