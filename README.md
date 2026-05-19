# 大学课程 Second Brain - 个人知识图谱系统

本项目是一个本地课程知识库 MVP。它可以扫描课程资料文件夹，解析 Markdown、TXT、PDF、PPTX、DOCX、DOC 和常见代码文件，生成摘要、关键词、概念关系，提供 SQLite FTS5 搜索、带来源的 AI 问答和知识图谱可视化。

## 启动

使用指定 Python 环境：

```powershell
C:\1-university\Apps\tech\anaconda\procedure\envs\myenv10\python.exe run.py
```

然后打开：

```text
http://127.0.0.1:8002
```

推荐直接编辑项目根目录的 `config.json`：

```json
{
  "database_path": "second_brain.db",
  "sample_dir": "sample_materials",
  "upload_dir": "uploaded_materials",
  "max_file_bytes": 209715200,
  "llm": {
    "mode": "api",
    "api_key": "你的 API Key",
    "base_url": "https://api.openai.com/v1",
    "model": "gpt-4o-mini",
    "temperature": 0.2,
    "max_tokens": 1200,
    "timeout": 45
  }
}
```

`config.json` 已加入 `.gitignore`，适合保存本机 API Key。`config.example.json` 是可参考的模板。

也可以用环境变量临时覆盖 `config.json`：

```powershell
$env:SECOND_BRAIN_DB="C:\tmp\second_brain.db"
$env:SECOND_BRAIN_SAMPLE_DIR="C:\path\to\sample_materials"
$env:SECOND_BRAIN_UPLOAD_DIR="C:\path\to\uploaded_materials"
$env:SECOND_BRAIN_LLM_MODE="api"
$env:SECOND_BRAIN_LLM_API_KEY="sk-..."
$env:SECOND_BRAIN_LLM_BASE_URL="https://api.openai.com/v1"
$env:SECOND_BRAIN_LLM_MODEL="gpt-4o-mini"
$env:SECOND_BRAIN_LLM_TEMPERATURE="0.2"
$env:SECOND_BRAIN_LLM_MAX_TOKENS="1200"
$env:SECOND_BRAIN_LLM_TIMEOUT="45"
$env:SECOND_BRAIN_MAX_FILE_BYTES="209715200"
```

`SECOND_BRAIN_LLM_BASE_URL` 使用 OpenAI-compatible 约定，程序会调用：

```text
{SECOND_BRAIN_LLM_BASE_URL}/chat/completions
```

如果 `SECOND_BRAIN_LLM_MODE` 未设置或设为 `mock`，AI 问答会继续使用本地 mock 模式，不需要 API Key。API 模式缺少 Key、超时或返回格式异常时，会保留来源检索结果并回退到本地回答。

## 快速演示

页面右上角点击“导入示例资料”，或在“导入扫描”页输入：

```text
sample_materials
```

导入完成后可以：

- 在资料库首页查看课程目录。
- 在导入扫描页输入本地文件夹路径，或上传单个课程资料文件。
- 在全文搜索中搜索“梯度下降”“动态规划”“最短路径”。
- 在 AI 问答中提问“梯度下降是什么意思”，回答会通过 OpenAI-compatible API 生成并带来源文件；未配置 API 时自动使用本地 mock。
- 在知识图谱页查看课程、文件、概念节点关系，支持搜索筛选、节点类型开关、拖拽平移、滚轮缩放和关联高亮。

## API

- `POST /api/import`：扫描本地文件夹。
- `POST /api/upload`：上传并索引单个文件。
- `POST /api/demo`：导入示例资料。
- `GET /api/files`：文件列表。
- `GET /api/files/{id}`：文件详情。
- `GET /api/search?q=关键词`：全文搜索。
- `POST /api/ask`：带来源问答。
- `GET /api/qa-sessions`：问答历史。
- `GET /api/graph`：知识图谱数据。
- `GET /api/concepts/{name}`：概念详情。
- `GET /api/learning-path?concept=概念`：学习路径。

## 测试

```powershell
C:\1-university\Apps\tech\anaconda\procedure\envs\myenv10\python.exe -m unittest discover -s tests
```

## 说明

`requirements.txt` 已包含 PyMuPDF、python-pptx、python-docx，用于完整解析 PDF/PPTX/DOCX。老版 `.doc` 会先使用二进制文本抽取，抽不到可读文本时再尝试用 Windows Word COM 转换为 `.docx` 后解析。提取不到可读正文的文件会标记为解析失败，不会污染搜索和问答。

默认配置文件中的单文件大小上限是 200MB，可通过 `config.json` 的 `max_file_bytes` 或 `SECOND_BRAIN_MAX_FILE_BYTES` 调整。上传文件会保留在 `uploaded_materials/`，扫描项目根目录时会跳过该目录，避免重复导入运行缓存。

更完整的验收状态见 [ACCEPTANCE.md](ACCEPTANCE.md)。
