from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from typing import Any

from .analysis import chunk_text, cooccurring_pairs, extract_concepts, extract_keywords, summarize_text
from .config import max_file_bytes
from .database import DEFAULT_DB_PATH, connect, init_db, json_dumps, reset_db
from .parsers import SUPPORTED_EXTENSIONS, parse_file


SKIP_DIRS = {".git", ".next", "node_modules", "__pycache__", ".pytest_cache", "venv", ".venv", "uploaded_materials"}


def scan_folder(folder: str | Path, db_path: str | Path = DEFAULT_DB_PATH, clear_existing: bool = True) -> dict[str, Any]:
    root = Path(folder).expanduser().resolve()
    if not root.exists() or not root.is_dir():
        raise FileNotFoundError(f"Folder does not exist: {root}")
    if clear_existing:
        reset_db(db_path)
    else:
        init_db(db_path)

    files, skipped = collect_scan_candidates(root)
    stats = {"root": str(root), "found": len(files), "imported": 0, "failed": 0, "skipped": skipped, "removed": 0}
    if not clear_existing:
        stats["removed"] = remove_missing_files(root, files, db_path)
    for file_path in files:
        try:
            import_file(file_path, root, db_path)
            stats["imported"] += 1
        except Exception as exc:
            record_failed_file(file_path, root, exc, db_path)
            stats["failed"] += 1
    rebuild_file_relations(db_path)
    cleanup_orphan_concepts(db_path)
    return stats


def collect_scan_candidates(root: Path) -> tuple[list[Path], int]:
    files: list[Path] = []
    skipped = 0
    for current, dirs, filenames in os.walk(root):
        dirs[:] = sorted(name for name in dirs if name not in SKIP_DIRS)
        for filename in sorted(filenames):
            path = Path(current) / filename
            if path.suffix.lower() in SUPPORTED_EXTENSIONS:
                files.append(path)
            else:
                skipped += 1
    return sorted(files, key=lambda item: str(item).lower()), skipped


def import_file(file_path: Path, root: Path, db_path: str | Path = DEFAULT_DB_PATH) -> None:
    stat = file_path.stat()
    limit = max_file_bytes()
    if stat.st_size > limit:
        raise ValueError(f"File exceeds size limit ({limit} bytes): {file_path.name}")
    parsed = parse_file(file_path)
    course = infer_course(file_path, root)
    summary = summarize_text(parsed.body)
    keywords = extract_keywords(parsed.body)
    concepts = extract_concepts(parsed.body, keywords)
    chunks = chunk_text(parsed.body)
    modified_at = datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds")
    evidence = str(file_path.resolve())

    with connect(db_path) as conn:
        cursor = conn.execute(
            """
            INSERT INTO files(path, name, extension, size, modified_at, course, status, error)
            VALUES (?, ?, ?, ?, ?, ?, 'indexed', NULL)
            ON CONFLICT(path) DO UPDATE SET
                name=excluded.name,
                extension=excluded.extension,
                size=excluded.size,
                modified_at=excluded.modified_at,
                course=excluded.course,
                status='indexed',
                error=NULL,
                imported_at=CURRENT_TIMESTAMP
            RETURNING id
            """,
            (str(file_path.resolve()), file_path.name, file_path.suffix.lower(), stat.st_size, modified_at, course),
        )
        file_id = int(cursor.fetchone()["id"])
        purge_file_artifacts(conn, file_id, evidence)

        cursor = conn.execute(
            "INSERT INTO documents(file_id, title, body, summary, keywords) VALUES (?, ?, ?, ?, ?) RETURNING id",
            (file_id, parsed.title, parsed.body, summary, json_dumps(keywords)),
        )
        document_id = int(cursor.fetchone()["id"])

        concept_ids: dict[str, int] = {}
        for concept in concepts:
            cursor = conn.execute(
                """
                INSERT INTO concepts(name, kind, description)
                VALUES (?, ?, ?)
                ON CONFLICT(name) DO UPDATE SET
                    kind=excluded.kind,
                    description=excluded.description
                RETURNING id
                """,
                (concept["name"], concept["kind"], concept["description"]),
            )
            concept_id = int(cursor.fetchone()["id"])
            concept_ids[concept["name"]] = concept_id
            upsert_relation(conn, "file", file_id, "concept", concept_id, "contains", 1.0, evidence)

        for index, content in enumerate(chunks):
            cursor = conn.execute(
                "INSERT INTO chunks(document_id, file_id, chunk_index, content) VALUES (?, ?, ?, ?) RETURNING id",
                (document_id, file_id, index, content),
            )
            chunk_id = int(cursor.fetchone()["id"])
            conn.execute(
                "INSERT INTO search_index(content, file_id, document_id, chunk_id) VALUES (?, ?, ?, ?)",
                (content, file_id, document_id, chunk_id),
            )

        core_concepts = list(concept_ids.keys())[:12]
        for left, right, weight in cooccurring_pairs(core_concepts):
            upsert_relation(conn, "concept", concept_ids[left], "concept", concept_ids[right], "related", weight, evidence)


