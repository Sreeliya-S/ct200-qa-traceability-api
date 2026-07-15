from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db.database import Base, engine, get_db
from app.db.models import DocumentNode, DocumentVersion, GeneratedTestCaseSet, Selection, SelectionItem
from app.services.ingestion import ingest_manual
from app.services.llm import generate_test_cases

Base.metadata.create_all(bind=engine)

router = APIRouter()


class SelectionCreateRequest(BaseModel):
    name: str = Field(min_length=1)
    node_ids: list[int] = Field(default_factory=list)
    version_id: Optional[int] = None


@router.get("/nodes/top-level")
def list_top_level_nodes(version: Optional[str] = None, db: Session = Depends(get_db)):
    document_version = db.query(DocumentVersion).filter(DocumentVersion.version_label == (version or "latest")).first()
    if not document_version:
        document_version = db.query(DocumentVersion).order_by(DocumentVersion.id.desc()).first()
    if not document_version:
        return []
    nodes = db.query(DocumentNode).filter(DocumentNode.version_id == document_version.id, DocumentNode.parent_id.is_(None)).all()
    return [{"id": node.id, "heading": node.heading, "level": node.level, "path": node.path} for node in nodes]


@router.get("/nodes/{node_id}")
def get_node(node_id: int, db: Session = Depends(get_db)):
    node = db.query(DocumentNode).filter(DocumentNode.id == node_id).first()
    if not node:
        raise HTTPException(status_code=404, detail="Node not found")
    children = db.query(DocumentNode).filter(DocumentNode.parent_id == node.id).all()
    return {"id": node.id, "heading": node.heading, "level": node.level, "body_text": node.body_text, "content_hash": node.content_hash, "children": [{"id": child.id, "heading": child.heading} for child in children]}


@router.get("/nodes/search")
def search_nodes(query: str = Query(...), db: Session = Depends(get_db)):
    terms = "%{}%".format(query)
    nodes = db.query(DocumentNode).filter(DocumentNode.heading.like(terms) | DocumentNode.body_text.like(terms)).limit(20).all()
    return [{"id": node.id, "heading": node.heading, "body_text": node.body_text[:200]} for node in nodes]


@router.get("/nodes/{node_id}/diff")
def node_diff(node_id: int, db: Session = Depends(get_db)):
    node = db.query(DocumentNode).filter(DocumentNode.id == node_id).first()
    if not node:
        raise HTTPException(status_code=404, detail="Node not found")
    previous = db.query(DocumentNode).filter(DocumentNode.node_key == node.node_key, DocumentNode.version_id != node.version_id).order_by(DocumentNode.version_id.desc()).first()
    if not previous:
        return {"changed": False, "status": "UNCHANGED", "summary": "No earlier version found"}
    changed = previous.content_hash != node.content_hash
    return {"changed": changed, "status": "CHANGED" if changed else "UNCHANGED", "summary": "Body text changed" if changed else "No change"}


@router.post("/admin/ingest")
def ingest_version(payload: dict, db: Session = Depends(get_db)):
    file_name = payload.get("file_name", "ct200_manual.md")
    version_label = payload.get("version_label", "v1")
    version = ingest_manual(db, file_name=file_name, version_label=version_label)
    return {"version_id": version.id, "version_label": version.version_label, "file_name": version.file_name}


@router.post("/selections", response_model=dict)
def create_selection(payload: SelectionCreateRequest, db: Session = Depends(get_db)):
    if not payload.node_ids:
        raise HTTPException(status_code=400, detail="At least one node_id is required")

    nodes = db.query(DocumentNode).filter(DocumentNode.id.in_(payload.node_ids)).all()
    if len(nodes) != len(set(payload.node_ids)):
        raise HTTPException(status_code=404, detail="One or more node IDs were not found")

    pinned_version_ids = {node.version_id for node in nodes}
    resolved_version_id = payload.version_id
    if resolved_version_id is None:
        resolved_version_id = max(pinned_version_ids) if pinned_version_ids else None
    if resolved_version_id is None:
        raise HTTPException(status_code=404, detail="No document version could be resolved for the selection")

    version = db.query(DocumentVersion).filter(DocumentVersion.id == resolved_version_id).first()
    if not version:
        raise HTTPException(status_code=404, detail="Version not found")

    selection = Selection(name=payload.name, version_id=version.id)
    db.add(selection)
    db.flush()

    for node in nodes:
        db.add(
            SelectionItem(
                selection_id=selection.id,
                node_id=node.id,
                node_version_id=node.version_id,
                content_hash=node.content_hash,
            )
        )

    db.commit()
    db.refresh(selection)
    return {
        "id": selection.id,
        "name": selection.name,
        "version_id": selection.version_id,
        "node_ids": [node.id for node in nodes],
        "pinned_versions": sorted(pinned_version_ids),
    }


