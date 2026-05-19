from __future__ import annotations

from pathlib import Path
from typing import Any

from .analysis import extract_keywords, normalize_space
from .database import DEFAULT_DB_PATH, connect, json_dumps, json_loads
from .llm_service import answer_with_sources
from .search import search_documents


def answer_question(question: str, db_path: str | Path = DEFAULT_DB_PATH) -> dict[str, Any]:
    clean_question = normalize_space(question)
    keywords = extract_keywords(clean_question, limit=5)
    query = " ".join(keywords) if keywords else clean_question
    hits = search_documents(query, db_path=db_path, limit=5)
    if not hits and query != clean_question:
        hits = search_documents(clean_question, db_path=db_path, limit=5)

    sources = [
        {
            "index": index,
            "file_id": hit["file_id"],
            "file": hit["name"],
            "path": hit["path"],
            "course": hit["course"],
            "snippet": strip_marks(hit["snippet"]),
        }
        for index, hit in enumerate(hits[:3], start=1)
    ]
    answer = answer_with_sources(clean_question, sources)

    with connect(db_path) as conn:
        conn.execute(
            "INSERT INTO qa_sessions(question, answer, sources) VALUES (?, ?, ?)",
            (clean_question, answer, json_dumps(sources)),
        )
    return {"question": clean_question, "answer": answer, "sources": sources}


def list_qa_sessions(db_path: str | Path = DEFAULT_DB_PATH, limit: int = 20) -> list[dict[str, Any]]:
    with connect(db_path) as conn:
        rows = conn.execute(
            """
            SELECT id, question, answer, sources, created_at
            FROM qa_sessions
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    sessions = []
    for row in rows:
        data = dict(row)
        data["sources"] = json_loads(data.get("sources"), [])
        sessions.append(data)
    return sessions


def strip_marks(text: str) -> str:
    return normalize_space(text.replace("<mark>", "").replace("</mark>", ""))
