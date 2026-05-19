const view = document.querySelector("#view");
const pageTitle = document.querySelector("#pageTitle");
const miniStats = document.querySelector("#miniStats");
const demoButton = document.querySelector("#demoButton");
const graphView = {
  zoom: 1,
  panX: 0,
  panY: 0,
  query: "",
  conceptLimit: 5,
  expandedFiles: new Set(),
  show: { course: true, file: true, concept: true },
};

const routes = {
  "/": renderDashboard,
  "/import": renderImport,
  "/search": renderSearch,
  "/ask": renderAsk,
  "/graph": renderGraph,
};

window.addEventListener("hashchange", route);
demoButton.addEventListener("click", async () => {
  demoButton.disabled = true;
  demoButton.textContent = "导入中...";
  try {
    const result = await api("/api/demo", { method: "POST" });
    toast(`示例资料导入完成：${result.imported} 个文件`);
    await renderDashboard();
  } finally {
    demoButton.disabled = false;
    demoButton.textContent = "导入示例资料";
  }
});

route();

async function route() {
  const hash = location.hash.replace(/^#/, "") || "/";
  document.querySelectorAll(".nav a").forEach((link) => {
    link.classList.toggle("active", link.dataset.route === hash);
  });
  await refreshMiniStats();
  try {
    if (hash.startsWith("/files/")) return await renderFile(hash.split("/").pop());
    if (hash.startsWith("/concepts/")) return await renderConcept(decodeURIComponent(hash.slice("/concepts/".length)));
    const renderer = routes[hash] || renderDashboard;
    await renderer();
  } catch (error) {
    renderError(error);
  }
}

async function renderDashboard() {
  title("资料库首页");
  mountTemplate("dashboardTemplate");
  const [stats, files] = await Promise.all([api("/api/stats"), api("/api/files")]);
  document.querySelector("#metrics").innerHTML = [
    metric("课程", stats.courses),
    metric("文件", stats.files),
    metric("切片", stats.chunks),
    metric("概念", stats.concepts),
    metric("关系", stats.relations),
    metric("文档", stats.documents),
  ].join("");
  const groups = groupBy(files, "course");
  const courseList = document.querySelector("#courseList");
  if (!files.length) {
    courseList.innerHTML = `<div class="empty">还没有资料。点击右上角导入示例资料，或进入导入扫描页添加本地课程文件夹。</div>`;
    return;
  }
  courseList.innerHTML = Object.entries(groups)
    .map(([course, items]) => `
      <section class="course-block">
        <h2>${escapeHtml(course)}</h2>
        <div class="file-grid">
          ${items.map(fileCard).join("")}
        </div>
      </section>
    `)
    .join("");
}

function renderImport() {
  title("文件扫描 / 导入");
  mountTemplate("importTemplate");
  const input = document.querySelector("#folderPath");
  const result = document.querySelector("#importResult");
  document.querySelector("#samplePathButton").addEventListener("click", () => {
    input.value = "sample_materials";
    input.focus();
  });
  document.querySelector("#importForm").addEventListener("submit", async (event) => {
    event.preventDefault();
    const path = input.value.trim();
    if (!path) {
      result.innerHTML = `<span class="muted">请输入文件夹路径。</span>`;
      return;
    }
    result.textContent = "正在扫描和建立索引...";
    try {
      const payload = { path, clear_existing: document.querySelector("#clearExisting").checked };
      const data = await api("/api/import", { method: "POST", body: JSON.stringify(payload) });
      result.innerHTML = `
        <strong>扫描完成</strong>
        <p>根目录：${escapeHtml(data.root)}</p>
        <p>发现 ${data.found} 个支持文件，成功导入 ${data.imported} 个，失败 ${data.failed} 个，跳过 ${data.skipped} 个不支持文件。</p>
      `;
      await refreshMiniStats();
    } catch (error) {
      result.innerHTML = `<strong>扫描失败</strong><p>${escapeHtml(error.message)}</p>`;
    }
  });
  document.querySelector("#uploadForm").addEventListener("submit", async (event) => {
    event.preventDefault();
    const fileInput = document.querySelector("#fileUpload");
    const file = fileInput.files[0];
    if (!file) {
      result.innerHTML = `<span class="muted">请选择要上传的课程资料文件。</span>`;
      return;
    }
    result.textContent = "正在上传并建立索引...";
    const form = new FormData();
    form.append("file", file);
    const clear = document.querySelector("#uploadClearExisting").checked;
    try {
      const data = await api(`/api/upload?clear_existing=${clear}`, { method: "POST", body: form, headers: {} });
      const failed = Number(data.failed || 0) > 0;
      result.innerHTML = `
        <strong>${failed ? "上传完成，但解析失败" : "上传完成"}</strong>
        <p>文件：${escapeHtml(file.name)}</p>
        <p>成功导入 ${data.imported} 个，失败 ${data.failed} 个。</p>
        ${failed && data.error ? `<p>${escapeHtml(data.error)}</p>` : ""}
      `;
      fileInput.value = "";
      await refreshMiniStats();
    } catch (error) {
      result.innerHTML = `<strong>上传失败</strong><p>${escapeHtml(error.message)}</p>`;
    }
  });
}

function renderSearch() {
  title("全文搜索");
  mountTemplate("searchTemplate");
  const input = document.querySelector("#searchInput");
  const results = document.querySelector("#searchResults");
  document.querySelector("#searchForm").addEventListener("submit", async (event) => {
    event.preventDefault();
    const q = input.value.trim();
    if (!q) return;
    results.innerHTML = `<div class="empty">搜索中...</div>`;
    const hits = await api(`/api/search?q=${encodeURIComponent(q)}`);
    results.innerHTML = hits.length
      ? hits.map(searchCard).join("")
      : `<div class="empty">没有找到匹配结果。</div>`;
  });
}

function renderAsk() {
  title("AI 问答");
  mountTemplate("askTemplate");
  const panel = document.querySelector("#answerPanel");
  refreshQaHistory();
  document.querySelector("#askForm").addEventListener("submit", async (event) => {
    event.preventDefault();
    const question = document.querySelector("#questionInput").value.trim();
    if (!question) return;
    panel.textContent = "正在检索资料并生成带来源回答...";
    try {
      const data = await api("/api/ask", { method: "POST", body: JSON.stringify({ question }) });
      panel.innerHTML = `
        <div>${escapeHtml(data.answer)}</div>
        <div class="source-list">
          ${data.sources.map((source) => `<a class="text-link" href="#/files/${source.file_id}">[${source.index}] ${escapeHtml(source.file)} - ${escapeHtml(source.course)}</a>`).join("")}
        </div>
      `;
      queueMathTypeset(panel);
      await refreshQaHistory();
    } catch (error) {
      panel.textContent = error.message;
    }
  });
}

async function renderGraph() {
  title("知识图谱");
  mountTemplate("graphTemplate");
  const graph = await api("/api/graph");
  bindGraphControls(graph);
  drawGraph(graph);
}

async function renderFile(fileId) {
  title("文件详情");
  mountTemplate("fileTemplate");
  const detail = document.querySelector("#fileDetail");
  const file = await api(`/api/files/${fileId}`);
  const failed = file.status === "failed";
  detail.innerHTML = `
    <p class="eyebrow">${escapeHtml(file.course)} · ${escapeHtml(file.extension)} · ${formatBytes(file.size)} · ${failed ? "解析失败" : "已索引"}</p>
    <h2>${escapeHtml(file.title || file.name)}</h2>
    <p>${failed ? escapeHtml(file.error || "该文件未能完成解析。") : escapeHtml(file.summary || "")}</p>
    <div class="tags">${(file.concepts || []).map((concept) => conceptTag(concept)).join("")}</div>
    <h3>文件路径</h3>
    <p class="muted">${escapeHtml(file.path)}</p>
    ${file.related_files && file.related_files.length ? `<h3>相关文件</h3><div class="tags">${file.related_files.map((item) => `<a class="tag" href="#/files/${item.id}">${escapeHtml(item.name)}</a>`).join("")}</div>` : ""}
    ${failed ? "" : `<h3>正文预览</h3><pre>${escapeHtml((file.body || "").slice(0, 5000))}</pre>`}
  `;
  queueMathTypeset(detail);
}

async function renderConcept(name) {
  title("概念详情");
  mountTemplate("conceptTemplate");
  const detail = document.querySelector("#conceptDetail");
  const [data, path] = await Promise.all([
    api(`/api/concept?name=${encodeURIComponent(name)}`),
    api(`/api/learning-path?concept=${encodeURIComponent(name)}`),
  ]);
  detail.innerHTML = `
    <p class="eyebrow">${escapeHtml(data.concept.kind)}</p>
    <h2>${conceptLabelHtml(data.concept)}</h2>
    <p>${escapeHtml(data.concept.description)}</p>
    <h3>前置 / 相邻概念</h3>
    <div class="tags">${path.prerequisites.map((item) => conceptTag(item)).join("") || "<span class='muted'>暂无</span>"}</div>
    <h3>推荐阅读顺序</h3>
    <div class="results-list">${path.reading_order.map(readingCard).join("") || "<div class='empty'>暂无来源文件</div>"}</div>
    <h3>相关概念</h3>
    <div class="tags">${data.related.map((item) => conceptTag(item)).join("") || "<span class='muted'>暂无</span>"}</div>
  `;
  queueMathTypeset(detail);
}

function drawGraph(graph) {
  const svg = document.querySelector("#graphCanvas");
  const status = document.querySelector("#graphStatus");
  svg.innerHTML = "";
  if (!graph.nodes.length) {
    svg.innerHTML = `<text x="550" y="330" text-anchor="middle" fill="#6a6f71">还没有图谱数据，请先导入资料。</text>`;
    return;
  }
  const model = buildVisibleGraph(graph);
  const nodes = model.nodes;
  if (!nodes.length) {
    svg.innerHTML = `<text x="550" y="330" text-anchor="middle" fill="#6a6f71">没有匹配的节点。</text>`;
    if (status) status.textContent = "没有匹配节点。";
    return;
  }
  const edges = model.edges;
  const height = layoutVisibleGraph(nodes, edges);
  svg.setAttribute("viewBox", `0 0 1200 ${height}`);
  svg.style.height = `${height}px`;
  if (status) {
    status.textContent = `当前显示 ${nodes.length} 个节点、${edges.length} 条关系。展开文件：${graphView.expandedFiles.size || 0} 个。`;
  }
  const nodeMap = Object.fromEntries(nodes.map((node) => [node.id, node]));

  const viewport = el("g", { class: "graph-viewport" });
  const edgeLayer = el("g", { class: "edge-layer" });
  edges.forEach((edge) => {
    const source = nodeMap[edge.source];
    const target = nodeMap[edge.target];
    if (!source || !target) return;
    const line = el("line", {
      x1: source.x,
      y1: source.y,
      x2: target.x,
      y2: target.y,
      class: "edge",
      "data-source": edge.source,
      "data-target": edge.target,
      "stroke-width": Math.max(0.7, Math.min(3, edge.weight || 1)),
    });
    edgeLayer.appendChild(line);
  });
  viewport.appendChild(edgeLayer);

  nodes.forEach((node) => {
    const group = el("g", {
      class: `node node-${node.type}${graphView.expandedFiles.has(node.id) ? " expanded" : ""}`,
      "data-node-id": node.id,
      "data-node-type": node.type,
    });
    const fill = node.type === "course" ? "#d9b26f" : node.type === "file" ? "#7aa195" : node.kind === "formula" ? "#e7ecf5" : "#f3f0e7";
    const radius = node.type === "course" ? 22 : node.type === "file" ? 16 : 11;
    group.appendChild(el("circle", { cx: node.x, cy: node.y, r: radius, fill }));
    group.appendChild(el("text", { x: node.x + radius + 7, y: node.y + 4, fill: "#1e2528" }, graphNodeLabel(node)));
    group.appendChild(el("title", {}, `${node.type}: ${node.label}${node.type === "file" ? "\n点击展开/收起概念，双击打开详情" : ""}`));
    group.addEventListener("mouseenter", () => highlightGraphNode(svg, node.id));
    group.addEventListener("mouseleave", () => clearGraphHighlight(svg));
    if (node.type === "concept") {
      group.addEventListener("click", () => {
        location.hash = `#/concepts/${encodeURIComponent(node.label)}`;
      });
    } else if (node.type === "file") {
      group.addEventListener("click", (event) => {
        event.preventDefault();
        toggleGraphFile(node.id, graph);
      });
      group.addEventListener("dblclick", () => {
        location.hash = `#/files/${node.id.replace("file:", "")}`;
      });
    }
    viewport.appendChild(group);
  });
  svg.appendChild(viewport);
  bindGraphPan(svg);
  updateGraphTransform(svg);
}

function bindGraphControls(graph) {
  document.querySelector("#graphSearch").value = graphView.query;
  document.querySelector("#conceptLimit").value = String(graphView.conceptLimit);
  document.querySelector("#conceptLimitValue").textContent = String(graphView.conceptLimit);
  document.querySelector("#showCourses").checked = graphView.show.course;
  document.querySelector("#showFiles").checked = graphView.show.file;
  document.querySelector("#showConcepts").checked = graphView.show.concept;
  document.querySelector("#refreshGraph").addEventListener("click", renderGraph);
  document.querySelector("#graphSearch").addEventListener("input", (event) => {
    graphView.query = event.target.value;
    drawGraph(graph);
  });
  document.querySelector("#conceptLimit").addEventListener("input", (event) => {
    graphView.conceptLimit = Number(event.target.value || 5);
    document.querySelector("#conceptLimitValue").textContent = String(graphView.conceptLimit);
    drawGraph(graph);
  });
  [
    ["#showCourses", "course"],
    ["#showFiles", "file"],
    ["#showConcepts", "concept"],
  ].forEach(([selector, type]) => {
    document.querySelector(selector).addEventListener("change", (event) => {
      graphView.show[type] = event.target.checked;
      drawGraph(graph);
    });
  });
  document.querySelector("#zoomOutGraph").addEventListener("click", () => {
    graphView.zoom = Math.max(0.45, graphView.zoom - 0.15);
    updateGraphTransform(document.querySelector("#graphCanvas"));
  });
  document.querySelector("#zoomInGraph").addEventListener("click", () => {
    graphView.zoom = Math.min(2.4, graphView.zoom + 0.15);
    updateGraphTransform(document.querySelector("#graphCanvas"));
  });
  document.querySelector("#resetGraph").addEventListener("click", () => {
    graphView.zoom = 1;
    graphView.panX = 0;
    graphView.panY = 0;
    graphView.query = "";
    graphView.expandedFiles.clear();
    document.querySelector("#graphSearch").value = "";
    updateGraphTransform(document.querySelector("#graphCanvas"));
    drawGraph(graph);
  });
}

function buildVisibleGraph(graph) {
  const nodeById = new Map(graph.nodes.map((node) => [node.id, { ...node }]));
  const query = graphView.query.trim().toLowerCase();
  const visibleIds = new Set();
  const courseFileEdges = graph.edges.filter((edge) => edge.source.startsWith("course:") && edge.target.startsWith("file:"));
  const fileConceptEdges = graph.edges.filter((edge) => edge.source.startsWith("file:") && edge.target.startsWith("concept:"));

  if (!query) {
    if (graphView.show.file) {
      graph.nodes.filter((node) => node.type === "file").forEach((node) => visibleIds.add(node.id));
    }
    if (graphView.show.course) {
      courseFileEdges.forEach((edge) => {
        if (visibleIds.has(edge.target)) visibleIds.add(edge.source);
      });
    }
    if (graphView.show.concept) {
      for (const fileId of graphView.expandedFiles) {
        topConceptEdgesForFile(fileId, fileConceptEdges, nodeById).forEach((edge) => visibleIds.add(edge.target));
      }
    }
  } else {
    graph.nodes.forEach((node) => {
      if (String(node.label || "").toLowerCase().includes(query) && graphView.show[node.type]) {
        visibleIds.add(node.id);
      }
    });
    fileConceptEdges.forEach((edge) => {
      const source = nodeById.get(edge.source);
      const target = nodeById.get(edge.target);
      const sourceMatched = source && String(source.label || "").toLowerCase().includes(query);
      const targetMatched = target && String(target.label || "").toLowerCase().includes(query);
      if (sourceMatched || targetMatched) {
        if (graphView.show.file) visibleIds.add(edge.source);
        if (graphView.show.concept) visibleIds.add(edge.target);
      }
    });
    courseFileEdges.forEach((edge) => {
      if (visibleIds.has(edge.target) && graphView.show.course) visibleIds.add(edge.source);
      if (visibleIds.has(edge.source) && graphView.show.file) visibleIds.add(edge.target);
    });
  }

  const nodes = [...visibleIds]
    .map((id) => nodeById.get(id))
    .filter(Boolean)
    .sort(compareGraphNodes);
  const edgeLimit = query ? 500 : 360;
  const edges = graph.edges
    .filter((edge) => edge.type !== "related")
    .filter((edge) => visibleIds.has(edge.source) && visibleIds.has(edge.target))
    .slice(0, edgeLimit);
  return { nodes, edges };
}

function topConceptEdgesForFile(fileId, fileConceptEdges, nodeById) {
  return fileConceptEdges
    .filter((edge) => edge.source === fileId)
    .sort((left, right) => compareConceptNodes(nodeById.get(left.target), nodeById.get(right.target)))
    .slice(0, graphView.conceptLimit);
}

function compareGraphNodes(left, right) {
  const typeOrder = { course: 0, file: 1, concept: 2 };
  return (typeOrder[left.type] - typeOrder[right.type]) || String(left.label).localeCompare(String(right.label), "zh-Hans-CN");
}

function compareConceptNodes(left, right) {
  const kindOrder = { method: 0, algorithm: 1, term: 2, formula: 3 };
  const leftKind = kindOrder[left?.kind] ?? 4;
  const rightKind = kindOrder[right?.kind] ?? 4;
  return (leftKind - rightKind) || String(left?.label || "").localeCompare(String(right?.label || ""), "zh-Hans-CN");
}

function layoutVisibleGraph(nodes, edges) {
  const byType = {
    course: nodes.filter((n) => n.type === "course"),
    file: nodes.filter((n) => n.type === "file"),
    concept: nodes.filter((n) => n.type === "concept"),
  };
  const fileGap = 34;
  const height = Math.max(680, 90 + byType.file.length * fileGap, 120 + byType.concept.length * 28);
  placeColumn(byType.course, 110, height, 130);
  placeColumn(byType.file, 380, height, fileGap);

  const nodeMap = Object.fromEntries(nodes.map((node) => [node.id, node]));
  const parentsByConcept = {};
  edges
    .filter((edge) => edge.source.startsWith("file:") && edge.target.startsWith("concept:"))
    .forEach((edge) => {
      parentsByConcept[edge.target] = parentsByConcept[edge.target] || [];
      parentsByConcept[edge.target].push(edge.source);
    });

  const occupiedRows = new Map();
  byType.concept.forEach((node, index) => {
    const parents = parentsByConcept[node.id] || [];
    const parentY = parents
      .map((id) => nodeMap[id]?.y)
      .filter((value) => Number.isFinite(value));
    const anchorY = parentY.length ? parentY.reduce((sum, value) => sum + value, 0) / parentY.length : 70 + index * 30;
    const row = Math.max(1, Math.round(anchorY / 26));
    const used = occupiedRows.get(row) || 0;
    occupiedRows.set(row, used + 1);
    node.x = 700 + Math.min(2, used) * 185;
    node.y = Math.max(34, Math.min(height - 34, row * 26 + (used > 2 ? (used - 2) * 22 : 0)));
  });
  return height;
}

function toggleGraphFile(fileId, graph) {
  if (graphView.expandedFiles.has(fileId)) {
    graphView.expandedFiles.delete(fileId);
  } else {
    graphView.expandedFiles.add(fileId);
  }
  drawGraph(graph);
}

function graphNodeLabel(node) {
  const prefix = node.kind === "formula" ? "ƒ " : "";
  const limit = node.type === "concept" ? 28 : 30;
  return prefix + trim(node.label, limit);
}

function bindGraphPan(svg) {
  let dragStart = null;
  svg.onwheel = (event) => {
    event.preventDefault();
    graphView.zoom = Math.max(0.45, Math.min(2.4, graphView.zoom + (event.deltaY < 0 ? 0.08 : -0.08)));
    updateGraphTransform(svg);
  };
  svg.onpointerdown = (event) => {
    if (event.target.closest && event.target.closest(".node")) return;
    dragStart = { x: event.clientX, y: event.clientY, panX: graphView.panX, panY: graphView.panY };
    svg.setPointerCapture(event.pointerId);
  };
  svg.onpointermove = (event) => {
    if (!dragStart) return;
    graphView.panX = dragStart.panX + (event.clientX - dragStart.x) / graphView.zoom;
    graphView.panY = dragStart.panY + (event.clientY - dragStart.y) / graphView.zoom;
    updateGraphTransform(svg);
  };
  svg.onpointerup = () => {
    dragStart = null;
  };
  svg.onpointerleave = () => {
    dragStart = null;
  };
}

function updateGraphTransform(svg) {
  const viewport = svg && svg.querySelector(".graph-viewport");
  if (!viewport) return;
  viewport.setAttribute("transform", `translate(${graphView.panX} ${graphView.panY}) scale(${graphView.zoom})`);
}

function highlightGraphNode(svg, nodeId) {
  const connected = new Set([nodeId]);
  svg.querySelectorAll(".edge").forEach((edge) => {
    const isConnected = edge.dataset.source === nodeId || edge.dataset.target === nodeId;
    edge.classList.toggle("active", isConnected);
    edge.classList.toggle("dim", !isConnected);
    if (isConnected) {
      connected.add(edge.dataset.source);
      connected.add(edge.dataset.target);
    }
  });
  svg.querySelectorAll(".node").forEach((node) => {
    node.classList.toggle("dim", !connected.has(node.dataset.nodeId));
  });
}

function clearGraphHighlight(svg) {
  svg.querySelectorAll(".dim, .active").forEach((item) => item.classList.remove("dim", "active"));
}

function placeColumn(nodes, x, height, preferredGap = 42) {
  const gap = Math.max(24, Math.min(preferredGap, height / (nodes.length + 1 || 2)));
  const total = gap * Math.max(nodes.length - 1, 0);
  const start = Math.max(44, (height - total) / 2);
  nodes.forEach((node, index) => {
    node.x = x;
    node.y = start + gap * index;
  });
}

function placeCircle(nodes, cx, cy, radius) {
  nodes.forEach((node, index) => {
    const angle = (Math.PI * 2 * index) / Math.max(nodes.length, 1);
    const ring = radius * (0.55 + 0.45 * ((index % 3) / 2));
    node.x = cx + Math.cos(angle) * ring;
    node.y = cy + Math.sin(angle) * ring;
  });
}

async function refreshMiniStats() {
  try {
    const stats = await api("/api/stats");
    miniStats.innerHTML = `${stats.courses} 门课程<br>${stats.files} 个文件<br>${stats.concepts} 个概念`;
  } catch {
    miniStats.textContent = "服务未就绪";
  }
}

function mountTemplate(id) {
  view.innerHTML = "";
  view.appendChild(document.querySelector(`#${id}`).content.cloneNode(true));
}

function title(value) {
  pageTitle.textContent = value;
}

function renderError(error) {
  title("页面加载失败");
  view.innerHTML = `
    <div class="empty">
      <strong>请求未完成</strong>
      <p>${escapeHtml(error && error.message ? error.message : "请检查后端服务和资料库状态。")}</p>
    </div>
  `;
}

async function api(path, options = {}) {
  const headers = options.body instanceof FormData
    ? { ...(options.headers || {}) }
    : { "Content-Type": "application/json", ...(options.headers || {}) };
  const response = await fetch(path, {
    headers,
    ...options,
  });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(body.detail || response.statusText);
  }
  return response.json();
}

