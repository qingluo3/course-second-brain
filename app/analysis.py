from __future__ import annotations

import math
import re
from collections import Counter
from itertools import combinations


STOPWORDS = {
    "the",
    "and",
    "for",
    "with",
    "that",
    "this",
    "from",
    "into",
    "are",
    "was",
    "were",
    "you",
    "your",
    "about",
    "alpha",
    "array",
    "asarray",
    "cases",
    "class",
    "close",
    "course",
    "def",
    "den",
    "dtype",
    "dpi",
    "ech",
    "else",
    "end",
    "false",
    "figsize",
    "figure",
    "float",
    "for",
    "from",
    "gif",
    "gain",
    "images",
    "if",
    "grid",
    "label",
    "legend",
    "mergeformatinet",
    "num",
    "out_dir",
    "pad",
    "path",
    "plant",
    "plt",
    "import",
    "index",
    "int",
    "learning",
    "machine",
    "note",
    "none",
    "points",
    "plot",
    "polymul",
    "polyval",
    "programming",
    "return",
    "rcparams",
    "sans",
    "savefig",
    "self",
    "series",
    "signal",
    "size",
    "system",
    "title",
    "tout",
    "true",
    "using",
    "while",
    "xlabel",
    "ylabel",
    "zeta",
    "edu",
    "gdut",
    "http",
    "https",
    "includepicture",
    "jpkc",
    "png",
    "www",
    "wlkc",
    "zdkz",
    "课程",
    "文件",
    "一个",
    "可以",
    "以及",
    "通过",
    "用于",
    "进行",
    "这个",
    "我们",
    "它们",
}

DOMAIN_TERMS = [
    "线性回归",
    "逻辑回归",
    "梯度下降",
    "损失函数",
    "均方误差",
    "正则化",
    "L2 正则化",
    "过拟合",
    "欠拟合",
    "训练集",
    "验证集",
    "测试集",
    "交叉验证",
    "混淆矩阵",
    "准确率",
    "召回率",
    "F1 分数",
    "AUC",
    "支持向量机",
    "神经网络",
    "决策树",
    "随机森林",
    "动态规划",
    "状态定义",
    "状态转移方程",
    "边界条件",
    "最优子结构",
    "重叠子问题",
    "贪心算法",
    "图搜索",
    "广度优先搜索",
    "深度优先搜索",
    "队列",
    "栈",
    "递归",
    "拓扑排序",
    "环检测",
    "优先队列",
    "Dijkstra 算法",
    "时间复杂度",
    "空间复杂度",
    "链表",
    "二叉树",
    "哈希表",
    "最短路径",
    "machine learning",
    "linear regression",
    "gradient descent",
    "loss function",
    "regularization",
    "overfitting",
    "dynamic programming",
    "breadth first search",
    "depth first search",
    "time complexity",
    "hash table",
]

ENGLISH_KEYWORD_ALLOWLIST = {
    "auc",
    "bode",
    "control",
    "matlab",
    "nyquist",
    "pendulum",
    "pid",
    "simulink",
}


def summarize_text(text: str, limit: int = 360) -> str:
    clean = normalize_space(text)
    if len(clean) <= limit:
        return clean
    sentences = re.split(r"(?<=[。！？.!?])\s+", clean)
    selected: list[str] = []
    length = 0
    for sentence in sentences:
        if not sentence:
            continue
        selected.append(sentence)
        length += len(sentence)
        if length >= limit:
            break
    summary = " ".join(selected).strip()
    return (summary or clean[:limit]).strip()[:limit]


def extract_keywords(text: str, limit: int = 12) -> list[str]:
    clean = normalize_space(text).lower()
    candidates: Counter[str] = Counter()
    for term in DOMAIN_TERMS:
        if term.lower() in clean:
            candidates[term] += 8
    english_counts = Counter(re.findall(r"[a-zA-Z][a-zA-Z0-9_\-]{2,}", text))
    for token, count in english_counts.items():
        normalized = token.lower().strip("_-")
        if not is_good_english_keyword(normalized, count, token):
            continue
        candidates[token] += count
    for phrase in extract_chinese_concept_phrases(text):
        candidates[phrase] += 4
    return [word for word, _ in candidates.most_common(limit)]


def extract_concepts(text: str, keywords: list[str], limit: int = 30) -> list[dict[str, str]]:
    clean = normalize_space(text)
    concepts: dict[str, str] = {}
    for keyword in keywords:
        concepts[keyword] = classify_concept(keyword)
    for term in DOMAIN_TERMS:
        if term.lower() in clean.lower():
            concepts[term] = classify_concept(term)
    for formula in extract_formula_candidates(text):
        concepts[formula] = "formula"
    for method in extract_chinese_concept_phrases(text):
        concepts[method] = classify_concept(method)
    ranked = sorted(concepts.items(), key=lambda item: (item[1] != "term", len(item[0])), reverse=True)
    return [{"name": name, "kind": kind, "description": concept_description(name, kind)} for name, kind in ranked[:limit]]


def extract_chinese_concept_phrases(text: str) -> list[str]:
    suffixes = "算法|方法|模型|公式|定理|函数|结构|路径|搜索|复杂度|回归|规划|队列|矩阵|网络|误差|验证"
    raw = re.findall(rf"([\u4e00-\u9fff]{{2,8}}(?:{suffixes}))", text)
    phrases: list[str] = []
    for phrase in raw:
        cleaned = trim_chinese_phrase(phrase)
        if is_good_chinese_concept(cleaned):
            phrases.append(cleaned)
    return phrases


