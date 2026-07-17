# CardioTrack CT-200 — Regulatory QA Traceability Engine

A production-grade, compliance-focused FastAPI backend designed to parse medical device technical manuals into structured hierarchical trees, handle semantic version updates, manage version-pinned requirement selections, and surface dynamic stale-traceability tracking metrics across document revisions.

## Quick Start for Reviewers

If you want to run this project locally in a few minutes, follow these steps from the repository root:

```powershell
py -3.10 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m uvicorn main:app --reload
```

Then open:

- Swagger UI: http://127.0.0.1:8000/docs
- ReDoc: http://127.0.0.1:8000/redoc

If you are on Windows, you can also run the convenience script:

```powershell
./run.ps1
```

## 1. Prerequisites & Installation

Ensure you have Python 3.10+ installed.

```bash
# Clone the repository and navigate to the project directory
cd ct200-qa-traceability-api

# Create a clean virtual environment
python -m venv .venv

# Activate the virtual environment
# On Windows:
.venv\Scripts\activate
# On macOS/Linux:
source .venv/bin/activate

# Install all required project dependencies
pip install -r requirements.txt
```

## 2. Project Overview

This application provides a robust backend workflow for regulatory QA traceability:

- Parses a medical-device manual into a hierarchical requirement tree
- Stores each ingested manual as a versioned document snapshot
- Matches nodes across revisions using path and content-based logic
- Supports version-pinned requirement selections for downstream QA generation
- Generates structured QA test suites and flags them as stale when source requirements change

The implementation is built with FastAPI, SQLAlchemy, SQLite, Pydantic, and a structured LLM generation layer.

## 3. Architecture at a Glance

The solution is organized as follows:

- [main.py](main.py) — FastAPI application entry point and startup wiring
- [app/routes.py](app/routes.py) — REST API endpoints for browsing, searching, selecting, and generating test cases
- [app/services/parser.py](app/services/parser.py) — Custom manual parsing logic for hierarchical node extraction
- [app/services/ingestion.py](app/services/ingestion.py) — Version ingestion, matching, diffing, and stale-state marking
- [app/services/llm.py](app/services/llm.py) — Structured QA generation with schema validation and fallback behavior
- [app/db/models.py](app/db/models.py) — SQLAlchemy models for versions, nodes, selections, and generated suites

## 4. Running the Application

Start the API locally with:

```bash
uvicorn main:app --reload
```

Then open the interactive API docs:

- Swagger UI: http://127.0.0.1:8000/docs
- ReDoc: http://127.0.0.1:8000/redoc

## 5. Configuration

The application reads configuration from environment variables and the local config module.

### Environment Variables

- `LLM_API_KEY`: API key for a configured LLM provider
- `LLM_PROVIDER`: Provider name; defaults to `google`
- `LLM_MODEL`: Model name; defaults to `gemini-2.0-flash`

When a live provider is configured, the API uses it to generate structured QA suites. The previous mock fallback path has been removed, so generation will raise an error if a provider is not configured correctly.

## 6. Core API Endpoints

### Node Browsing & Diffing

- `GET /nodes/top-level` — List top-level document sections
- `GET /nodes/{node_id}` — Retrieve a node and its children
- `GET /nodes/search` — Search node headings and body text
- `GET /nodes/{node_id}/diff` — Check whether a node changed compared to an earlier version

### Manual Ingestion

- `POST /admin/ingest` — Ingest a manual file as a new document version

### Selection & QA Generation

- `POST /selections` — Create a version-pinned selection from one or more nodes
- `POST /selections/{selection_id}/generate-tests` — Generate QA test cases from selected requirement context
- `GET /test-cases` — Retrieve generated test suites with traceability status, impact classification, and detailed change justification

#### Retrieval response shape

The `GET /test-cases` endpoint returns a JSON array where each item contains:

- `status`: the generation state (`VALID`, `VALID_WITH_WARNING`, or `STALE`)
- `traceability_status`: the current version-tracking state for the selection
- `impact_reason`: the detailed rationale for the current impact state
- `impact_flag`: the explicit classification flag surfaced for downstream inspectors
- `selection_id`: the owning selection identifier
- `test_cases`: the generated QA cases from the original selection payload
- `context`: the reconstructed requirement context used to generate the test cases

Example responses:

```json
[
  {
    "status": "VALID_WITH_WARNING",
    "traceability_status": "VALID",
    "impact_reason": "Cosmetic text changes detected; structural criteria intact.",
    "impact_flag": "Cosmetic change",
    "selection_id": 1,
    "context": "The device displays E3 and auto-deflates within 2 seconds.",
    "test_cases": [
      {
        "id": "tc-1",
        "steps": ["Inspect the display behavior"],
        "expected_result": "The device shows the expected alert state"
      }
    ]
  }
]
```

```json
[
  {
    "status": "STALE",
    "traceability_status": "STALE",
    "impact_reason": "CRITICAL_MODIFICATION",
    "impact_flag": "CRITICAL_MODIFICATION",
    "selection_id": 1,
    "context": "The device displays E3 and auto-deflates within 2 seconds.",
    "test_cases": [
      {
        "id": "tc-1",
        "steps": ["Inspect the display behavior"],
        "expected_result": "The device shows the expected alert state"
      }
    ],
    "staleness_flag": "CRITICAL_MODIFICATION",
    "diff_message": "CRITICAL_MODIFICATION"
  }
]
```

## 7. Example Workflow

### Ingest a manual version

```bash
curl -X POST "http://127.0.0.1:8000/admin/ingest" \
  -H "Content-Type: application/json" \
  -d '{"file_name":"ct200_manual.md","version_label":"v1"}'
```

### Trigger the v1 → v2 re-ingestion flow

The repository includes sample manuals for both versions. To demonstrate the version-change workflow explicitly, ingest the first version and then the second version:

```bash
curl -X POST "http://127.0.0.1:8000/admin/ingest" \
  -H "Content-Type: application/json" \
  -d '{"file_name":"ct200_manual.md","version_label":"v1"}'

curl -X POST "http://127.0.0.1:8000/admin/ingest" \
  -H "Content-Type: application/json" \
  -d '{"file_name":"ct200_manual_v2.md","version_label":"v2"}'
```

This creates the version lineage needed for the re-ingestion and stale-traceability behavior to appear.

### Create a selection

```bash
curl -X POST "http://127.0.0.1:8000/selections" \
  -H "Content-Type: application/json" \
  -d '{"name":"Safety review","node_ids":[1,2,3],"version_id":1}'
```

### Generate QA test cases

```bash
curl -X POST "http://127.0.0.1:8000/selections/1/generate-tests"
```

## 8. Sample Data

The repository includes sample manuals for ingestion and validation:

- [data/ct200_manual.md](data/ct200_manual.md)
- [data/ct200_manual_v2.md](data/ct200_manual_v2.md)

These files support the built-in re-ingestion workflow and demonstrate how version changes are tracked over time.

## 9. Testing

Run the test suite with:

```bash
pytest -q
```

The current test coverage includes parser behavior, version comparison, and the selection-to-generation flow.

## 10. Notes for Production Use

This implementation is already structured for real-world deployment scenarios, but a few hardening steps are recommended before production rollout:

- Replace the fallback LLM path with a production provider integration and real credentials
- Add authentication and authorization for administrative and generation endpoints
- Extend parser robustness for more complex embedded HTML or tabular content
- Introduce structured audit logging and role-based traceability review workflows

---

This project is intended to support regulated QA traceability workflows with clear version lineage, explicit selection pinning, and reliable stale-state detection for generated test artifacts.
