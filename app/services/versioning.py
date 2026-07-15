from __future__ import annotations

from typing import List, Dict

from app.services.parser import ParsedDocument


def compare_versions(v1: ParsedDocument, v2: ParsedDocument) -> List[Dict[str, object]]:
    results: List[Dict[str, object]] = []
    v1_index = {node.node_key: node for node in v1.nodes}
    v2_index = {node.node_key: node for node in v2.nodes}
    for key in sorted(set(v1_index) | set(v2_index)):
        left = v1_index.get(key)
        right = v2_index.get(key)
        if left and right:
            status = "changed" if left.content_hash != right.content_hash else "unchanged"
        elif left:
            status = "removed"
        else:
            status = "added"
        results.append({"node_key": key, "status": status, "heading": right.heading if right else left.heading})
    return results
