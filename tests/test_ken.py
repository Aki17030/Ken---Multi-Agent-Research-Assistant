import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from langchain.messages import AIMessage

import main as ken_main
from src.runner import RunManager
from src.server import create_app
from src.storage import LocalReportStorage, S3ReportStorage
from src.utils.objects import Analyst, Perspectives
from src.utils.states import SearchQuery


class _FakeStructuredLLM:
    def __init__(self, schema):
        self.schema = schema

    def invoke(self, messages):
        if self.schema is Perspectives:
            return Perspectives(
                analysts=[
                    Analyst(
                        name="Dr. Ada Vance",
                        role="AI Systems Researcher",
                        affiliation="Open Systems Lab",
                        description="Evaluates technical architecture and reliability.",
                    ),
                    Analyst(
                        name="Marcus Chen",
                        role="Engineering VP",
                        affiliation="CloudScale Inc.",
                        description="Assesses team productivity and adoption risks.",
                    ),
                ]
            )
        if self.schema is SearchQuery:
            return SearchQuery(search_query="AI agents software engineering impact")
        raise AssertionError(f"Unexpected schema: {self.schema}")


class _FakeLLM:
    def with_structured_output(self, schema):
        return _FakeStructuredLLM(schema)

    def invoke(self, messages):
        system_text = str(messages[0].content)
        last_text = str(messages[-1].content)

        if "completing the interview" in system_text or "ask your question" in system_text:
            ai_count = sum(1 for m in messages if isinstance(m, AIMessage))
            if ai_count >= 1:
                return AIMessage(content="Thank you so much for your help!")
            return AIMessage(content="How are autonomous agents changing code review?")

        if "expert being interviewed" in system_text:
            return AIMessage(content="Agents automate boilerplate reviews [1].\n\n[1] https://example.com/report")

        if "expert technical writer" in system_text:
            return AIMessage(content="## Agentic Code Review\n### Summary\nSummary text [1].\n\n### Sources\n[1] https://example.com/report")

        if "report on this overall topic" in system_text:
            return AIMessage(content="## Insights\nConsolidated insights [1].\n\n## Sources\n[1] https://example.com/report")

        if "introduction" in last_text.lower():
            return AIMessage(content="# AI Agents in Engineering\n\n## Introduction\nIntro preview.")

        if "conclusion" in last_text.lower():
            return AIMessage(content="## Conclusion\nFinal takeaway.")

        return AIMessage(content="Generic response")


class _FakeTavily:
    def invoke(self, payload):
        return {
            "results": [
                {
                    "url": "https://example.com/report",
                    "content": "Empirical study on AI coding agents.",
                }
            ]
        }


