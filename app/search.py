from __future__ import annotations

from pathlib import Path
from typing import Any

import re

from .analysis import DOMAIN_TERMS, normalize_space
from .database import DEFAULT_DB_PATH, connect, json_loads


def search_documents(query: str, db_path: str | Path = DEFAULT_DB_PATH, limit: int = 10) -> list[dict[str, Any]]:
    q = normalize_space(query)
    if not q:
        return []
    with connect(db_path) as conn:
        try:
            rows = conn.execute(
                """
                SELECT f.id AS file_id, f.name, f.path, f.course, d.title, c.id AS chunk_id,
                       snippet(search_index, 0, '<mark>', '</mark>', '...', 18) AS snippet,
                       bm25(search_index) AS score
                FROM search_index
                JOIN chunks c ON c.id = search_index.chunk_id
                JOIN files f ON f.id = search_index.file_id
                JOIN documents d ON d.id = search_index.document_id
                WHERE search_index MATCH ?
                ORDER BY score
                LIMIT ?
                """,
                (fts_query(q), limit),
            ).fetchall()
        except Exception:
            rows = []
        if not rows:
            rows = fallback_like_search(conn, q, limit)
    return [dict(row) for row in rows]


def get_file_detail(file_id: int, db_path: str | Path = DEFAULT_DB_PATH) -> dict[str, Any] | None:
    with connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT f.*, d.id AS document_id, d.title, d.summary, d.keywords, d.body
            FROM files f
            LEFT JOIN documents d ON d.file_id = f.id
            WHERE f.id = ?
            """,
            (file_id,),
        ).fetchone()
        if not row:
            return None
        data = dict(row)
        data["keywords"] = json_loads(data.get("keywords"), [])
        data["concepts"] = [
            dict(item)
            for item in conn.execute(
                """
                SELECT c.id, c.name, c.kind, c.description
                FROM relations r
                JOIN concepts c ON c.id = r.target_id
                WHERE r.source_type = 'file' AND r.source_id = ? AND r.target_type = 'concept'
                ORDER BY r.weight DESC, c.name
                """,
                (file_id,),
            ).fetchall()
        ]
        data["related_files"] = [
            dict(item)
            for item in conn.execute(
                """
                SELECT other.id, other.name, other.course, other.path, r.weight, r.evidence
                FROM relations r
                JOIN files other ON
                    (r.source_type = 'file' AND r.source_id = ? AND r.target_type = 'file' AND other.id = r.target_id)
                    OR
                    (r.target_type = 'file' AND r.target_id = ? AND r.source_type = 'file' AND other.id = r.source_id)
                WHERE r.relation_type = 'related'
                ORDER BY r.weight DESC, other.name
                LIMIT 8
                """,
                (file_id, file_id),
            ).fetchall()
        ]
        return data


def list_files(db_path: str | Path = DEFAULT_DB_PATH) -> list[dict[str, Any]]:
    with connect(db_path) as conn:
        rows = conn.execute(
            """
            SELECT f.*, d.title, d.summary, d.keywords
            FROM files f
            LEFT JOIN documents d ON d.file_id = f.id
            ORDER BY f.course, f.name
            """
        ).fetchall()
    result = []
    for row in rows:
        data = dict(row)
        data["keywords"] = json_loads(data.get("keywords"), [])
        result.append(data)
    return result


def stats(db_path: str | Path = DEFAULT_DB_PATH) -> dict[str, int]:
    with connect(db_path) as conn:
        return {
            "files": conn.execute("SELECT COUNT(*) FROM files").fetchone()[0],
            "documents": conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0],
            "chunks": conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0],
            "concepts": conn.execute("SELECT COUNT(*) FROM concepts").fetchone()[0],
            "relations": conn.execute("SELECT COUNT(*) FROM relations").fetchone()[0],
            "courses": conn.execute("SELECT COUNT(DISTINCT course) FROM files").fetchone()[0],
        }


def fts_query(query: str) -> str:
    tokens = [token.strip('"') for token in query.split() if token.strip()]
    if not tokens:
        return query
    return " OR ".join(f'"{token}"' for token in tokens)


def fallback_like_search(conn, query: str, limit: int):
    tokens = fallback_tokens(query)
    if not tokens:
        return []
    where = " OR ".join("c.content LIKE ? ESCAPE '\\'" for _ in tokens)
    params = [like_contains(token) for token in tokens]
    rows = conn.execute(
        f"""
        SELECT f.id AS file_id, f.name, f.path, f.course, d.title, c.id AS chunk_id,
               c.content AS content,
               0 AS score
        FROM chunks c
        JOIN files f ON f.id = c.file_id
        JOIN documents d ON d.id = c.document_id
        WHERE {where}
        LIMIT ?
        """,
        (*params, limit),
    ).fetchall()
    results = []
    for row in rows:
        data = dict(row)
        data["snippet"] = make_snippet(data.pop("content"), tokens)
        results.append(data)
    return results


def fallback_tokens(query: str) -> list[str]:
    lowered = query.lower()
    tokens = [term for term in DOMAIN_TERMS if term.lower() in lowered]
    tokens.extend(re.findall(r"[a-zA-Z][a-zA-Z0-9_\-]{2,}|[\u4e00-\u9fff]{2,10}", query))
    seen = set()
    result = []
    for token in tokens:
        if token not in seen:
            seen.add(token)
            result.append(token)
    return result


def like_contains(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def make_snippet(content: str, tokens: list[str], radius: int = 90) -> str:
    lowered = content.lower()
    match_at = -1
    match_token = ""
    for token in tokens:
        index = lowered.find(token.lower())
        if index >= 0 and (match_at < 0 or index < match_at):
            match_at = index
            match_token = token
    if match_at < 0:
        return content[: radius * 2]
    start = max(match_at - radius, 0)
    end = min(match_at + len(match_token) + radius, len(content))
    snippet = content[start:end]
    if start:
        snippet = "..." + snippet
    if end < len(content):
        snippet += "..."
    return re.sub(re.escape(match_token), lambda m: f"<mark>{m.group(0)}</mark>", snippet, count=1, flags=re.I)
