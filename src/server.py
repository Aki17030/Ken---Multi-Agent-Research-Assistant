from dataclasses import asdict
from pathlib import Path
import os
import re
import uuid

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from src.runner import RunManager
from src.utils.models import get_bedrock_config

load_dotenv()

STATIC_DIR = Path(__file__).resolve().parent / "static"

MAX_TOPIC_LEN = 500
MIN_TOPIC_LEN = 5
MAX_ANALYSTS_CAP = 5
MAX_TURNS_CAP = 3
SESSION_COOKIE_NAME = "ken_session"
SESSION_COOKIE_MAX_AGE = 60 * 60 * 24 * 365  # 1 year
_SESSION_RE = re.compile(r"^[a-zA-Z0-9_-]{8,64}$")


def _get_or_create_session(request: Request) -> tuple[str, bool]:
    existing = request.cookies.get(SESSION_COOKIE_NAME, "")
    if _SESSION_RE.match(existing):
        return existing, False
    return str(uuid.uuid4()), True


def _attach_session_cookie(response: Response, session_id: str, is_new: bool) -> Response:
    if is_new:
        response.set_cookie(
            key=SESSION_COOKIE_NAME,
            value=session_id,
            max_age=SESSION_COOKIE_MAX_AGE,
            httponly=True,
            samesite="lax",
        )
    return response


class StartRunRequest(BaseModel):
    topic: str = Field(..., min_length=MIN_TOPIC_LEN, max_length=MAX_TOPIC_LEN)
    max_analysts: int = Field(default=3, ge=1, le=MAX_ANALYSTS_CAP)
    max_num_turns: int = Field(default=2, ge=1, le=MAX_TURNS_CAP)
    auto_approve: bool = Field(default=False)

    @field_validator("topic")
    @classmethod
    def strip_and_validate_topic(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < MIN_TOPIC_LEN:
            raise ValueError(f"Topic must be at least {MIN_TOPIC_LEN} non-whitespace characters.")
        return cleaned


class FeedbackRequest(BaseModel):
    feedback: str = Field(default="", max_length=500)
    approved: bool = Field(default=False)


def create_app(run_manager: RunManager | None = None) -> FastAPI:
    app = FastAPI(title="Ken Research Assistant", version="0.1.0")
    manager = run_manager or RunManager()
    app.state.run_manager = manager

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/", include_in_schema=False)
    def serve_ui(request: Request):
        index_path = STATIC_DIR / "index.html"
        if not index_path.exists():
            raise HTTPException(status_code=404, detail="UI not found.")
        session_id, is_new = _get_or_create_session(request)
        resp = FileResponse(index_path)
        return _attach_session_cookie(resp, session_id, is_new)

    @app.get("/health")
    def health():
        model_id, region = get_bedrock_config()
        return {
            "status": "ok",
            "storage": manager.storage.backend_name,
            "model_id": model_id,
            "region": region,
            "tavily_configured": bool(os.getenv("TAVILY_API_KEY")),
        }

    @app.post("/api/runs", status_code=202)
    def start_run(payload: StartRunRequest, request: Request):
        if not os.getenv("TAVILY_API_KEY"):
            raise HTTPException(
                status_code=503,
                detail="TAVILY_API_KEY is not configured on the server.",
            )
        session_id, is_new = _get_or_create_session(request)
        record = manager.start_run(
            topic=payload.topic,
            max_analysts=payload.max_analysts,
            max_num_turns=payload.max_num_turns,
            auto_approve=payload.auto_approve,
            session_id=session_id,
        )
        resp = JSONResponse(content=record.to_dict(), status_code=202)
        return _attach_session_cookie(resp, session_id, is_new)

    @app.get("/api/runs/{run_id}")
    def get_run(run_id: str, request: Request):
        session_id, is_new = _get_or_create_session(request)
        record = manager.get_run(run_id, session_id=session_id)
        if record is None:
            raise HTTPException(status_code=404, detail="Research run not found.")
        resp = JSONResponse(content=record.to_dict())
        return _attach_session_cookie(resp, session_id, is_new)

    @app.post("/api/runs/{run_id}/feedback")
    def submit_feedback(run_id: str, payload: FeedbackRequest, request: Request):
        session_id, is_new = _get_or_create_session(request)
        feedback_text = "approved" if payload.approved else payload.feedback.strip()
        try:
            record = manager.submit_feedback(run_id, feedback_text, session_id=session_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        resp = JSONResponse(content=record.to_dict())
        return _attach_session_cookie(resp, session_id, is_new)

    @app.get("/api/reports")
    def list_reports(request: Request):
        session_id, is_new = _get_or_create_session(request)
        reports = manager.storage.list_reports(namespace=session_id)
        resp = JSONResponse(content={"reports": [asdict(r) for r in reports]})
        return _attach_session_cookie(resp, session_id, is_new)

    @app.get("/api/reports/{report_id}")
    def get_report(report_id: str, request: Request):
        session_id, is_new = _get_or_create_session(request)
        saved = manager.storage.get_report(report_id, namespace=session_id)
        if saved is None:
            raise HTTPException(status_code=404, detail="Report not found.")
        resp = JSONResponse(
            content={
                "metadata": asdict(saved.metadata),
                "content": saved.content,
            }
        )
        return _attach_session_cookie(resp, session_id, is_new)

    @app.get("/api/reports/{report_id}/download")
    def download_report(report_id: str, request: Request):
        session_id, is_new = _get_or_create_session(request)
        saved = manager.storage.get_report(report_id, namespace=session_id)
        if saved is None:
            raise HTTPException(status_code=404, detail="Report not found.")
        slug = (
            re.sub(r"[^a-zA-Z0-9_-]+", "-", saved.metadata.topic.lower()).strip("-")[:50]
            or "ken-report"
        )
        resp = Response(
            content=saved.content,
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{slug}.md"'},
        )
        return _attach_session_cookie(resp, session_id, is_new)

    return app


app = create_app()
