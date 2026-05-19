from __future__ import annotations

import re
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree


SUPPORTED_EXTENSIONS = {
    ".md",
    ".markdown",
    ".txt",
    ".pdf",
    ".pptx",
    ".docx",
    ".doc",
    ".py",
    ".js",
    ".jsx",
    ".ts",
    ".tsx",
    ".java",
    ".c",
    ".cpp",
    ".h",
    ".hpp",
    ".cs",
    ".go",
    ".rs",
    ".sql",
    ".html",
    ".css",
    ".json",
    ".yaml",
    ".yml",
}


@dataclass(frozen=True)
class ParsedDocument:
    title: str
    body: str


class ParseError(ValueError):
    """Raised when a supported file cannot yield usable text."""


def parse_file(path: str | Path) -> ParsedDocument:
    file_path = Path(path)
    suffix = file_path.suffix.lower()
    if suffix in {".md", ".markdown"}:
        return _ensure_usable(_parse_markdown(file_path), file_path)
    if suffix in {".txt", ".py", ".js", ".jsx", ".ts", ".tsx", ".java", ".c", ".cpp", ".h", ".hpp", ".cs", ".go", ".rs", ".sql", ".html", ".css", ".json", ".yaml", ".yml"}:
        return _ensure_usable(_parse_plain_text(file_path), file_path)
    if suffix == ".pdf":
        return _parse_pdf(file_path)
    if suffix == ".docx":
        return _parse_docx(file_path)
    if suffix == ".doc":
        return _parse_doc(file_path)
    if suffix == ".pptx":
        return _parse_pptx(file_path)
    raise ValueError(f"Unsupported file type: {suffix}")


def _read_text(path: Path) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            return path.read_text(encoding=encoding)
        except UnicodeDecodeError:
            continue
    return path.read_bytes().decode("utf-8", errors="ignore")


def _parse_plain_text(path: Path) -> ParsedDocument:
    body = _read_text(path)
    title = _first_non_empty_line(body) or path.stem
    return ParsedDocument(title=title[:160], body=body)


def _parse_markdown(path: Path) -> ParsedDocument:
    raw = _read_text(path)
    title = path.stem
    for line in raw.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            title = stripped.lstrip("#").strip() or title
            break
    body = re.sub(r"```.*?```", " ", raw, flags=re.S)
    body = re.sub(r"`([^`]*)`", r"\1", body)
    body = re.sub(r"!\[[^\]]*\]\([^)]+\)", " ", body)
    body = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", body)
    body = re.sub(r"^[#>*\-\s]+", "", body, flags=re.M)
    return ParsedDocument(title=title[:160], body=body)


def _parse_pdf(path: Path) -> ParsedDocument:
    body = ""
    try:
        import fitz  # type: ignore

        text_parts: list[str] = []
        with fitz.open(path) as doc:
            for page in doc:
                text_parts.append(page.get_text("text"))
        body = "\n".join(text_parts)
    except Exception:
        raw = path.read_bytes()
        decoded = raw.decode("latin-1", errors="ignore")
        strings = re.findall(r"\(([^()]{3,})\)", decoded)
        body = "\n".join(_clean_pdf_string(item) for item in strings)
    if not has_usable_text(body):
        raise ParseError(f"Could not extract readable text from PDF: {path.name}")
    return ParsedDocument(title=path.stem, body=body)


def _clean_pdf_string(value: str) -> str:
    value = value.replace(r"\n", "\n").replace(r"\r", "\n").replace(r"\t", " ")
    return re.sub(r"\s+", " ", value).strip()


def _parse_docx(path: Path) -> ParsedDocument:
    try:
        import docx  # type: ignore

        document = docx.Document(path)
        body = "\n".join(paragraph.text for paragraph in document.paragraphs)
    except Exception:
        body = _extract_office_xml_text(path, "word/document.xml")
    if not has_usable_text(body):
        raise ParseError(f"Could not extract readable text from Word document: {path.name}")
    return ParsedDocument(title=_first_non_empty_line(body) or path.stem, body=body)


