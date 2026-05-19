from __future__ import annotations

from pathlib import Path
from typing import Any

import networkx as nx

from .database import DEFAULT_DB_PATH, connect, json_loads


def knowledge_graph(db_path: str | Path = DEFAULT_DB_PATH) -> dict[str, list[dict[str, Any]]]:
    nodes: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, Any]] = []

    with connect(db_path) as conn:
        files = conn.execute("SELECT id, name, course, extension FROM files WHERE status = 'indexed'").fetchall()
        concepts = conn.execute("SELECT id, name, kind FROM concepts").fetchall()
        relations = conn.execute("SELECT * FROM relations ORDER BY weight DESC").fetchall()

    for row in files:
        course_id = f"course:{row['course']}"
        nodes[course_id] = {"id": course_id, "label": row["course"], "type": "course"}
        file_id = f"file:{row['id']}"
        nodes[file_id] = {"id": file_id, "label": row["name"], "type": "file", "course": row["course"], "extension": row["extension"]}
        edges.append({"id": f"{course_id}->{file_id}", "source": course_id, "target": file_id, "label": "包含", "type": "contains", "weight": 1})

    for row in concepts:
        nodes[f"concept:{row['id']}"] = {"id": f"concept:{row['id']}", "label": row["name"], "type": "concept", "kind": row["kind"]}

    for row in relations[:400]:
        source = f"{row['source_type']}:{row['source_id']}"
        target = f"{row['target_type']}:{row['target_id']}"
        if source in nodes and target in nodes:
            edges.append(
                {
                    "id": f"{source}->{target}:{row['relation_type']}",
                    "source": source,
                    "target": target,
                    "label": relation_label(row["relation_type"]),
                    "type": row["relation_type"],
                    "weight": row["weight"],
                }
            )
    return {"nodes": list(nodes.values()), "edges": edges}


def concept_detail(name: str, db_path: str | Path = DEFAULT_DB_PATH) -> dict[str, Any] | None:
    with connect(db_path) as conn:
        concept = conn.execute("SELECT * FROM concepts WHERE name = ? COLLATE NOCASE", (name,)).fetchone()
        if not concept:
            concept = conn.execute("SELECT * FROM concepts WHERE name LIKE ? ESCAPE '\\' LIMIT 1", (like_contains(name),)).fetchone()
        if not concept:
            return None
        concept_id = int(concept["id"])
        files = conn.execute(
            """
            SELECT f.id, f.name, f.path, f.course, d.summary, d.keywords, r.weight
            FROM relations r
            JOIN files f ON f.id = r.source_id
            LEFT JOIN documents d ON d.file_id = f.id
            WHERE r.source_type = 'file' AND r.target_type = 'concept' AND r.target_id = ?
            ORDER BY r.weight DESC, f.name
            """,
            (concept_id,),
        ).fetchall()
        related = conn.execute(
            """
            SELECT c.id, c.name, c.kind, r.weight
            FROM relations r
            JOIN concepts c ON
                (r.source_type = 'concept' AND r.source_id = ? AND c.id = r.target_id)
                OR
                (r.target_type = 'concept' AND r.target_id = ? AND c.id = r.source_id)
            WHERE r.relation_type = 'related'
            ORDER BY r.weight DESC
            LIMIT 12
            """,
            (concept_id, concept_id),
        ).fetchall()
    file_items = []
    for row in files:
        data = dict(row)
        data["keywords"] = json_loads(data.get("keywords"), [])
        file_items.append(data)
    return {"concept": dict(concept), "files": file_items, "related": [dict(row) for row in related]}


def learning_path(name: str, db_path: str | Path = DEFAULT_DB_PATH) -> dict[str, Any]:
    detail = concept_detail(name, db_path)
    if not detail:
        return {"concept": name, "prerequisites": [], "reading_order": [], "message": "没有找到该概念。"}

    graph = nx.Graph()
    kg = knowledge_graph(db_path)
    for node in kg["nodes"]:
        graph.add_node(node["id"], **node)
    for edge in kg["edges"]:
        graph.add_edge(edge["source"], edge["target"], weight=edge.get("weight", 1), label=edge.get("label", "相关"))

    concept_node = f"concept:{detail['concept']['id']}"
    prerequisites = []
    for related in detail["related"][:6]:
        prerequisites.append({"name": related["name"], "kind": related["kind"], "reason": "与目标概念在课程资料中共同出现，可作为前置或相邻概念复习。"})

    file_scores = []
    for file_item in detail["files"]:
        node_id = f"file:{file_item['id']}"
        try:
            distance = nx.shortest_path_length(graph, node_id, concept_node)
        except nx.NetworkXNoPath:
            distance = 99
        file_scores.append((distance, -float(file_item.get("weight") or 0), file_item))
    reading_order = [item for _, _, item in sorted(file_scores, key=lambda value: (value[0], value[1], value[2]["name"]))]
    return {"concept": detail["concept"]["name"], "prerequisites": prerequisites, "reading_order": reading_order}


def relation_label(relation_type: str) -> str:
    return {"contains": "包含", "related": "相关", "depends": "依赖"}.get(relation_type, relation_type)


def like_contains(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"
