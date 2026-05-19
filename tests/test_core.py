from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

import app.config as config
from app.config import path_from_env
from app.analysis import extract_concepts, extract_keywords
from app.database import connect, init_db, reset_db
from app.graph_service import concept_detail, knowledge_graph, learning_path
import app.ingest as ingest
import app.llm_service as llm_service
import app.parsers as parsers
from app.ingest import scan_folder
from app import main
from app.qa import answer_question, list_qa_sessions
from app.search import get_file_detail, search_documents


class SecondBrainCoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.original_db_path = main.DEFAULT_DB_PATH
        self.original_upload_dir = main.UPLOAD_DIR
        self.original_parse_file = ingest.parse_file
        self.original_import_file = ingest.import_file
        self.original_post_chat_completion = llm_service.post_chat_completion
        self.original_parse_doc_with_word = parsers._parse_doc_with_word
        self.original_config_path = config.CONFIG_PATH
        self.original_max_file_bytes = os.environ.get("SECOND_BRAIN_MAX_FILE_BYTES")
        self.original_llm_env = {
            key: os.environ.get(key)
            for key in (
                "SECOND_BRAIN_LLM_MODE",
                "SECOND_BRAIN_LLM_API_KEY",
                "SECOND_BRAIN_LLM_BASE_URL",
                "SECOND_BRAIN_LLM_MODEL",
                "SECOND_BRAIN_LLM_TEMPERATURE",
                "SECOND_BRAIN_LLM_MAX_TOKENS",
                "SECOND_BRAIN_LLM_TIMEOUT",
            )
        }
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "course"
        self.root.mkdir()
        (self.root / "lesson.md").write_text(
            "# 梯度下降\n梯度下降是一种优化算法，用于最小化损失函数。线性回归常使用均方误差和梯度下降训练参数。",
            encoding="utf-8",
        )
        (self.root / "notes.txt").write_text(
            "动态规划包含状态定义、状态转移方程和边界条件，适合重叠子问题。",
            encoding="utf-8",
        )
        self.db_path = Path(self.tmp.name) / "test.db"
        init_db(self.db_path)

    def tearDown(self) -> None:
        main.DEFAULT_DB_PATH = self.original_db_path
        main.UPLOAD_DIR = self.original_upload_dir
        ingest.parse_file = self.original_parse_file
        ingest.import_file = self.original_import_file
        llm_service.post_chat_completion = self.original_post_chat_completion
        parsers._parse_doc_with_word = self.original_parse_doc_with_word
        config.CONFIG_PATH = self.original_config_path
        if self.original_max_file_bytes is None:
            os.environ.pop("SECOND_BRAIN_MAX_FILE_BYTES", None)
        else:
            os.environ["SECOND_BRAIN_MAX_FILE_BYTES"] = self.original_max_file_bytes
        for key, value in self.original_llm_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.tmp.cleanup()

    def test_scan_extracts_documents_and_concepts(self) -> None:
        stats = scan_folder(self.root, self.db_path)
        self.assertEqual(stats["imported"], 2)
        with connect(self.db_path) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0], 2)
            concept_count = conn.execute("SELECT COUNT(*) FROM concepts").fetchone()[0]
        self.assertGreater(concept_count, 0)

    def test_search_returns_source_file(self) -> None:
        scan_folder(self.root, self.db_path)
        hits = search_documents("梯度下降", self.db_path)
        self.assertTrue(hits)
        self.assertEqual(hits[0]["name"], "lesson.md")
        self.assertIn("<mark>", hits[0]["snippet"])

    def test_search_like_fallback_treats_wildcards_as_literal_text(self) -> None:
        (self.root / "wildcards.txt").write_text(
            "abcxdef appears as plain text and should not match an underscore wildcard query.",
            encoding="utf-8",
        )
        scan_folder(self.root, self.db_path)
        self.assertTrue(search_documents("abcxdef", self.db_path))
        self.assertFalse(search_documents("abc_def", self.db_path))

    def test_qa_answer_has_sources(self) -> None:
        scan_folder(self.root, self.db_path)
        answer = answer_question("梯度下降是什么意思", self.db_path)
        self.assertTrue(answer["sources"])
        self.assertIn("lesson.md", answer["sources"][0]["file"])
        self.assertIn("根据资料库", answer["answer"])
        self.assertIn("lesson.md", answer["answer"])
        sessions = list_qa_sessions(self.db_path)
        self.assertEqual(sessions[0]["question"], "梯度下降是什么意思")
        self.assertTrue(sessions[0]["sources"])

    def test_qa_api_mode_uses_openai_compatible_payload(self) -> None:
        scan_folder(self.root, self.db_path)
        captured = {}

        def fake_post(payload, api_key, base_url, timeout):
            captured["payload"] = payload
            captured["api_key"] = api_key
            captured["base_url"] = base_url
            captured["timeout"] = timeout
            return {"choices": [{"message": {"content": "梯度下降用于最小化损失函数 [1]。"}}]}

        llm_service.post_chat_completion = fake_post
        os.environ["SECOND_BRAIN_LLM_MODE"] = "api"
        os.environ["SECOND_BRAIN_LLM_API_KEY"] = "test-key"
        os.environ["SECOND_BRAIN_LLM_BASE_URL"] = "https://example.test/v1"
        os.environ["SECOND_BRAIN_LLM_MODEL"] = "compatible-model"

        answer = answer_question("梯度下降是什么意思", self.db_path)

        self.assertEqual(answer["answer"], "梯度下降用于最小化损失函数 [1]。")
        self.assertEqual(captured["api_key"], "test-key")
        self.assertEqual(captured["base_url"], "https://example.test/v1")
        self.assertEqual(captured["payload"]["model"], "compatible-model")
        self.assertIn("来源片段", captured["payload"]["messages"][1]["content"])
        self.assertIn("lesson.md", captured["payload"]["messages"][1]["content"])

    def test_qa_api_mode_falls_back_when_key_missing(self) -> None:
        scan_folder(self.root, self.db_path)
        os.environ["SECOND_BRAIN_LLM_MODE"] = "api"
        os.environ.pop("SECOND_BRAIN_LLM_API_KEY", None)

        answer = answer_question("梯度下降是什么意思", self.db_path)

        self.assertIn("根据资料库", answer["answer"])
        self.assertIn("API 调用失败", answer["answer"])

    def test_qa_api_mode_reads_config_json(self) -> None:
        scan_folder(self.root, self.db_path)
        config_path = Path(self.tmp.name) / "config.json"
        config_path.write_text(
            """
            {
              "llm": {
                "mode": "api",
                "api_key": "json-key",
                "base_url": "https://json.example/v1",
                "model": "json-model",
                "temperature": 0.1,
                "max_tokens": 321,
                "timeout": 12
              }
            }
            """,
            encoding="utf-8",
        )
        config.CONFIG_PATH = config_path
        captured = {}

        def fake_post(payload, api_key, base_url, timeout):
            captured["payload"] = payload
            captured["api_key"] = api_key
            captured["base_url"] = base_url
            captured["timeout"] = timeout
            return {"choices": [{"message": {"content": "来自 JSON 配置的回答 [1]。"}}]}

        llm_service.post_chat_completion = fake_post
        for key in self.original_llm_env:
            os.environ.pop(key, None)

        answer = answer_question("梯度下降是什么意思", self.db_path)

        self.assertEqual(answer["answer"], "来自 JSON 配置的回答 [1]。")
        self.assertEqual(captured["api_key"], "json-key")
        self.assertEqual(captured["base_url"], "https://json.example/v1")
        self.assertEqual(captured["payload"]["model"], "json-model")
        self.assertEqual(captured["payload"]["max_tokens"], 321)
        self.assertEqual(captured["timeout"], 12)

    def test_environment_overrides_config_json(self) -> None:
        config_path = Path(self.tmp.name) / "config.json"
        config_path.write_text('{"max_file_bytes": 123}', encoding="utf-8")
        config.CONFIG_PATH = config_path
        os.environ["SECOND_BRAIN_MAX_FILE_BYTES"] = "456"
        self.assertEqual(config.max_file_bytes(), 456)

    def test_graph_contains_file_and_concept_nodes(self) -> None:
        scan_folder(self.root, self.db_path)
        graph = knowledge_graph(self.db_path)
        types = {node["type"] for node in graph["nodes"]}
        self.assertIn("file", types)
        self.assertIn("concept", types)
        self.assertTrue(graph["edges"])

    def test_file_relations_are_built_from_shared_concepts(self) -> None:
        (self.root / "more_gradient.md").write_text(
            "# 梯度下降复习\n梯度下降用于优化损失函数，线性回归也会使用均方误差。",
            encoding="utf-8",
        )
        scan_folder(self.root, self.db_path)
        graph = knowledge_graph(self.db_path)
        self.assertTrue(any(edge["type"] == "related" and edge["source"].startswith("file:") and edge["target"].startswith("file:") for edge in graph["edges"]))
        hits = search_documents("梯度下降", self.db_path)
        detail = get_file_detail(hits[0]["file_id"], self.db_path)
        self.assertTrue(detail["related_files"])

    def test_reimport_does_not_accumulate_relations(self) -> None:
        scan_folder(self.root, self.db_path, clear_existing=False)
        with connect(self.db_path) as conn:
            first_count = conn.execute("SELECT COUNT(*) FROM relations").fetchone()[0]
        scan_folder(self.root, self.db_path, clear_existing=False)
        with connect(self.db_path) as conn:
            second_count = conn.execute("SELECT COUNT(*) FROM relations").fetchone()[0]
        self.assertEqual(first_count, second_count)

    def test_reimport_removes_stale_concepts(self) -> None:
        lesson = self.root / "lesson.md"
        scan_folder(self.root, self.db_path, clear_existing=False)
        lesson.write_text("# 新内容\n队列用于广度优先搜索。", encoding="utf-8")
        scan_folder(self.root, self.db_path, clear_existing=False)
        with connect(self.db_path) as conn:
            stale = conn.execute("SELECT COUNT(*) FROM concepts WHERE name = '梯度下降'").fetchone()[0]
            current = conn.execute("SELECT COUNT(*) FROM concepts WHERE name = '广度优先搜索'").fetchone()[0]
        self.assertEqual(stale, 0)
        self.assertEqual(current, 1)

    def test_incremental_scan_removes_deleted_files(self) -> None:
        scan_folder(self.root, self.db_path, clear_existing=False)
        (self.root / "lesson.md").unlink()
        stats = scan_folder(self.root, self.db_path, clear_existing=False)
        self.assertEqual(stats["removed"], 1)
        self.assertFalse(search_documents("梯度下降", self.db_path))
        with connect(self.db_path) as conn:
            names = {row["name"] for row in conn.execute("SELECT name FROM files").fetchall()}
        self.assertNotIn("lesson.md", names)

    def test_failed_reimport_removes_stale_search_index(self) -> None:
        lesson = self.root / "lesson.md"
        scan_folder(self.root, self.db_path, clear_existing=False)

        def broken_parser(path):
            if Path(path).name == "lesson.md":
                raise RuntimeError("forced parser failure")
            return self.original_parse_file(path)

        ingest.parse_file = broken_parser
        stats = scan_folder(self.root, self.db_path, clear_existing=False)
        self.assertEqual(stats["failed"], 1)
        self.assertFalse(search_documents("梯度下降", self.db_path))
        with connect(self.db_path) as conn:
            row = conn.execute("SELECT status, error FROM files WHERE path = ?", (str(lesson.resolve()),)).fetchone()
            doc_count = conn.execute(
                """
                SELECT COUNT(*)
                FROM documents d
                JOIN files f ON f.id = d.file_id
                WHERE f.path = ?
                """,
                (str(lesson.resolve()),),
            ).fetchone()[0]
        self.assertEqual(row["status"], "failed")
        self.assertIn("forced parser failure", row["error"])
        self.assertEqual(doc_count, 0)

    def test_scan_records_file_that_disappears_during_import(self) -> None:
        disappearing = self.root / "disappearing.md"
        disappearing.write_text("# 临时文件\n这个文件会在扫描过程中被删除。", encoding="utf-8")

        def disappearing_import(path, root, db_path):
            if Path(path).name == "disappearing.md":
                Path(path).unlink()
                raise FileNotFoundError(path)
            return self.original_import_file(path, root, db_path)

        ingest.import_file = disappearing_import
        stats = scan_folder(self.root, self.db_path)
        self.assertEqual(stats["imported"], 2)
        self.assertEqual(stats["failed"], 1)
        with connect(self.db_path) as conn:
            row = conn.execute("SELECT status, size, error FROM files WHERE name = 'disappearing.md'").fetchone()
        self.assertEqual(row["status"], "failed")
        self.assertEqual(row["size"], 0)
        self.assertIn("disappearing.md", row["error"])

    def test_concept_extraction_filters_code_noise(self) -> None:
        text = """
        def fibonacci(n: int) -> int:
            dp = [0, 1]
            return dp[n]
        动态规划适合具有最优子结构和重叠子问题的算法题。
        状态定义、状态转移方程和边界条件是动态规划的三个核心步骤。
        y = step_data(tf(num, den))
        dtype=float) / gain
        s = -z and normalize DC gain to keep final value comparable
        G(s)=K/(s+1)
        INCLUDEPICTURE http jpkc gdut zdkz wlkc
        INCLUDEPICTURE http jpkc gdut zdkz wlkc
        """
        concepts = {item["name"] for item in extract_concepts(text, extract_keywords(text))}
        self.assertIn("动态规划", concepts)
        self.assertIn("G(s)=K/(s+1)", concepts)
        self.assertNotIn("return", concepts)
        self.assertNotIn("dp = [0", concepts)
        self.assertNotIn("y = step_data(tf(num", concepts)
        self.assertNotIn("dtype=float) / gain", concepts)
        self.assertNotIn("s = -z and normalize DC gain to keep final value comparable", concepts)
        self.assertNotIn("INCLUDEPICTURE", concepts)
        self.assertNotIn("http", concepts)
        self.assertNotIn("jpkc", concepts)
        self.assertNotIn("和边界条件是动态规划", concepts)
        self.assertNotIn("它使用队列", concepts)
        self.assertNotIn("可以使用梯度下降算法", concepts)

    def test_learning_path_returns_reading_order(self) -> None:
        scan_folder(self.root, self.db_path)
        path = learning_path("梯度下降", self.db_path)
        self.assertEqual(path["concept"], "梯度下降")
        self.assertTrue(path["reading_order"])
        self.assertIn("lesson.md", path["reading_order"][0]["name"])

    def test_concept_detail_treats_like_wildcards_as_literal_text(self) -> None:
        scan_folder(self.root, self.db_path)
        self.assertIsNone(concept_detail("%", self.db_path))
        self.assertIsNone(concept_detail("_", self.db_path))

    def test_concept_api_handles_formula_with_slash(self) -> None:
        (self.root / "formula.md").write_text("控制系统公式：G(s)=K/(s+1)。", encoding="utf-8")
        main.DEFAULT_DB_PATH = self.db_path
        scan_folder(self.root, self.db_path)
        with TestClient(main.app) as client:
            response = client.get("/api/concept", params={"name": "G(s)=K/(s+1)"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["concept"]["kind"], "formula")

    def test_upload_api_indexes_single_file(self) -> None:
        main.DEFAULT_DB_PATH = self.db_path
        main.UPLOAD_DIR = Path(self.tmp.name) / "uploaded"
        with TestClient(main.app) as client:
            response = client.post(
                "/api/upload",
                files={"file": ("upload_note.md", b"# \xe9\x98\x9f\xe5\x88\x97\n\xe9\x98\x9f\xe5\x88\x97\xe7\x94\xa8\xe4\xba\x8e\xe5\xb9\xbf\xe5\xba\xa6\xe4\xbc\x98\xe5\x85\x88\xe6\x90\x9c\xe7\xb4\xa2\xe3\x80\x82", "text/markdown")},
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["imported"], 1)
        hits = search_documents("广度优先搜索", self.db_path)
        self.assertTrue(hits)
        self.assertEqual(hits[0]["name"], "upload_note.md")

    def test_upload_api_rejects_unsupported_file(self) -> None:
        main.DEFAULT_DB_PATH = self.db_path
        main.UPLOAD_DIR = Path(self.tmp.name) / "uploaded"
        with TestClient(main.app) as client:
            response = client.post("/api/upload", files={"file": ("bad.exe", b"bad", "application/octet-stream")})
        self.assertEqual(response.status_code, 400)

    def test_upload_unreadable_supported_file_returns_failed_result(self) -> None:
        main.DEFAULT_DB_PATH = self.db_path
        main.UPLOAD_DIR = Path(self.tmp.name) / "uploaded"
        with TestClient(main.app) as client:
            response = client.post("/api/upload", files={"file": ("empty.md", b"   \n", "text/markdown")})
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["imported"], 0)
        self.assertEqual(payload["failed"], 1)
        self.assertIn("Could not extract readable text", payload["error"])
        self.assertFalse(search_documents("empty", self.db_path))

    def test_scan_counts_skipped_unsupported_files(self) -> None:
        (self.root / "archive.tmp").write_text("not a supported course material", encoding="utf-8")
        stats = scan_folder(self.root, self.db_path)
        self.assertEqual(stats["found"], 2)
        self.assertEqual(stats["skipped"], 1)

    def test_legacy_doc_text_fallback_is_indexed(self) -> None:
        legacy_doc = self.root / "legacy.doc"
        legacy_doc.write_bytes("自动控制原理 稳定性分析 根轨迹 频率响应 校正设计".encode("utf-16-le"))
        parsers._parse_doc_with_word = lambda path: ""
        stats = scan_folder(self.root, self.db_path)
        self.assertEqual(stats["imported"], 3)
        hits = search_documents("根轨迹", self.db_path)
        self.assertTrue(hits)
        self.assertEqual(hits[0]["name"], "legacy.doc")

    def test_legacy_doc_prefers_word_conversion_over_binary_fallback(self) -> None:
        legacy_doc = self.root / "converted.doc"
        legacy_doc.write_bytes("鹼邁剉鶺N憳祂蚐f哊鹼邁剉3z歔".encode("utf-16-le"))
        parsers._parse_doc_with_word = lambda path: "自动控制原理 传递函数 稳定性分析"

        stats = scan_folder(self.root, self.db_path)

        self.assertEqual(stats["imported"], 3)
        self.assertTrue(search_documents("传递函数", self.db_path))
        self.assertFalse(search_documents("鹼邁", self.db_path))

    def test_legacy_doc_rejects_mojibake_binary_fallback(self) -> None:
        legacy_doc = self.root / "mojibake.doc"
        legacy_doc.write_bytes("鹼邁剉鶺N憳祂蚐f哊鹼邁剉3z歔 頃痵yr乢筫z剉yr乢9h".encode("utf-16-le"))
        parsers._parse_doc_with_word = lambda path: ""

        stats = scan_folder(self.root, self.db_path)

        self.assertEqual(stats["imported"], 2)
        self.assertEqual(stats["failed"], 1)
        self.assertFalse(search_documents("鹼邁", self.db_path))
        with connect(self.db_path) as conn:
            row = conn.execute("SELECT status, error FROM files WHERE name = 'mojibake.doc'").fetchone()
        self.assertEqual(row["status"], "failed")
        self.assertIn("Could not extract readable text", row["error"])

    def test_scan_records_oversized_supported_file_as_failed(self) -> None:
        os.environ["SECOND_BRAIN_MAX_FILE_BYTES"] = "300"
        oversized = self.root / "oversized.md"
        oversized.write_text("# 超大文件\n" + "梯度下降" * 100, encoding="utf-8")
        stats = scan_folder(self.root, self.db_path)
        self.assertEqual(stats["failed"], 1)
        with connect(self.db_path) as conn:
            row = conn.execute("SELECT status, error FROM files WHERE name = 'oversized.md'").fetchone()
        self.assertEqual(row["status"], "failed")
        self.assertIn("File exceeds size limit", row["error"])

    def test_scan_candidates_are_sorted_for_stable_import_order(self) -> None:
        (self.root / "zeta.md").write_text("# Zeta\n动态规划用于算法设计。", encoding="utf-8")
        (self.root / "alpha.md").write_text("# Alpha\n队列用于广度优先搜索。", encoding="utf-8")
        files, _ = ingest.collect_scan_candidates(self.root)
        names = [path.name for path in files]
        self.assertEqual(names, sorted(names, key=str.lower))

    def test_unreadable_pdf_is_failed_not_indexed(self) -> None:
        bad_pdf = self.root / "broken.pdf"
        bad_pdf.write_bytes(b"%PDF-1.4\nnot enough extractable text\n%%EOF")
        stats = scan_folder(self.root, self.db_path)
        self.assertEqual(stats["failed"], 1)
        self.assertFalse(search_documents("extractable", self.db_path))
        with connect(self.db_path) as conn:
            row = conn.execute("SELECT status, error FROM files WHERE name = 'broken.pdf'").fetchone()
            document_count = conn.execute(
                """
                SELECT COUNT(*)
                FROM documents d
                JOIN files f ON f.id = d.file_id
                WHERE f.name = 'broken.pdf'
                """
            ).fetchone()[0]
        self.assertEqual(row["status"], "failed")
        self.assertIn("Could not extract readable text", row["error"])
        self.assertEqual(document_count, 0)

    def test_empty_text_file_is_failed_not_indexed(self) -> None:
        empty = self.root / "empty.txt"
        empty.write_text("   \n", encoding="utf-8")
        stats = scan_folder(self.root, self.db_path)
        self.assertEqual(stats["failed"], 1)
        with connect(self.db_path) as conn:
            row = conn.execute("SELECT status, error FROM files WHERE name = 'empty.txt'").fetchone()
        self.assertEqual(row["status"], "failed")
        self.assertIn("Could not extract readable text", row["error"])

    def test_upload_clear_existing_only_indexes_current_upload(self) -> None:
        main.DEFAULT_DB_PATH = self.db_path
        main.UPLOAD_DIR = Path(self.tmp.name) / "uploaded"
        with TestClient(main.app) as client:
            first = client.post(
                "/api/upload",
                files={"file": ("first.md", "# 梯度下降\n梯度下降用于优化损失函数。".encode("utf-8"), "text/markdown")},
            )
            second = client.post(
                "/api/upload?clear_existing=true",
                files={"file": ("second.md", "# 动态规划\n动态规划包含状态转移方程。".encode("utf-8"), "text/markdown")},
            )
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        with connect(self.db_path) as conn:
            names = {row["name"] for row in conn.execute("SELECT name FROM files").fetchall()}
        self.assertEqual(names, {"second.md"})
        self.assertFalse(search_documents("梯度下降", self.db_path))
        self.assertTrue(search_documents("动态规划", self.db_path))

    def test_upload_rejects_oversized_file_without_indexing(self) -> None:
        os.environ["SECOND_BRAIN_MAX_FILE_BYTES"] = "64"
        main.DEFAULT_DB_PATH = self.db_path
        main.UPLOAD_DIR = Path(self.tmp.name) / "uploaded"
        with TestClient(main.app) as client:
            response = client.post(
                "/api/upload",
                files={"file": ("large.md", ("# Large\n" + "梯度下降" * 100).encode("utf-8"), "text/markdown")},
            )
        self.assertEqual(response.status_code, 413)
        with connect(self.db_path) as conn:
            count = conn.execute("SELECT COUNT(*) FROM files WHERE name = 'large.md'").fetchone()[0]
        self.assertEqual(count, 0)

    def test_import_api_rejects_blank_path(self) -> None:
        main.DEFAULT_DB_PATH = self.db_path
        with TestClient(main.app) as client:
            response = client.post("/api/import", json={"path": "   "})
        self.assertEqual(response.status_code, 400)

    def test_import_api_rejects_extreme_path_length(self) -> None:
        main.DEFAULT_DB_PATH = self.db_path
        with TestClient(main.app) as client:
            response = client.post("/api/import", json={"path": "x" * 5000})
        self.assertEqual(response.status_code, 400)

    def test_search_api_rejects_extreme_limit(self) -> None:
        main.DEFAULT_DB_PATH = self.db_path
        with TestClient(main.app) as client:
            response = client.get("/api/search?q=梯度下降&limit=5000")
        self.assertEqual(response.status_code, 422)

    def test_search_api_rejects_extreme_query_length(self) -> None:
        main.DEFAULT_DB_PATH = self.db_path
        with TestClient(main.app) as client:
            response = client.get("/api/search", params={"q": "梯" * 2500})
        self.assertEqual(response.status_code, 422)

    def test_ask_api_rejects_extreme_question_length(self) -> None:
        main.DEFAULT_DB_PATH = self.db_path
        with TestClient(main.app) as client:
            response = client.post("/api/ask", json={"question": "梯" * 2500})
        self.assertEqual(response.status_code, 400)

    def test_reset_db_resets_autoincrement_ids(self) -> None:
        scan_folder(self.root, self.db_path)
        reset_db(self.db_path)
        scan_folder(self.root, self.db_path)
        with connect(self.db_path) as conn:
            first_id = conn.execute("SELECT MIN(id) FROM files").fetchone()[0]
        self.assertEqual(first_id, 1)

    def test_sqlite_connection_uses_local_app_pragmas(self) -> None:
        with connect(self.db_path) as conn:
            self.assertEqual(conn.execute("PRAGMA foreign_keys").fetchone()[0], 1)
            self.assertEqual(conn.execute("PRAGMA busy_timeout").fetchone()[0], 30000)
            self.assertEqual(conn.execute("PRAGMA journal_mode").fetchone()[0].lower(), "wal")

    def test_memory_database_path_remains_in_memory(self) -> None:
        with connect(":memory:") as conn:
            conn.execute("CREATE TABLE marker(value TEXT)")
            conn.execute("INSERT INTO marker(value) VALUES ('ok')")
            self.assertEqual(conn.execute("SELECT value FROM marker").fetchone()[0], "ok")

    def test_http_responses_are_no_store(self) -> None:
        main.DEFAULT_DB_PATH = self.db_path
        with TestClient(main.app) as client:
            response = client.get("/")
            static_response = client.get("/static/app.js")
        self.assertEqual(response.headers.get("cache-control"), "no-store")
        self.assertEqual(static_response.headers.get("cache-control"), "no-store")

    def test_path_from_env_uses_default_when_unset(self) -> None:
        self.assertEqual(path_from_env("SECOND_BRAIN_TEST_MISSING", Path("fallback")), Path("fallback"))

    def test_qa_sessions_api_returns_history(self) -> None:
        main.DEFAULT_DB_PATH = self.db_path
        scan_folder(self.root, self.db_path)
        answer_question("梯度下降是什么意思", self.db_path)
        with TestClient(main.app) as client:
            response = client.get("/api/qa-sessions")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()[0]["question"], "梯度下降是什么意思")


if __name__ == "__main__":
    unittest.main()