@router.post("/selections/{selection_id}/generate-tests")
def generate_tests(selection_id: int, db: Session = Depends(get_db)):
    selection = db.query(Selection).filter(Selection.id == selection_id).first()
    if not selection:
        raise HTTPException(status_code=404, detail="Selection not found")

    existing_generation = db.query(GeneratedTestCaseSet).filter(GeneratedTestCaseSet.selection_id == selection.id).order_by(GeneratedTestCaseSet.id.desc()).first()
    if existing_generation:
        return existing_generation.payload

    items = db.query(SelectionItem).filter(SelectionItem.selection_id == selection.id).all()
    if not items:
        raise HTTPException(status_code=400, detail="Selection has no nodes")

    node_texts = []
    for item in items:
        node = db.query(DocumentNode).filter(DocumentNode.id == item.node_id).first()
        if node:
            node_texts.append(node.body_text or node.heading)

    context = "\n\n".join(node_texts)
    suite = generate_test_cases(prompt_context=context)
    generated_payload = {
        "selection_id": selection.id,
        "prompt_hash": "sha256",
        "test_cases": [case.model_dump() for case in suite.test_cases],
        "context": context,
    }

    latest_version = db.query(DocumentVersion).order_by(DocumentVersion.id.desc()).first()
    staleness_status = "VALID"
    for item in items:
        node = db.query(DocumentNode).filter(DocumentNode.id == item.node_id).first()
        if not node:
            continue
        latest_node = db.query(DocumentNode).filter(DocumentNode.version_id == latest_version.id, DocumentNode.node_key == node.node_key).order_by(DocumentNode.id.desc()).first()
        if latest_node and latest_node.content_hash != item.content_hash:
            staleness_status = "STALE"
            break

    generation = GeneratedTestCaseSet(
        selection_id=selection.id,
        source_version_id=selection.version_id,
        prompt_hash="mock-hash",
        payload=generated_payload,
        status=staleness_status,
    )
    db.add(generation)
    db.commit()
    return generated_payload


@router.get("/test-cases")
def list_test_cases(selection_id: Optional[int] = None, node_id: Optional[int] = None, db: Session = Depends(get_db)):
    query = db.query(GeneratedTestCaseSet)
    if selection_id is not None:
        query = query.filter(GeneratedTestCaseSet.selection_id == selection_id)
    if node_id is not None:
        selection_ids = [item.selection_id for item in db.query(SelectionItem).filter(SelectionItem.node_id == node_id).all()]
        if selection_ids:
            query = query.filter(GeneratedTestCaseSet.selection_id.in_(selection_ids))
        else:
            return []

    results = query.all()
    response_items = []
    for item in results:
        payload = dict(item.payload or {})
        selection = db.query(Selection).filter(Selection.id == item.selection_id).first()
        latest_version = db.query(DocumentVersion).order_by(DocumentVersion.id.desc()).first()
        traceability_status = "VALID"

        if selection:
            for linked_item in db.query(SelectionItem).filter(SelectionItem.selection_id == selection.id).all():
                node = db.query(DocumentNode).filter(DocumentNode.id == linked_item.node_id).first()
                if not node:
                    continue
                latest_node = (
                    db.query(DocumentNode)
                    .filter(DocumentNode.version_id == latest_version.id, DocumentNode.node_key == node.node_key)
                    .order_by(DocumentNode.id.desc())
                    .first()
                )
                if latest_node and latest_node.content_hash != linked_item.content_hash:
                    traceability_status = "STALE"
                    break

        payload["traceability_status"] = traceability_status
        payload["selection_id"] = item.selection_id
        payload["status"] = item.status
        payload["impact_reason"] = payload.get("diff_message") or (
            "CRITICAL_MODIFICATION" if payload.get("staleness_flag") == "CRITICAL_MODIFICATION" else "No structural change detected"
        )
        payload["impact_flag"] = payload.get("staleness_flag") or (
            "Cosmetic change" if item.status == "VALID_WITH_WARNING" else "VALID"
        )
        response_items.append(payload)

    return response_items