function metric(label, value) {
  return `<div class="metric"><span class="eyebrow">${label}</span><strong>${value}</strong></div>`;
}

function fileCard(file) {
  const failed = file.status === "failed";
  return `
    <article class="file-card ${failed ? "failed" : ""}">
      <a href="#/files/${file.id}">${escapeHtml(file.title || file.name)}</a>
      <p class="muted">${escapeHtml(file.name)} · ${formatBytes(file.size)} · ${failed ? "解析失败" : "已索引"}</p>
      <p>${failed ? escapeHtml(file.error || "该文件未能完成解析。") : escapeHtml(file.summary || "").slice(0, 140)}</p>
      <div class="tags">${(file.keywords || []).slice(0, 5).map((item) => `<span class="tag">${escapeHtml(item)}</span>`).join("")}</div>
    </article>
  `;
}

function searchCard(hit) {
  return `
    <article class="result-card">
      <a class="text-link" href="#/files/${hit.file_id}">${escapeHtml(hit.title || hit.name)}</a>
      <p class="muted">${escapeHtml(hit.course)} · ${escapeHtml(hit.path)}</p>
      <p>${safeSnippet(hit.snippet)}</p>
    </article>
  `;
}

function readingCard(file) {
  return `
    <article class="result-card">
      <a class="text-link" href="#/files/${file.id}">${escapeHtml(file.name)}</a>
      <p class="muted">${escapeHtml(file.course)} · 权重 ${Number(file.weight || 0).toFixed(1)}</p>
      <p>${escapeHtml(file.summary || "")}</p>
    </article>
  `;
}