class KenTests(unittest.TestCase):
    def test_graphs_import_without_aws_credentials(self):
        import src.agent
        import src.answering_questions
        import src.deep_agent

        self.assertIsNotNone(src.agent.graph)
        self.assertIsNotNone(src.answering_questions.question_answer_graph)
        self.assertIsNotNone(src.deep_agent.graph)

    def test_create_analysts_caps_to_max_analysts(self):
        from src.utils.nodes import create_analysts

        fake_llm = _FakeLLM()
        with patch("src.utils.nodes.get_llm", return_value=fake_llm):
            result = create_analysts({"topic": "History of dogs", "max_analysts": 1})
        self.assertEqual(len(result["analysts"]), 1)

    def test_cli_missing_env_returns_error(self):
        with patch.dict("os.environ", {}, clear=True), patch("main.load_dotenv"):
            code = ken_main.main(["--topic", "Test topic"])
        self.assertEqual(code, 1)

    def test_local_and_s3_storage(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            local = LocalReportStorage(base_dir=tmpdir)
            meta = local.save_report(
                topic="Bedrock Research",
                content="# Report\n\nBody",
                analysts_count=2,
                model_id="test-model",
                region="ap-south-1",
            )
            listed = local.list_reports()
            self.assertEqual(len(listed), 1)
            self.assertEqual(listed[0].report_id, meta.report_id)
            loaded = local.get_report(meta.report_id)
            self.assertIsNotNone(loaded)
            self.assertEqual(loaded.content, "# Report\n\nBody")

        # S3 storage with mocked boto3 client
        objects = {}
        fake_s3 = MagicMock()

        def put_object(Bucket, Key, Body, ContentType):
            objects[Key] = Body

        def get_object(Bucket, Key):
            body_mock = MagicMock()
            body_mock.read.return_value = objects[Key]
            return {"Body": body_mock}

        paginator = MagicMock()
        paginator.paginate.side_effect = lambda Bucket, Prefix: [
            {"Contents": [{"Key": k, "LastModified": "2026-12-10T00:00:00Z"} for k in objects]}
        ]
        fake_s3.put_object.side_effect = put_object
        fake_s3.get_object.side_effect = get_object
        fake_s3.get_paginator.return_value = paginator

        s3_store = S3ReportStorage(bucket="my-bucket", client=fake_s3)
        s3_meta = s3_store.save_report(
            topic="S3 Topic",
            content="S3 Content",
            analysts_count=3,
            model_id="bedrock-model",
            region="ap-south-1",
        )
        self.assertEqual(len(s3_store.list_reports()), 1)
        s3_loaded = s3_store.get_report(s3_meta.report_id)
        self.assertIsNotNone(s3_loaded)
        self.assertEqual(s3_loaded.content, "S3 Content")

    def test_fastapi_validation_approval_and_reports(self):
        fake_llm = _FakeLLM()
        fake_tavily = _FakeTavily()

        with (
            tempfile.TemporaryDirectory() as tmpdir,
            patch.dict("os.environ", {"TAVILY_API_KEY": "test-key"}),
            patch("src.utils.nodes.get_llm", return_value=fake_llm),
            patch("src.utils.tools.get_llm", return_value=fake_llm),
            patch("src.utils.tools.get_tavily_search", return_value=fake_tavily),
        ):
            storage = LocalReportStorage(base_dir=tmpdir)
            app = create_app(RunManager(storage=storage))
            client = TestClient(app)

            # UI & health
            ui_resp = client.get("/")
            self.assertEqual(ui_resp.status_code, 200)
            self.assertIn("ken_session", client.cookies)
            health = client.get("/health")
            self.assertEqual(health.status_code, 200)
            self.assertEqual(health.json()["storage"], "local")

            # Validation: too short topic & capped analysts
            self.assertEqual(client.post("/api/runs", json={"topic": "hi"}).status_code, 422)
            self.assertEqual(
                client.post("/api/runs", json={"topic": "Valid topic", "max_analysts": 99}).status_code,
                422,
            )

            # Start run (pauses at human_feedback)
            start_resp = client.post(
                "/api/runs",
                json={"topic": "AI agents in software engineering", "max_analysts": 2, "max_num_turns": 2},
            )
            self.assertEqual(start_resp.status_code, 202)
            run_id = start_resp.json()["run_id"]

            # Poll until awaiting_approval
            run_data = None
            for _ in range(50):
                run_data = client.get(f"/api/runs/{run_id}").json()
                if run_data["status"] == "awaiting_approval":
                    break
                time.sleep(0.05)
            self.assertEqual(run_data["status"], "awaiting_approval")
            self.assertEqual(len(run_data["analysts"]), 2)

            # Approve and resume
            fb_resp = client.post(f"/api/runs/{run_id}/feedback", json={"approved": True})
            self.assertEqual(fb_resp.status_code, 200)

            # Poll until completed
            for _ in range(50):
                run_data = client.get(f"/api/runs/{run_id}").json()
                if run_data["status"] in {"completed", "failed"}:
                    break
                time.sleep(0.05)
            self.assertEqual(run_data["status"], "completed", msg=run_data.get("error"))
            self.assertIn("## Introduction", run_data["final_report"])
            self.assertIn("## Sources", run_data["final_report"])

            # Reports listing, retrieval, and download
            reports = client.get("/api/reports").json()["reports"]
            self.assertEqual(len(reports), 1)
            report_id = reports[0]["report_id"]

            one = client.get(f"/api/reports/{report_id}")
            self.assertEqual(one.status_code, 200)
            self.assertEqual(one.json()["content"], run_data["final_report"])

            dl = client.get(f"/api/reports/{report_id}/download")
            self.assertEqual(dl.status_code, 200)
            self.assertIn("attachment; filename=", dl.headers["content-disposition"])

            # A second browser session cannot see or access the first session's run or report
            other_client = TestClient(app)
            other_client.get("/")
            self.assertEqual(other_client.get("/api/reports").json()["reports"], [])
            self.assertEqual(other_client.get(f"/api/reports/{report_id}").status_code, 404)
            self.assertEqual(other_client.get(f"/api/reports/{report_id}/download").status_code, 404)
            self.assertEqual(other_client.get(f"/api/runs/{run_id}").status_code, 404)
            self.assertEqual(
                other_client.post(f"/api/runs/{run_id}/feedback", json={"approved": True}).status_code,
                404,
            )


if __name__ == "__main__":
    unittest.main()