def record_failed_file(file_path: Path, root: Path, exc: Exception, db_path: str | Path) -> None:
    size, modified_at = safe_file_metadata(file_path)
    evidence = str(file_path.resolve())
    with connect(db_path) as conn:
        cursor = conn.execute(
            """
            INSERT INTO files(path, name, extension, size, modified_at, course, status, error)
            VALUES (?, ?, ?, ?, ?, ?, 'failed', ?)
            ON CONFLICT(path) DO UPDATE SET
                name=excluded.name,
                extension=excluded.extension,
                size=excluded.size,
                modified_at=excluded.modified_at,
                course=excluded.course,
                status='failed',
                error=excluded.error,
                imported_at=CURRENT_TIMESTAMP
            RETURNING id
            """,
            (
                evidence,
                file_path.name,
                file_path.suffix.lower(),
                size,
                modified_at,
                infer_course(file_path, root),
                error_message(exc),
            ),
        )
        file_id = int(cursor.fetchone()["id"])
        purge_file_artifacts(conn, file_id, evidence)


def safe_file_metadata(file_path: Path) -> tuple[int, str]:
    try:
        stat = file_path.stat()
    except OSError:
        return 0, datetime.now().isoformat(timespec="seconds")
    return stat.st_size, datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds")


def error_message(exc: Exception) -> str:
    message = str(exc).strip()
    return message or exc.__class__.__name__


def infer_course(file_path: Path, root: Path) -> str:
    try:
        relative = file_path.resolve().relative_to(root.resolve())
    except ValueError:
        return file_path.parent.name or "未分类课程"
    if len(relative.parts) > 1:
        return relative.parts[0]
    return root.name or "未分类课程"


def upsert_relation(conn, source_type: str, source_id: int, target_type: str, target_id: int, relation_type: str, weight: float, evidence: str) -> None:
    conn.execute(
        """
        INSERT INTO relations(source_type, source_id, target_type, target_id, relation_type, weight, evidence)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(source_type, source_id, target_type, target_id, relation_type)
        DO UPDATE SET weight = relations.weight + excluded.weight, evidence = excluded.evidence
        """,
        (source_type, source_id, target_type, target_id, relation_type, weight, evidence),
    )


def purge_file_artifacts(conn, file_id: int, evidence: str) -> None:
    conn.execute("DELETE FROM search_index WHERE file_id = ?", (file_id,))
    conn.execute("DELETE FROM documents WHERE file_id = ?", (file_id,))
    conn.execute(
        """
        DELETE FROM relations
        WHERE (source_type = 'file' AND source_id = ?)
           OR (target_type = 'file' AND target_id = ?)
           OR evidence = ?
        """,
        (file_id, file_id, evidence),
    )


def remove_missing_files(root: Path, current_files: list[Path], db_path: str | Path = DEFAULT_DB_PATH) -> int:
    current = {str(path.resolve()) for path in current_files}
    removed = 0
    with connect(db_path) as conn:
        rows = conn.execute("SELECT id, path FROM files").fetchall()
        for row in rows:
            stored_path = Path(row["path"])
            try:
                stored_path.resolve().relative_to(root.resolve())
            except ValueError:
                continue
            if str(stored_path.resolve()) in current:
                continue
            purge_file_artifacts(conn, int(row["id"]), str(stored_path.resolve()))
            conn.execute("DELETE FROM files WHERE id = ?", (int(row["id"]),))
            removed += 1
    return removed


def cleanup_orphan_concepts(db_path: str | Path = DEFAULT_DB_PATH) -> None:
    with connect(db_path) as conn:
        conn.execute(
            """
            DELETE FROM concepts
            WHERE id NOT IN (
                SELECT target_id FROM relations WHERE target_type = 'concept'
                UNION
                SELECT source_id FROM relations WHERE source_type = 'concept'
            )
            """
        )


def rebuild_file_relations(db_path: str | Path = DEFAULT_DB_PATH) -> None:
    with connect(db_path) as conn:
        conn.execute("DELETE FROM relations WHERE source_type = 'file' AND target_type = 'file'")
        rows = conn.execute(
            """
            SELECT r.source_id AS file_id, c.name AS concept_name
            FROM relations r
            JOIN concepts c ON c.id = r.target_id
            JOIN files f ON f.id = r.source_id
            WHERE r.source_type = 'file'
              AND r.target_type = 'concept'
              AND r.relation_type = 'contains'
              AND f.status = 'indexed'
            """
        ).fetchall()
        concepts_by_file: dict[int, set[str]] = {}
        for row in rows:
            concepts_by_file.setdefault(int(row["file_id"]), set()).add(row["concept_name"])
        file_ids = sorted(concepts_by_file)
        for index, left_id in enumerate(file_ids):
            for right_id in file_ids[index + 1 :]:
                shared = sorted(concepts_by_file[left_id] & concepts_by_file[right_id])
                if not shared:
                    continue
                weight = min(5.0, 1.0 + len(shared) / 3.0)
                conn.execute(
                    """
                    INSERT INTO relations(source_type, source_id, target_type, target_id, relation_type, weight, evidence)
                    VALUES ('file', ?, 'file', ?, 'related', ?, ?)
                    """,
                    (left_id, right_id, weight, "shared concepts: " + ", ".join(shared[:8])),
                )