function groupBy(items, key) {
  return items.reduce((acc, item) => {
    const value = item[key] || "未分类";
    acc[value] = acc[value] || [];
    acc[value].push(item);
    return acc;
  }, {});
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function safeSnippet(value) {
  return escapeHtml(value)
    .replaceAll("&lt;mark&gt;", "<mark>")
    .replaceAll("&lt;/mark&gt;", "</mark>");
}

function conceptTag(concept) {
  return `<a class="tag ${concept.kind === "formula" ? "formula-tag" : ""}" href="#/concepts/${encodeURIComponent(concept.name)}">${conceptLabelHtml(concept)}</a>`;
}

function conceptLabelHtml(concept) {
  const name = String(concept?.name || "");
  if (concept?.kind === "formula") {
    return `<span class="math-inline">\\(${escapeHtml(formulaToLatex(name))}\\)</span>`;
  }
  return escapeHtml(name);
}

function formulaToLatex(value) {
  return String(value || "")
    .replaceAll("≤", "\\le ")
    .replaceAll("≥", "\\ge ")
    .replaceAll("≈", "\\approx ")
    .replaceAll("σ", "\\sigma ")
    .replaceAll("ω", "\\omega ")
    .replaceAll("ζ", "\\zeta ")
    .replaceAll("Φ", "\\Phi ")
    .replaceAll("*", "\\cdot ");
}

function queueMathTypeset(root) {
  if (!root || !window.MathJax) return;
  const run = () => {
    if (window.MathJax.typesetPromise) {
      window.MathJax.typesetPromise([root]).catch(() => {});
    }
  };
  if (window.MathJax.startup && window.MathJax.startup.promise) {
    window.MathJax.startup.promise.then(run).catch(() => {});
  } else {
    run();
  }
}

function formatBytes(bytes) {
  const value = Number(bytes || 0);
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
  return `${(value / 1024 / 1024).toFixed(1)} MB`;
}

function toast(message) {
  miniStats.textContent = message;
}

async function refreshQaHistory() {
  const history = document.querySelector("#qaHistory");
  if (!history) return;
  const sessions = await api("/api/qa-sessions?limit=8");
  if (!sessions.length) {
    history.innerHTML = `<div class="empty">暂无问答记录。</div>`;
    return;
  }
  history.innerHTML = sessions
    .map((session) => `
      <div class="history-item">
        <strong>${escapeHtml(session.question)}</strong>
        <p class="muted">${escapeHtml(session.created_at || "")}</p>
      </div>
    `)
    .join("");
  history.querySelectorAll(".history-item").forEach((item, index) => {
    item.addEventListener("click", () => {
      document.querySelector("#questionInput").value = sessions[index].question;
      document.querySelector("#questionInput").focus();
    });
  });
}

function trim(value, limit) {
  const text = String(value || "");
  return text.length > limit ? `${text.slice(0, limit - 1)}…` : text;
}

function el(name, attrs = {}, text = "") {
  const node = document.createElementNS("http://www.w3.org/2000/svg", name);
  Object.entries(attrs).forEach(([key, value]) => node.setAttribute(key, value));
  if (text) node.textContent = text;
  return node;
}
