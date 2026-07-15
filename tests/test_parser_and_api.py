from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from main import app
from app.db.database import SessionLocal
from app.db.models import DocumentNode, DocumentVersion, GeneratedTestCaseSet, Selection
from app.services.ingestion import _mark_test_cases_stale
from app.services.llm import QATestSuite, TestCase as LLMTestCase, generate_test_cases
from app.services.parser import ManualParser
from app.services.versioning import compare_versions

client = TestClient(app)


def test_duplicate_headings_get_distinct_node_keys_and_parents(tmp_path: Path):
    manual = tmp_path / "manual.md"
    manual.write_text(
        """# CT-200\n## Safety\nFirst safety note\n### Warning\nWatch out\n## Safety\nSecond safety note\n### Warning\nSecond watch out\n""",
        encoding="utf-8",
    )

    parsed = ManualParser(manual).parse("v1")
    assert len(parsed.nodes) >= 4
    first = parsed.nodes[0]
    second = parsed.nodes[2]

    assert first.node_key != second.node_key
    assert first.parent_key is None
    assert second.parent_key is None


def test_version_comparison_marks_changed_nodes():
    v1 = ManualParser(Path("data/ct200_manual.md")).parse("v1")
    v2 = ManualParser(Path("data/ct200_manual_v2.md")).parse("v2")

    comparison = compare_versions(v1, v2)
    assert any(item["status"] == "changed" for item in comparison)
    assert any(item["status"] == "unchanged" for item in comparison)


def test_selection_generation_flow(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "google")
    monkeypatch.setenv("LLM_API_KEY", "dummy-key")

    def fake_provider(prompt: str):
        return QATestSuite(
            test_cases=[
                LLMTestCase(id="tc-1", steps=["Inspect the device state"], expected_result="The monitor reports the expected state"),
                LLMTestCase(id="tc-2", steps=["Run the safety check"], expected_result="The safety check completes successfully"),
                LLMTestCase(id="tc-3", steps=["Verify the warning display"], expected_result="The warning display is visible"),
            ]
        )

    monkeypatch.setattr("app.services.llm._call_google_sdk", fake_provider)

    response = client.get("/nodes/top-level")
    assert response.status_code == 200

    selection_payload = {
        "name": "Critical Safety Features",
        "version_id": 1,
        "node_ids": [1, 2],
    }
    selection_response = client.post("/selections", json=selection_payload)
    assert selection_response.status_code == 200

    selection_id = selection_response.json()["id"]
    generation_response = client.post(f"/selections/{selection_id}/generate-tests")
    assert generation_response.status_code == 200
    payload = generation_response.json()
    assert payload["test_cases"]
    assert len(payload["test_cases"]) >= 3


def test_generation_falls_back_when_no_llm_api_key(monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.setenv("LLM_PROVIDER", "google")

    suite = generate_test_cases("Safety verification for the CT-200 alarm display")

    assert len(suite.test_cases) >= 3
    assert suite.test_cases[0].id.startswith("tc-")


def test_generation_retries_once_after_schema_error(monkeypatch):
    calls = []

    def fake_provider(prompt: str):
        calls.append(prompt)
        if len(calls) == 1:
            raise ValueError("malformed provider payload")
        return QATestSuite(
            test_cases=[
                LLMTestCase(id="tc-1", steps=["Inspect the device state"], expected_result="The monitor reports the expected state"),
                LLMTestCase(id="tc-2", steps=["Run the safety check"], expected_result="The safety check completes successfully"),
                LLMTestCase(id="tc-3", steps=["Verify the warning display"], expected_result="The warning display is visible"),
            ]
        )

    monkeypatch.setenv("LLM_PROVIDER", "google")
    monkeypatch.setenv("LLM_API_KEY", "dummy-key")
    monkeypatch.setattr("app.services.llm._call_google_sdk", fake_provider)

    suite = generate_test_cases("context")

    assert len(suite.test_cases) == 3
    assert len(calls) == 2


def test_change_classification_distinguishes_cosmetic_and_critical_changes():
    db = SessionLocal()
    try:
        version = DocumentVersion(name="CT-200", version_label="v1", file_name="manual.md")
        db.add(version)
        db.flush()

        selection = Selection(name="impact-check", version_id=version.id)
        db.add(selection)
        db.flush()

        generation = GeneratedTestCaseSet(
            selection_id=selection.id,
            source_version_id=version.id,
            prompt_hash="hash",
            payload={"context": "The device displays E3 and auto-deflates within 2 seconds."},
            status="VALID",
        )
        db.add(generation)
        db.flush()

        historical_node = DocumentNode(
            version_id=version.id,
            node_key="safety-1",
            heading="Safety",
            level=2,
            body_text="The device displays E3 and auto-deflates within 2 seconds.",
            content_hash="old-hash",
            parent_id=None,
            path="Safety",
        )
        cosmetic_node = DocumentNode(
            version_id=version.id,
            node_key="safety-2",
            heading="Safety",
            level=2,
            body_text="the device displays e3 and auto-deflates within 2 seconds!!",
            content_hash="new-hash",
            parent_id=None,
            path="Safety",
        )
        critical_node = DocumentNode(
            version_id=version.id,
            node_key="safety-3",
            heading="Safety",
            level=2,
            body_text="the device displays e4 and auto-deflates within 3 seconds!!",
            content_hash="newer-hash",
            parent_id=None,
            path="Safety",
        )

        _mark_test_cases_stale(db, historical_node, cosmetic_node)
        db.refresh(generation)
        assert generation.status == "VALID_WITH_WARNING"
        assert generation.payload["diff_message"] == "Cosmetic text changes detected; structural criteria intact."

        generation.status = "VALID"
        generation.payload = {"context": "The device displays E3 and auto-deflates within 2 seconds."}
        db.add(generation)
        db.flush()

        _mark_test_cases_stale(db, historical_node, critical_node)
        db.refresh(generation)
        assert generation.status == "STALE"
        assert generation.payload["staleness_flag"] == "CRITICAL_MODIFICATION"
    finally:
        db.close()