def trim_chinese_phrase(phrase: str) -> str:
    prefixes = ("使用", "用于", "常见", "理解", "掌握", "课程", "资料", "核心", "单源", "非负权重")
    cleaned = phrase
    changed = True
    while changed:
        changed = False
        for prefix in prefixes:
            if cleaned.startswith(prefix) and len(cleaned) > len(prefix) + 2:
                cleaned = cleaned[len(prefix) :]
                changed = True
    return cleaned


def is_good_english_keyword(token: str, count: int, original: str | None = None) -> bool:
    if token in STOPWORDS or len(token) < 2 or count < 2:
        return False
    if "_" in token:
        return False
    if token.startswith(("http", "www")):
        return False
    if re.fullmatch(r"[a-z]{1,2}\d*", token):
        return False
    if re.fullmatch(r"[a-z]+\d+", token):
        return False
    if re.fullmatch(r"\d+[a-z]+", token):
        return False
    source = original or token
    return token in ENGLISH_KEYWORD_ALLOWLIST or (source.isupper() and 2 <= len(source) <= 8)


def is_good_chinese_concept(phrase: str) -> bool:
    if not phrase or phrase in STOPWORDS or len(phrase) > 10:
        return False
    noisy_markers = (
        "是",
        "的",
        "和",
        "与",
        "中",
        "该",
        "可以",
        "通常",
        "使用",
        "用于",
        "有助",
        "适合",
        "具有",
        "掌握",
        "表示",
        "需要",
        "关注",
        "沿着",
        "一条",
        "它",
        "任务",
        "模型复杂度",
    )
    if any(marker in phrase for marker in noisy_markers):
        return False
    return True


def extract_formula_candidates(text: str) -> list[str]:
    candidates: list[str] = []
    pattern = re.compile(r"(?<!\w)([A-Za-z][A-Za-z0-9_]*(?:\s*\([A-Za-z0-9_]+\))?\s*=\s*[^,，。;；\n]{1,80})")
    for line in text.splitlines():
        if is_code_like_line(line):
            continue
        for formula in pattern.findall(line):
            cleaned = normalize_formula(formula)
            if is_formula_like(cleaned):
                candidates.append(cleaned)
    return dedupe_keep_order(candidates)


def normalize_formula(formula: str) -> str:
    return re.sub(r"\s+", " ", formula).strip(" .,:;；，。")


def is_code_like_line(line: str) -> bool:
    lowered = line.lower()
    code_markers = (
        "np.",
        "plt.",
        "def ",
        "return ",
        "import ",
        "dtype",
        "figsize",
        "fontsize",
        "linspace",
        "asarray",
        "polymul",
        "np.pad",
        "exist_ok",
        "label=",
        "alpha=",
        "dpi=",
    )
    return any(marker in lowered for marker in code_markers)


def is_formula_like(formula: str) -> bool:
    if any(char in formula for char in "[]{}\"'"):
        return False
    left, _, right = formula.partition("=")
    left = left.strip()
    right = right.strip()
    lowered_left = left.lower()
    lowered_right = right.lower()
    if lowered_left in STOPWORDS or len(left) > 24 or len(right) < 3:
        return False
    code_names = {
        "a",
        "b",
        "den",
        "dtype",
        "end",
        "exist_ok",
        "figsize",
        "fontsize",
        "gain",
        "label",
        "num",
        "points",
        "t",
        "wn",
        "y",
    }
    if lowered_left in code_names or any(token in lowered_right for token in ("np.", "array", "float", "true", "false")):
        return False
    if len(left) == 1 and left.upper() not in {"C", "E", "G", "H", "K", "R", "X", "Y"}:
        return False
    has_operator = any(char in right for char in ("+", "-", "*", "/", "^", "(", ")"))
    has_control_signal = any(token in formula for token in ("(s)", "(z)", "s+", "s-", "s^", "G", "H", "K", "C", "R"))
    return has_operator and has_control_signal


def dedupe_keep_order(items: list[str]) -> list[str]:
    seen = set()
    result = []
    for item in items:
        if item in seen:
            continue
        seen.add(item)
        result.append(item)
    return result


def classify_concept(name: str) -> str:
    lowered = name.lower()
    if "=" in name:
        return "formula"
    if any(word in name for word in ("算法", "搜索", "规划")) or "algorithm" in lowered or "search" in lowered:
        return "algorithm"
    if any(word in name for word in ("方法", "模型", "回归", "网络")) or any(word in lowered for word in ("method", "model", "regression", "network")):
        return "method"
    return "term"


def concept_description(name: str, kind: str) -> str:
    labels = {
        "formula": "课程资料中识别出的公式或表达式。",
        "algorithm": "课程资料中识别出的算法或计算过程。",
        "method": "课程资料中识别出的方法、模型或分析框架。",
        "term": "课程资料中高频出现的核心术语。",
    }
    return f"{name}：{labels.get(kind, labels['term'])}"


def chunk_text(text: str, chunk_size: int = 900, overlap: int = 120) -> list[str]:
    clean = normalize_space(text)
    if not clean:
        return []
    chunks: list[str] = []
    start = 0
    while start < len(clean):
        end = min(len(clean), start + chunk_size)
        chunks.append(clean[start:end])
        if end == len(clean):
            break
        start = max(end - overlap, start + 1)
    return chunks


def cooccurring_pairs(concepts: list[str]) -> list[tuple[str, str, float]]:
    unique = sorted(set(concepts))
    pairs = []
    for left, right in combinations(unique, 2):
        weight = 1.0 / math.sqrt(max(len(left), 1) + max(len(right), 1))
        pairs.append((left, right, round(weight, 3)))
    return pairs


def normalize_space(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()
