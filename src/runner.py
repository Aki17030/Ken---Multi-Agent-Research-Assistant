from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import threading
import uuid
from typing import Literal

from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

from src.deep_agent import compile_graph
from src.storage import ReportStorage, get_storage
from src.utils.models import get_bedrock_config

RunStatus = Literal["queued", "running", "awaiting_approval", "completed", "failed"]


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class RunStep:
    step: str
    timestamp: str


@dataclass
class RunRecord:
    run_id: str
    topic: str
    max_analysts: int
    max_num_turns: int
    auto_approve: bool
    session_id: str = "default"
    status: RunStatus = "queued"
    current_step: str = "queued"
    completed_steps: list[RunStep] = field(default_factory=list)
    analysts: list[dict] = field(default_factory=list)
    report_id: str | None = None
    final_report: str | None = None
    error: str | None = None
    created_at: str = field(default_factory=_now_iso)
    updated_at: str = field(default_factory=_now_iso)

    def to_dict(self) -> dict:
        data = asdict(self)
        return data


class RunManager:
    """In-process background runner for Ken research workflows.

    Note: active run state is stored in memory; a process restart loses
    in-flight runs, while completed reports are persisted to ReportStorage.
    """

    def __init__(
        self,
        storage: ReportStorage | None = None,
        max_workers: int = 4,
    ) -> None:
        self._storage = storage
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="ken-run")
        self._lock = threading.Lock()
        self._runs: dict[str, RunRecord] = {}
        self._checkpointer = MemorySaver()
        self._graph = compile_graph(checkpointer=self._checkpointer)

    @property
    def storage(self) -> ReportStorage:
        return self._storage or get_storage()

    def start_run(
        self,
        topic: str,
        max_analysts: int = 3,
        max_num_turns: int = 2,
        auto_approve: bool = False,
        session_id: str = "default",
    ) -> RunRecord:
        run_id = str(uuid.uuid4())
        record = RunRecord(
            run_id=run_id,
            topic=topic,
            max_analysts=max_analysts,
            max_num_turns=max_num_turns,
            auto_approve=auto_approve,
            session_id=session_id,
        )
        with self._lock:
            self._runs[run_id] = record

        initial_state = {
            "topic": topic,
            "max_analysts": max_analysts,
            "interview_max_turns": max_num_turns,
        }
        self._executor.submit(self._execute_stream, run_id, initial_state)
        return record

    def get_run(self, run_id: str, session_id: str | None = None) -> RunRecord | None:
        with self._lock:
            record = self._runs.get(run_id)
            if record is None:
                return None
            if session_id is not None and record.session_id != session_id:
                return None
            return record

    def submit_feedback(
        self, run_id: str, feedback: str, session_id: str | None = None
    ) -> RunRecord:
        with self._lock:
            record = self._runs.get(run_id)
            if record is None or (session_id is not None and record.session_id != session_id):
                raise KeyError(f"Unknown run_id: {run_id}")
            if record.status != "awaiting_approval":
                raise ValueError(f"Run {run_id} is '{record.status}', not awaiting approval.")
            record.status = "running"
            record.current_step = "human_feedback_submitted"
            record.updated_at = _now_iso()

        self._executor.submit(self._execute_stream, run_id, Command(resume=feedback))
        return record

    def _update_run(self, run_id: str, **kwargs) -> None:
        with self._lock:
            record = self._runs[run_id]
            for key, value in kwargs.items():
                setattr(record, key, value)
            record.updated_at = _now_iso()

    def _record_step(self, run_id: str, step_name: str) -> None:
        with self._lock:
            record = self._runs[run_id]
            record.current_step = step_name
            record.completed_steps.append(RunStep(step=step_name, timestamp=_now_iso()))
            record.updated_at = _now_iso()

    def _execute_stream(self, run_id: str, stream_input: dict | Command) -> None:
        config = {"configurable": {"thread_id": run_id}}
        self._update_run(run_id, status="running")

        try:
            pending_input: dict | Command = stream_input
            while True:
                interrupted_payload = None
                for event in self._graph.stream(pending_input, config, stream_mode="updates"):
                    if "__interrupt__" in event:
                        interrupts = event["__interrupt__"]
                        if interrupts:
                            interrupted_payload = interrupts[0].value
                        continue

                    for node_name in event:
                        self._record_step(run_id, node_name)

                if interrupted_payload is None:
                    break

                analysts = interrupted_payload.get("analysts", [])
                with self._lock:
                    auto_approve = self._runs[run_id].auto_approve

                if auto_approve:
                    self._record_step(run_id, "human_feedback (auto-approved)")
                    pending_input = Command(resume="approved")
                    continue

                self._update_run(
                    run_id,
                    status="awaiting_approval",
                    current_step="human_feedback",
                    analysts=analysts,
                )
                return

            state = self._graph.get_state(config)
            final_report = state.values.get("final_report", "")
            if not final_report:
                raise RuntimeError("Research workflow finished without producing a final_report.")

            analysts_in_state = state.values.get("analysts", [])
            model_id, region = get_bedrock_config()
            with self._lock:
                topic = self._runs[run_id].topic
                session_id = self._runs[run_id].session_id

            meta = self.storage.save_report(
                topic=topic,
                content=final_report,
                analysts_count=len(analysts_in_state),
                model_id=model_id,
                region=region,
                report_id=run_id,
                namespace=session_id,
            )
            self._update_run(
                run_id,
                status="completed",
                current_step="completed",
                report_id=meta.report_id,
                final_report=final_report,
            )
        except Exception as exc:  # noqa: BLE001
            self._update_run(
                run_id,
                status="failed",
                current_step="failed",
                error=str(exc),
            )
