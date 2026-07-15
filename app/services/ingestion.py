from __future__ import annotations

import difflib
import re
from pathlib import Path
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from app.core.config import DATA_DIR
from app.db.models import DocumentNode, DocumentVersion, GeneratedTestCaseSet, SelectionItem
from app.services.parser import ManualParser


def _find_previous_node(db: Session, node_path: str, current_version_id: int) -> Optional[DocumentNode]:
    return (
        db.query(DocumentNode)
        .filter(DocumentNode.path == node_path, DocumentNode.version_id != current_version_id)
        .order_by(DocumentNode.version_id.desc())
        .first()
    )


def _normalize_text(value: str) -> str:
    normalized = value.strip().lower()
    normalized = re.sub(r"[\s\n\r]+", " ", normalized)
    normalized = re.sub(r"[.,;:!?()\[\]{}\"'`-]+", "", normalized)
    return normalized.strip()


def _classify_change(old_text: str, new_text: str) -> tuple[str, str]:
    old_norm = _normalize_text(old_text)
    new_norm = _normalize_text(new_text)
    if old_norm == new_norm:
        return "VALID_WITH_WARNING", "Cosmetic text changes detected; structural criteria intact."
    return "STALE", "CRITICAL_MODIFICATION"


def _mark_test_cases_stale(db: Session, historical_node: DocumentNode, new_node: DocumentNode) -> None:
    if not historical_node or historical_node.content_hash == new_node.content_hash:
        return

    applicable_cases = db.query(GeneratedTestCaseSet).all()
    for case in applicable_cases:
        payload = case.payload or {}
        context_value = payload.get("context") if isinstance(payload, dict) else None
        if not isinstance(context_value, str):
            continue
        if context_value != historical_node.body_text and historical_node.body_text not in context_value:
            continue

        status, diff_message = _classify_change(historical_node.body_text, new_node.body_text)
        case.status = status
        payload = dict(case.payload or {})
        payload["diff_message"] = diff_message
        if status == "STALE":
            payload["staleness_flag"] = "CRITICAL_MODIFICATION"
        else:
            payload.pop("staleness_flag", None)
        case.payload = payload

    db.flush()


def _build_diff_summary(old_text: str, new_text: str) -> Dict[str, Any]:
    old_lines = old_text.splitlines()
    new_lines = new_text.splitlines()
    diff = list(difflib.unified_diff(old_lines, new_lines, fromfile="previous", tofile="current", lineterm=""))
    return {"changed": bool(diff), "diff": diff[:20]}


def ingest_manual(db: Session, file_name: str, version_label: str) -> DocumentVersion:
    source_path = DATA_DIR / file_name
    if not source_path.exists():
        raise FileNotFoundError(f"Manual file not found: {source_path}")

    parsed = ManualParser(source_path).parse(version_label)
    version = DocumentVersion(name="CT-200 Home Blood Pressure Monitor", version_label=version_label, file_name=file_name)
    db.add(version)
    db.flush()

    created_nodes: dict[str, DocumentNode] = {}
    for node in parsed.nodes:
        historical_node = _find_previous_node(db, node.path, version.id)
        db_node = DocumentNode(
            version_id=version.id,
            node_key=node.node_key,
            heading=node.heading,
            level=node.level,
            body_text=node.body_text,
            content_hash=node.content_hash,
            parent_id=None,
            path=node.path,
        )
        db.add(db_node)
        created_nodes[node.node_key] = db_node

        if historical_node is not None:
            if historical_node.content_hash == node.content_hash:
                db_node.body_text = historical_node.body_text
                db_node.content_hash = historical_node.content_hash
            else:
                diff_summary = _build_diff_summary(historical_node.body_text, node.body_text)
                db_node.body_text = node.body_text
                db_node.content_hash = node.content_hash
                _mark_test_cases_stale(db, historical_node, db_node)
                db_node.path = node.path
                db_node.level = node.level

    db.flush()
    for node in parsed.nodes:
        if node.parent_key and node.parent_key in created_nodes:
            created_nodes[node.node_key].parent_id = created_nodes[node.parent_key].id

    db.commit()
    db.refresh(version)
    return version


def seed_sample_documents(db: Session) -> None:
    existing = db.query(DocumentVersion).count()
    if existing:
        return
    ingest_manual(db, "ct200_manual.md", "v1")
    ingest_manual(db, "ct200_manual_v2.md", "v2")
