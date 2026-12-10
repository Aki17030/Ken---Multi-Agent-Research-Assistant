# Ken — Multi-Agent Research Assistant

> **Ken** is a multi-agent research workflow powered by **LangGraph**, **Amazon Bedrock**, **Tavily**, and **FastAPI**. Given a research topic, it generates a panel of specialist analyst personas, pauses for human review or revision, conducts parallel web-grounded interviews, and synthesizes a cited Markdown report.

**Live Demo:** [ken.sahilsagar876.workers.dev](https://ken.sahilsagar876.workers.dev) *(each browser session gets an isolated report archive)*

[![Python](https://img.shields.io/badge/Python-3.12+-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![LangGraph](https://img.shields.io/badge/LangGraph-Orchestration-1C3C3C)](https://www.langchain.com/langgraph)
[![Amazon Bedrock](https://img.shields.io/badge/Amazon%20Bedrock-ChatBedrockConverse-FF9900?logo=amazonaws&logoColor=white)](https://aws.amazon.com/bedrock/)
[![FastAPI](https://img.shields.io/badge/FastAPI-Backend-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![uv](https://img.shields.io/badge/uv-Package%20Manager-DE5FE9)](https://docs.astral.sh/uv/)

---

## Key Features

- **Human-in-the-Loop Analyst Panel**: Generates structured `Analyst` personas with Pydantic and pauses via LangGraph `interrupt()` so you can approve or request revisions before interviews begin (with an optional auto-approve mode).
- **Parallel Web-Grounded Interviews**: Fans out one interview subgraph per analyst using LangGraph's `Send()` API, querying **Tavily** for external context and grounding expert answers with source URLs.
- **Map-Reduce Report Synthesis**: Compiles analyst memos into a cohesive report body, introduction, conclusion, and deduplicated `## Sources` list.
- **Amazon Bedrock Integration**: Uses `ChatBedrockConverse` (`langchain-aws`) with lazy initialization, reading `BEDROCK_MODEL_ID` and `AWS_REGION` from environment configuration and authenticating via local AWS profiles or an IAM task role.
- **FastAPI Backend & Background Runner**: Non-blocking `RunManager` with `MemorySaver` checkpointing, live step progress polling, input validation, and capped research parameters (`max_analysts` 1–5, `max_num_turns` 1–3).
- **Minimalist Editorial Web UI**: Monochrome **Obsidian** / **Paper** theme toggle, live progress timeline, analyst review panel, `62ch` report reader with Paper/Dark sheet toggle, clickable `[n]` inline citations, saved reports **Archive**, and `.md` download.
- **S3 & Local Report Storage with Session Isolation**: Persists completed reports to local disk (`.data/reports/`) in development or a private **Amazon S3** bucket in production, scoped per browser via an `HttpOnly` `ken_session` cookie.

---

## Architecture

```text
Topic + Controls (UI / API / CLI)
    -> create_analysts (Bedrock structured output)
    -> human_feedback (LangGraph interrupt: approve or revise)
    -> conduct_interview [parallel per analyst via Send()]
        -> ask_question
        -> search_web + search_web2 (Tavily)
        -> answer_question (source-grounded)
        -> save_interview -> write_section
    -> write_report + write_introduction + write_conclusion
    -> finalize_report -> Markdown report + S3/local storage
```

### Project Structure

```text
RESEARCH_AGENT/
├── main.py                      # CLI runner and --serve entrypoint
├── langgraph.json               # LangGraph Studio graph definitions
├── pyproject.toml               # Dependencies and project metadata
├── uv.lock                      # Locked dependency graph
├── Dockerfile                   # Production container (Python 3.12-slim + uv + uvicorn)
├── .env.example                 # Environment variable template
├── src/
│   ├── agent.py                 # Standalone analyst-generation graph
│   ├── answering_questions.py   # Single-interview subgraph
│   ├── deep_agent.py            # Full end-to-end research graph
│   ├── runner.py                # In-process background RunManager
│   ├── server.py                # FastAPI routes & ken_session cookie handling
│   ├── storage.py               # LocalReportStorage & S3ReportStorage
│   ├── static/                  # Web UI (index.html, styles.css, app.js)
│   └── utils/
│       ├── edges.py             # Conditional routing & Send() fan-out
│       ├── models.py            # Lazy ChatBedrockConverse initialization
│       ├── nodes.py             # Graph node implementations
│       ├── objects.py           # Analyst & Perspectives Pydantic models
│       ├── prompts.py           # Prompt templates
│       ├── states.py            # TypedDict & MessagesState definitions
│       └── tools.py             # Lazy Tavily search nodes
└── tests/
    └── test_ken.py              # Unit & FastAPI integration tests
```

---

## Getting Started (Local Development)

### Prerequisites

- **Python 3.12+**
- **`uv`** (`pip install uv`)
- **Tavily API key**
- **AWS credentials** with `bedrock:InvokeModel` permission in your target region (e.g., `ap-south-1`)

### 1. Install Dependencies

```bash
uv sync
```

### 2. Configure Environment Variables

Copy `.env.example` to `.env` and fill in your values:

```env
TAVILY_API_KEY=your_tavily_api_key_here
BEDROCK_MODEL_ID=apac.amazon.nova-pro-v1:0
AWS_REGION=ap-south-1
# AWS_PROFILE=default
# S3_BUCKET_NAME=your-private-s3-bucket
PORT=8000
```

Leave `S3_BUCKET_NAME` unset locally to store reports under `.data/reports/`.

### 3. Run Ken

- **Web App (FastAPI + UI)**:
  ```bash
  uv run python main.py --serve
  ```
  Open `http://localhost:8000`.

- **Interactive CLI**:
  ```bash
  uv run python main.py --topic "How autonomous AI agents are changing software engineering teams" --max-analysts 3 --output report.md
  ```

- **LangGraph Studio** (optional, requires dev group):
  ```bash
  uv run langgraph dev
  ```

---

## API Endpoints

| Method | Path | Description |
|---|---|---|
| `GET` | `/` | Serves the web UI and sets the `ken_session` cookie |
| `GET` | `/health` | Health check returning storage backend, model ID, region, and Tavily status |
| `POST` | `/api/runs` | Starts a background research run (`topic`, `max_analysts`, `max_num_turns`, `auto_approve`) |
| `GET` | `/api/runs/{run_id}` | Returns run status, completed steps, analysts awaiting approval, and final report |
| `POST` | `/api/runs/{run_id}/feedback` | Approves or submits revision feedback to resume a paused run |
| `GET` | `/api/reports` | Lists saved reports for the current `ken_session` |
| `GET` | `/api/reports/{report_id}` | Retrieves a saved report's metadata and Markdown content |
| `GET` | `/api/reports/{report_id}/download` | Downloads a saved report as a `.md` file |

---

## Environment Variables

| Variable | Required | Default | Purpose |
|---|---:|---|---|
| `TAVILY_API_KEY` | Yes | — | Authenticates Tavily web search |
| `BEDROCK_MODEL_ID` | No | `apac.amazon.nova-pro-v1:0` *(code default)* | Amazon Bedrock model or inference profile ID |
| `AWS_REGION` | No | `ap-south-1` | AWS region for Bedrock and S3 |
| `AWS_PROFILE` | No | — | Local AWS CLI profile (do not set in ECS/App Runner) |
| `S3_BUCKET_NAME` | No | — | Private S3 bucket for report storage (uses `.data/reports/` when unset) |
| `S3_REPORT_PREFIX` | No | `reports/` | Key prefix inside the S3 bucket |
| `PORT` | No | `8000` | HTTP server port |

---

## Docker & AWS Deployment

1. **Build and test locally**:
   ```bash
   docker build -t ken:local .
   docker run --rm -p 8000:8000 --env-file .env -v "$HOME/.aws:/root/.aws:ro" ken:local
   ```
2. **Push to Amazon ECR** and deploy via **Amazon ECS Express Mode** (port `8000`, health check `/health`, `Maximum number of tasks = 1` to keep in-memory run polling on a single container, and an IAM task role with `bedrock:InvokeModel` + S3 bucket access).

---

## Testing

Run the automated test suite (uses mocked LLM, Tavily, and S3 clients):

```bash
uv run python -m unittest discover -s tests -v
```

---

## Notes & Limitations

- Active in-flight run state is stored in memory by `RunManager`; a container restart interrupts active runs, while completed reports persist in S3 or `.data/reports/`.
- Generated reports should be reviewed before being used for business, academic, legal, medical, or financial decisions.
