# Approach Document: CardioTrack CT-200 QA Traceability Engine

## 1. Data Model Architecture

The regulatory source document is represented as a hierarchical tree of requirement-bearing nodes. Each node is persisted in SQLite through SQLAlchemy as a row in the document node table, with a self-referential foreign key field, `parent_id`, preserving parent-child relationships structurally in the database. To support rapid traversal and deterministic matching across versions, each node also carries an absolute `node_path` string such as `Device Overview/Intended Use`, which encodes the section hierarchy as a stable, query-friendly identifier.

The model is intentionally split between structured regulatory content and generated QA artifacts. Requirement nodes remain strongly typed and relational so they can be versioned, diffed, and selected safely. LLM-generated test suites are decoupled from the requirement tree and stored in a flexible JSON-compatible payload structure so they can be associated with historical selection states without forcing unnecessary relational schema complexity.

## 2. Document Versioning & Semantic Matching Strategy

Incoming manual revisions are parsed into a new document version and then matched against previous versions through a path-plus-hash strategy. For each newly parsed node, the system first attempts to locate a historical node with the exact same absolute `node_path`. If the historical node exists and the SHA-256 `content_hash` is identical, the new node is treated as the same logical requirement state and the system reuses the prior logical reference rather than creating duplicate data assets.

If the hash differs, the system creates a new version state for that node, computes a text diff using Python's `difflib`, and marks any downstream pinned test cases generated from the prior version as `STALE`. This preserves traceability continuity while making the evolution of technical requirements explicit. Known failure mode: if a requirement heading is renamed, for example from `Safety Features` to `Safety Protocols`, the structural path lookup breaks and the old requirement is effectively treated as deleted and replaced by a new section.

### Tree-parsing decisions and irregular inputs

The parser uses a stack-based markdown heading parser so each heading becomes a node and its parent is inferred from the current heading level. This keeps the tree structure deterministic even when sections are nested. When the input contains irregularities, the system handles them conservatively:

- Missing or empty body text is preserved as an empty string and still produces a node so the tree does not collapse.
- Non-heading content is ignored as body text for the nearest heading rather than breaking the parse.
- Complex markdown tables or embedded HTML fragments are preserved as plain text rather than being fully parsed, which avoids crashes but reduces semantic precision.
- If the document contains no markdown headings at all, a single root node is created so the app remains robust.

## 3. LLM Integration, Validation, & Idempotency

The LLM pipeline uses a strict structured-output design built around a Pydantic schema. The core response contract is a `QATestSuite` that contains a `List[TestCase]`, with each `TestCase` requiring an `id`, `steps`, and `expected_result`, and the suite itself constrained to exactly 3–5 test cases. The implementation uses a provider-backed SDK path (Google GenAI or OpenAI-compatible structured output) so malformed responses are rejected at the schema boundary rather than silently accepted.

If the LLM returns invalid JSON, a schema mismatch, or any runtime parsing failure, the service raises a structured exception and performs exactly one automated retry with a reinforced prompt that emphasizes schema correctness and strict JSON formatting. If that second attempt also fails, the system raises a standard validation error to prevent unsafe downstream execution. The idempotency policy is conservative: if the same version-pinned selection is requested again and the source node hashes have not changed, the system serves the cached test suite immediately to minimize API cost and preserve low latency.

## 4. Requirement Decision Log

1. **What's the one part of this system most likely to silently give wrong results without erroring? How would you catch it?**
   The LLM is most likely to silently produce test steps that are semantically close but slightly wrong in variable detail, such as specifying an incorrect auto-deflation threshold without violating the JSON structure. We would catch this by adding a post-generation assertion validator that cross-references numerical and behavioral values from the requirement text with the generated test steps before the suite is accepted.

2. **Where did you choose simplicity over correctness because of time, and what would break first if this went to production as-is?**
   We chose a path-based version matcher instead of a more robust semantic matcher or AST-based structural parser. In production, any rename, section reorganization, or paragraph restructuring that changes the absolute path would cause the traceability engine to treat previously stable test cases as if they belonged to a new requirement set.

3. **Name one input (to your parser, your versioning matcher, or your LLM call) that you did not handle, and what your system does when it sees it.**
   The parser does not handle embedded HTML fragments or complex markdown tables inside requirement bodies with full fidelity. When these anomalies appear, the system preserves them as raw plain text so the application remains robust and does not crash, but the context passed to the LLM is less semantically precise than the source document.