def _parse_doc(path: Path) -> ParsedDocument:
    body = _parse_doc_with_word(path)
    if not _has_readable_legacy_doc_text(body):
        body = _extract_legacy_doc_text(path)
    if not _has_readable_legacy_doc_text(body):
        raise ParseError(f"Could not extract readable text from legacy Word document: {path.name}")
    return ParsedDocument(title=_first_non_empty_line(body) or path.stem, body=body)


def _parse_doc_with_word(path: Path) -> str:
    try:
        import win32com.client  # type: ignore
    except Exception:
        return ""

    word = None
    document = None
    with tempfile.TemporaryDirectory() as tmpdir:
        target = Path(tmpdir) / f"{path.stem}.docx"
        try:
            word = win32com.client.DispatchEx("Word.Application")
            word.Visible = False
            word.DisplayAlerts = 0
            document = word.Documents.Open(str(path.resolve()), ReadOnly=True)
            document.SaveAs2(str(target), FileFormat=16)
            document.Close(False)
            document = None
            return _parse_docx(target).body
        except Exception:
            return ""
        finally:
            if document is not None:
                try:
                    document.Close(False)
                except Exception:
                    pass
            if word is not None:
                try:
                    word.Quit()
                except Exception:
                    pass


def _extract_legacy_doc_text(path: Path) -> str:
    raw = path.read_bytes()
    candidates = [
        raw.decode("utf-16-le", errors="ignore"),
        raw.decode("utf-16-be", errors="ignore"),
        raw.decode("gb18030", errors="ignore"),
    ]
    best = ""
    best_score = 0
    for candidate in candidates:
        text = _extract_readable_runs(candidate)
        score = _readable_signal_score(text)
        if score > best_score:
            best = text
            best_score = score
    return best


def _readable_signal_score(text: str) -> int:
    return sum(1 for char in text if "\u4e00" <= char <= "\u9fff" or char.isascii() and char.isalnum())


def _has_readable_legacy_doc_text(text: str) -> bool:
    if not has_usable_text(text) or _readable_signal_score(text) < 8:
        return False
    cjk_chars = [char for char in text if "\u4e00" <= char <= "\u9fff"]
    if len(cjk_chars) >= 20 and _common_chinese_ratio(cjk_chars) < 0.22:
        return False
    return True


def _extract_readable_runs(text: str) -> str:
    text = _trim_to_likely_document_start(text)
    allowed = r"\u4e00-\u9fffA-Za-z0-9，。；：！？、（）()\[\]{}<>《》“”\"'\-_/+=%.:,;!? \t"
    runs = re.findall(f"[{allowed}]{{8,}}", text)
    lines = []
    for run in runs:
        line = re.sub(r"\s+", " ", run).strip()
        if _is_likely_text_line(line):
            lines.append(line)
    return "\n".join(lines)


def _trim_to_likely_document_start(text: str) -> str:
    markers = ("考试", "试题", "参考答案", "自动控制", "实验", "课程", "一、", "第1", "第一", "题目")
    positions = [text.find(marker) for marker in markers if text.find(marker) >= 0]
    if not positions:
        return text
    return text[max(0, min(positions) - 80) :]


def _is_likely_text_line(line: str) -> bool:
    signal = sum(1 for char in line if "\u4e00" <= char <= "\u9fff" or char.isascii() and char.isalnum())
    if signal < 4:
        return False
    if any(word in line for word in ("Microsoft 公式", "Equation.3", "DS Equation", "EMBED Equation", "Root Entry", "WordDocument", "ObjectPool")):
        return False
    cjk = [char for char in line if "\u4e00" <= char <= "\u9fff"]
    if len(cjk) >= 4 and _common_chinese_ratio(cjk) < 0.24 and not _has_document_keyword(line):
        return False
    return True


def _common_chinese_ratio(chars: list[str]) -> float:
    common = sum(1 for char in chars if char in COMMON_CHINESE_CHARS)
    return common / max(len(chars), 1)


def _has_document_keyword(line: str) -> bool:
    return any(
        keyword in line
        for keyword in (
            "控制",
            "系统",
            "函数",
            "稳定",
            "误差",
            "频率",
            "根轨迹",
            "实验",
            "考试",
            "试题",
            "答案",
            "课程",
            "设计",
        )
    )


