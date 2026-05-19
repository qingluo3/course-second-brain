# 验收清单

## 已完成能力

- 文件夹导入：`POST /api/import`，前端“导入扫描”页支持本地路径。
- 单文件上传：`POST /api/upload`，前端“导入扫描”页支持上传文件。
- 文件扫描：记录路径、类型、大小、修改时间、课程、状态、错误原因。
- 内容抽取：Markdown、TXT、代码文件完整支持；PDF/PPTX/DOCX 标准依赖已列入 `requirements.txt`；老版 DOC 支持 Word COM 转换和二进制文本抽取回退；提取不到可读文本会标记失败。
- 摘要和关键词：本地规则生成，不依赖外部服务。
- 概念抽取：课程术语、算法、方法、公式，过滤代码噪声和句子碎片。
- 关系构建：课程包含文件、文件包含概念、概念相关、文件共享概念相关。
- 全文搜索：SQLite FTS5 + 中文 LIKE 回退，返回命中文件和高亮片段。
- AI 问答：支持 OpenAI-compatible `/chat/completions` API；mock 模式和 API 失败回退可用；回答正文和 JSON 都带来源。
- 问答历史：`GET /api/qa-sessions`，前端 AI 问答页显示历史。
- 知识图谱：课程、文件、概念节点；包含、相关边；前端 SVG 可视化，支持搜索筛选、节点类型开关、拖拽平移、滚轮缩放和关联高亮。
- 概念详情：相关概念、来源文件、学习路径和推荐阅读顺序。
- 数据一致性：重扫失败会清旧索引；删除源文件后增量扫描会同步移除；空文件和不可读文件不会污染搜索。
- 配置：支持项目根目录 `config.json`，可配置数据库路径、样例资料目录、上传目录、文件大小限制和 OpenAI-compatible LLM 参数；环境变量 `SECOND_BRAIN_DB`、`SECOND_BRAIN_SAMPLE_DIR`、`SECOND_BRAIN_UPLOAD_DIR`、`SECOND_BRAIN_LLM_MODE`、`SECOND_BRAIN_LLM_API_KEY`、`SECOND_BRAIN_LLM_BASE_URL`、`SECOND_BRAIN_LLM_MODEL`、`SECOND_BRAIN_LLM_TEMPERATURE`、`SECOND_BRAIN_LLM_MAX_TOKENS`、`SECOND_BRAIN_LLM_TIMEOUT` 保留最高优先级。
- 测试兼容：SQLite 连接上下文退出时会关闭文件句柄，避免 Windows / Python 3.12 临时数据库锁文件导致测试清理失败。
- 运行缓存：本地响应使用 `Cache-Control: no-store`，避免开发和验收时加载旧前端。

## 验证命令

```powershell
C:\1-university\Apps\tech\anaconda\procedure\envs\myenv10\python.exe -m unittest discover -s tests
C:\1-university\Apps\tech\anaconda\procedure\envs\myenv10\python.exe -m compileall app run.py tests
```

## 当前限制

- OpenAI-compatible API 需要用户自行配置 API Key、Base URL 和模型名；网络失败或服务返回异常时会回退到本地 mock。
- 遇到扫描版 PDF 或图片型课件时仍需要 OCR 才能提取正文；当前没有内置 OCR。
- 图谱布局是本地 SVG 布局，已支持基础交互，但不是 React Flow/Cytoscape.js 级别的复杂力导向编辑器。
- PNG/JPG 图片和 RAR/ZIP 压缩包不会直接进入文本索引；图片型资料仍需要 OCR 或先转换成可读文档。
