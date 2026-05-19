from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .config import STATIC_DIR, STATIC_VERSION, max_file_bytes, sample_dir, upload_dir
from .database import DEFAULT_DB_PATH, init_db, reset_db
from .graph_service import concept_detail, knowledge_graph, learning_path
from .ingest import cleanup_orphan_concepts, import_file, rebuild_file_relations, record_failed_file, scan_folder
from .parsers import SUPPORTED_EXTENSIONS
from .qa import answer_question, list_qa_sessions
from .search import get_file_detail, list_files, search_documents, stats


SAMPLE_DIR = sample_dir()
UPLOAD_DIR = upload_dir()
MAX_PATH_LENGTH = 4096
MAX_QUERY_LENGTH = 2000


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db(DEFAULT_DB_PATH)
    yield


app = FastAPI(title="大学课程 Second Brain", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.middleware("http")
async def no_store_for_local_app(request, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    return response


class ImportRequest(BaseModel):
    path: str
    clear_existing: bool = True


class QuestionRequest(BaseModel):
    question: str


@app.get("/")
def index() -> FileResponse:
    response = FileResponse(STATIC_DIR / "index.html")
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Second-Brain-Static-Version"] = STATIC_VERSION
    return response


@app.get("/favicon.ico")
def favicon() -> FileResponse:
    return FileResponse(STATIC_DIR / "favicon.svg", media_type="image/svg+xml")


@app.get("/api/stats")
def api_stats() -> dict[str, int]:
    init_db(DEFAULT_DB_PATH)
    return stats(DEFAULT_DB_PATH)


@app.post("/api/import")
def api_import(request: ImportRequest) -> dict[str, Any]:
    if not request.path.strip():
        raise HTTPException(status_code=400, detail="Folder path is required")
    if len(request.path) > MAX_PATH_LENGTH:
        raise HTTPException(status_code=400, detail=f"Folder path is too long; limit is {MAX_PATH_LENGTH} characters")
    try:
        return scan_folder(request.path.strip(), DEFAULT_DB_PATH, clear_existing=request.clear_existing)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/demo")
def api_demo() -> dict[str, Any]:
    return scan_folder(SAMPLE_DIR, DEFAULT_DB_PATH, clear_existing=True)


@app.post("/api/upload")
async def api_upload(file: UploadFile = File(...), clear_existing: bool = False) -> dict[str, Any]:
    filename = Path(file.filename or "uploaded_file").name
    suffix = Path(filename).suffix.lower()
    if suffix not in SUPPORTED_EXTENSIONS:
        raise HTTPException(status_code=400, detail=f"Unsupported file type: {suffix or 'no extension'}")
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    target = unique_upload_path(UPLOAD_DIR / filename)
    try:
        written = 0
        limit = max_file_bytes()
        with target.open("wb") as handle:
            while chunk := await file.read(1024 * 1024):
                written += len(chunk)
                if written > limit:
                    raise HTTPException(status_code=413, detail=f"File exceeds size limit ({limit} bytes): {filename}")
                handle.write(chunk)
        if clear_existing:
            reset_db(DEFAULT_DB_PATH)
        else:
            init_db(DEFAULT_DB_PATH)
        try:
            import_file(target, UPLOAD_DIR, DEFAULT_DB_PATH)
        except Exception as exc:
            record_failed_file(target, UPLOAD_DIR, exc, DEFAULT_DB_PATH)
            rebuild_file_relations(DEFAULT_DB_PATH)
            cleanup_orphan_concepts(DEFAULT_DB_PATH)
            return {"root": str(UPLOAD_DIR), "found": 1, "imported": 0, "failed": 1, "skipped": 0, "removed": 0, "path": str(target), "error": str(exc)}
        rebuild_file_relations(DEFAULT_DB_PATH)
        cleanup_orphan_concepts(DEFAULT_DB_PATH)
        return {"root": str(UPLOAD_DIR), "found": 1, "imported": 1, "failed": 0, "skipped": 0, "removed": 0, "path": str(target)}
    except HTTPException:
        if target.exists():
            target.unlink()
        raise
    except Exception as exc:
        if target.exists():
            target.unlink()
        raise HTTPException(status_code=500, detail=f"Upload import failed: {exc}") from exc


@app.get("/api/files")
def api_files() -> list[dict[str, Any]]:
    return list_files(DEFAULT_DB_PATH)


@app.get("/api/files/{file_id}")
def api_file_detail(file_id: int) -> dict[str, Any]:
    detail = get_file_detail(file_id, DEFAULT_DB_PATH)
    if not detail:
        raise HTTPException(status_code=404, detail="File not found")
    return detail


@app.get("/api/search")
def api_search(q: str = Query(..., max_length=MAX_QUERY_LENGTH), limit: int = Query(10, ge=1, le=50)) -> list[dict[str, Any]]:
    return search_documents(q, DEFAULT_DB_PATH, limit=limit)


@app.post("/api/ask")
def api_ask(request: QuestionRequest) -> dict[str, Any]:
    if not request.question.strip():
        raise HTTPException(status_code=400, detail="Question is required")
    if len(request.question) > MAX_QUERY_LENGTH:
        raise HTTPException(status_code=400, detail=f"Question is too long; limit is {MAX_QUERY_LENGTH} characters")
    return answer_question(request.question, DEFAULT_DB_PATH)


@app.get("/api/qa-sessions")
def api_qa_sessions(limit: int = Query(20, ge=1, le=50)) -> list[dict[str, Any]]:
    return list_qa_sessions(DEFAULT_DB_PATH, limit=limit)


@app.get("/api/graph")
def api_graph() -> dict[str, list[dict[str, Any]]]:
    return knowledge_graph(DEFAULT_DB_PATH)


@app.get("/api/concepts/{name}")
def api_concept(name: str) -> dict[str, Any]:
    detail = concept_detail(name, DEFAULT_DB_PATH)
    if not detail:
        raise HTTPException(status_code=404, detail="Concept not found")
    return detail


@app.get("/api/concept")
def api_concept_by_name(name: str = Query(..., max_length=MAX_QUERY_LENGTH)) -> dict[str, Any]:
    detail = concept_detail(name, DEFAULT_DB_PATH)
    if not detail:
        raise HTTPException(status_code=404, detail="Concept not found")
    return detail


@app.get("/api/learning-path")
def api_learning_path(concept: str = Query(..., max_length=MAX_QUERY_LENGTH)) -> dict[str, Any]:
    return learning_path(concept, DEFAULT_DB_PATH)


def unique_upload_path(path: Path) -> Path:
    if not path.exists():
        return path
    stem = path.stem
    suffix = path.suffix
    for index in range(1, 1000):
        candidate = path.with_name(f"{stem}_{index}{suffix}")
        if not candidate.exists():
            return candidate
    raise RuntimeError("Too many uploaded files with the same name")