COMMON_CHINESE_CHARS = set(
    "的一是在不了有和人这中大为上个国我以要他时来用们生到作地于出就分对成会可主发年动同"
    "工也能下过子说产种面而方后多定行学法所民得经十三之进着等部度家电力里如水化高自"
    "二理起小物现实加量都两体制机当使点从业本去把性好应开它合还因由其些然前外天政四"
    "日那社义事平形相全表间样与关各重新线内数正心反你明看原又么利比或但质气第向道命"
    "此变条只没结解问意建月公无系军很情者最立代想已通并提直题党程展五果料象员革位入"
    "常文总次品式活设及管特件长求老头基资边流路级少图山统接知较将组见计别她手角期根"
    "论运农指几九区强放决西被干做必战先回则任取据处队南给色光门即保治北造百规热领七"
    "海口东导器压志世金增争济阶油思术极交受联什认六共权收证改清己美再采转更单风切打"
    "白教速花带安场身车例真务具万每目至达走积示议声报斗完类八离华名确才科张信马节话"
    "米整空元况今集温传土许步群广石记需段研界拉林律叫且究观越织装影算低持音众书布复"
    "容儿须际商非验连断深难近矿千周委素技备半办青省列习响约支般史感劳便团往酸历市克"
    "何除消构府称太准精值号率族维划选标写存候毛亲快效斯院查江型眼王按格养易置派层片"
    "始却专状育厂京识适属圆包火住调满县局照参红细引听该铁价严首底液官德随病苏失尔死"
    "讲配女黄推显谈罪神艺席含企望密批营项防举球英氧势告李台落木帮轮破亚师围注远字材"
    "排供河态封另施减树溶怎止案言士均武固叶鱼波视仅费紧爱左章早朝害续轻服试食充兵源"
    "判护司足某练差致板田降黑犯负击范继兴似余坚曲输修故城夫够送笑船占右财吃富春职觉"
    "汉画功巴跟虽杂飞检吸助升阳互初创抗考投坏策古径换未跑留钢曾端责站简述钱副尽帝射"
    "控频稳函"
)


def _parse_pptx(path: Path) -> ParsedDocument:
    try:
        from pptx import Presentation  # type: ignore

        presentation = Presentation(path)
        parts: list[str] = []
        for slide_no, slide in enumerate(presentation.slides, start=1):
            slide_text = []
            for shape in slide.shapes:
                if hasattr(shape, "text"):
                    slide_text.append(shape.text)
            parts.append(f"Slide {slide_no}\n" + "\n".join(slide_text))
        body = "\n\n".join(parts)
    except Exception:
        body = _extract_pptx_xml_text(path)
    if not has_usable_text(body):
        raise ParseError(f"Could not extract readable text from PowerPoint document: {path.name}")
    return ParsedDocument(title=_first_non_empty_line(body) or path.stem, body=body)


def _extract_office_xml_text(path: Path, member: str) -> str:
    try:
        with zipfile.ZipFile(path) as archive:
            xml = archive.read(member)
        root = ElementTree.fromstring(xml)
        return "\n".join(node.text or "" for node in root.iter() if node.text).strip()
    except Exception:
        return ""


def _extract_pptx_xml_text(path: Path) -> str:
    try:
        parts: list[str] = []
        with zipfile.ZipFile(path) as archive:
            slide_names = sorted(name for name in archive.namelist() if name.startswith("ppt/slides/slide") and name.endswith(".xml"))
            for slide_no, name in enumerate(slide_names, start=1):
                root = ElementTree.fromstring(archive.read(name))
                text = "\n".join(node.text or "" for node in root.iter() if node.text).strip()
                if text:
                    parts.append(f"Slide {slide_no}\n{text}")
        return "\n\n".join(parts)
    except Exception:
        return ""


def _first_non_empty_line(text: str) -> str:
    for line in text.splitlines():
        stripped = line.strip()
        if stripped:
            return stripped
    return ""


def has_usable_text(text: str) -> bool:
    compact = re.sub(r"\s+", "", text or "")
    return len(compact) >= 12


def _ensure_usable(document: ParsedDocument, path: Path) -> ParsedDocument:
    if not has_usable_text(document.body):
        raise ParseError(f"Could not extract readable text from file: {path.name}")
    return document
