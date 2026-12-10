import json
import os
import re
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Protocol

import boto3
from botocore.exceptions import ClientError


@dataclass
class ReportMetadata:
    """Metadata for a saved Ken research report."""

    report_id: str
    topic: str
    created_at: str
    analysts_count: int
    model_id: str
    region: str


@dataclass
class SavedReport:
    """Full saved report including metadata and Markdown content."""

    metadata: ReportMetadata
    content: str


def _safe_filename_slug(topic: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", topic.strip().lower()).strip("-")
    return slug[:60] or "ken-report"


def _safe_id(value: str, fallback: str | None = None) -> str:
    safe = re.sub(r"[^a-zA-Z0-9_-]", "", value)
    if not safe:
        if fallback is not None:
            return fallback
        raise ValueError("Invalid identifier")
    return safe


class ReportStorage(Protocol):
    """Storage interface for persisting and retrieving research reports."""

    backend_name: str

    def save_report(
        self,
        topic: str,
        content: str,
        analysts_count: int,
        model_id: str,
        region: str,
        report_id: str | None = None,
        namespace: str = "default",
    ) -> ReportMetadata: ...

    def list_reports(self, limit: int = 50, namespace: str = "default") -> list[ReportMetadata]: ...

    def get_report(self, report_id: str, namespace: str = "default") -> SavedReport | None: ...


class LocalReportStorage:
    """File-system report storage for local development."""

    backend_name = "local"

    def __init__(self, base_dir: Path | str = Path(".data/reports")) -> None:
        self.base_dir = Path(base_dir)
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def _path_for(self, report_id: str, namespace: str = "default") -> Path:
        safe_ns = _safe_id(namespace, fallback="default")
        safe_id = _safe_id(report_id)
        target_dir = self.base_dir / safe_ns
        target_dir.mkdir(parents=True, exist_ok=True)
        return target_dir / f"{safe_id}.json"

    def save_report(
        self,
        topic: str,
        content: str,
        analysts_count: int,
        model_id: str,
        region: str,
        report_id: str | None = None,
        namespace: str = "default",
    ) -> ReportMetadata:
        rid = report_id or str(uuid.uuid4())
        meta = ReportMetadata(
            report_id=rid,
            topic=topic,
            created_at=datetime.now(timezone.utc).isoformat(),
            analysts_count=analysts_count,
            model_id=model_id,
            region=region,
        )
        payload = {"metadata": asdict(meta), "content": content}
        self._path_for(rid, namespace=namespace).write_text(
            json.dumps(payload, indent=2), encoding="utf-8"
        )
        return meta

    def list_reports(self, limit: int = 50, namespace: str = "default") -> list[ReportMetadata]:
        safe_ns = _safe_id(namespace, fallback="default")
        target_dir = self.base_dir / safe_ns
        if not target_dir.exists():
            return []
        items: list[ReportMetadata] = []
        for path in target_dir.glob("*.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                items.append(ReportMetadata(**data["metadata"]))
            except (OSError, KeyError, TypeError, json.JSONDecodeError):
                continue
        items.sort(key=lambda m: m.created_at, reverse=True)
        return items[:limit]

    def get_report(self, report_id: str, namespace: str = "default") -> SavedReport | None:
        try:
            path = self._path_for(report_id, namespace=namespace)
        except ValueError:
            return None
        if not path.exists():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        return SavedReport(
            metadata=ReportMetadata(**data["metadata"]),
            content=data["content"],
        )


class S3ReportStorage:
    """Private S3-backed report storage using IAM role / AWS SDK credentials."""

    backend_name = "s3"

    def __init__(
        self,
        bucket: str,
        prefix: str = "reports/",
        region_name: str | None = None,
        client=None,
    ) -> None:
        self.bucket = bucket
        self.prefix = prefix if prefix.endswith("/") else f"{prefix}/"
        self.client = client or boto3.client("s3", region_name=region_name)

    def _ns_prefix(self, namespace: str = "default") -> str:
        safe_ns = _safe_id(namespace, fallback="default")
        return f"{self.prefix}{safe_ns}/"

    def _key_for(self, report_id: str, namespace: str = "default") -> str:
        safe_id = _safe_id(report_id)
        return f"{self._ns_prefix(namespace)}{safe_id}.json"

    def save_report(
        self,
        topic: str,
        content: str,
        analysts_count: int,
        model_id: str,
        region: str,
        report_id: str | None = None,
        namespace: str = "default",
    ) -> ReportMetadata:
        rid = report_id or str(uuid.uuid4())
        meta = ReportMetadata(
            report_id=rid,
            topic=topic,
            created_at=datetime.now(timezone.utc).isoformat(),
            analysts_count=analysts_count,
            model_id=model_id,
            region=region,
        )
        payload = {"metadata": asdict(meta), "content": content}
        self.client.put_object(
            Bucket=self.bucket,
            Key=self._key_for(rid, namespace=namespace),
            Body=json.dumps(payload, indent=2).encode("utf-8"),
            ContentType="application/json",
        )
        return meta

    def list_reports(self, limit: int = 50, namespace: str = "default") -> list[ReportMetadata]:
        paginator = self.client.get_paginator("list_objects_v2")
        objects: list[dict] = []
        for page in paginator.paginate(Bucket=self.bucket, Prefix=self._ns_prefix(namespace)):
            for obj in page.get("Contents", []):
                if obj["Key"].endswith(".json"):
                    objects.append(obj)

        objects.sort(key=lambda o: o.get("LastModified", ""), reverse=True)
        items: list[ReportMetadata] = []
        for obj in objects[:limit]:
            try:
                resp = self.client.get_object(Bucket=self.bucket, Key=obj["Key"])
                data = json.loads(resp["Body"].read().decode("utf-8"))
                items.append(ReportMetadata(**data["metadata"]))
            except (ClientError, KeyError, TypeError, json.JSONDecodeError):
                continue
        return items

    def get_report(self, report_id: str, namespace: str = "default") -> SavedReport | None:
        try:
            key = self._key_for(report_id, namespace=namespace)
            resp = self.client.get_object(Bucket=self.bucket, Key=key)
        except ValueError:
            return None
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code", "")
            if code in {"NoSuchKey", "404", "NotFound"}:
                return None
            raise

        data = json.loads(resp["Body"].read().decode("utf-8"))
        return SavedReport(
            metadata=ReportMetadata(**data["metadata"]),
            content=data["content"],
        )


@lru_cache(maxsize=1)
def get_storage() -> ReportStorage:
    """Return S3ReportStorage when S3_BUCKET_NAME is configured, else LocalReportStorage."""
    bucket = os.getenv("S3_BUCKET_NAME", "").strip()
    if bucket:
        region = os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION") or "ap-south-1"
        prefix = os.getenv("S3_REPORT_PREFIX", "reports/")
        return S3ReportStorage(bucket=bucket, prefix=prefix, region_name=region)

    local_dir = os.getenv("LOCAL_REPORT_DIR", ".data/reports")
    return LocalReportStorage(base_dir=local_dir)
