"""多格式只读文档解析器（DocumentParser，L1 数据采集层）。

支持格式：
- 文本与代码：.md / .txt / .json / .yaml / .yml / .csv / .py / .js / .ts / .sql / .html / .xml
- Microsoft Office (OOXML 零重型依赖原生解析)：.docx / .pptx / .xlsx
- PDF：优先使用 pypdf（如已安装），离线环境自动回退至纯 Python 流与文本算子提取器

安全红线：
- 对全部原始文件保持严格只读，绝不修改原文件。
- 解析结果附带原始文件路径、SHA-256 哈希与结构元信息，便于全链路溯源。
"""

from __future__ import annotations

import hashlib
import html
import re
import xml.etree.ElementTree as ET
import zipfile
import zlib
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.core.exceptions import EntityNotFoundError, ValidationError


class ParsedDocument(BaseModel):
    model_config = ConfigDict(frozen=True)

    title: str
    text: str
    source_type: str = "file"
    mime_type: str = "text/plain"
    origin_uri: str = ""
    content_hash: str
    metadata: dict[str, Any] = Field(default_factory=dict)


class _SimpleHTMLTextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._skip_depth = 0
        self._in_title = False
        self.title = ""
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        low = tag.lower()
        if low in {"script", "style", "noscript"}:
            self._skip_depth += 1
        elif low == "title":
            self._in_title = True
        elif low in {"h1", "h2", "h3", "h4"} and self._skip_depth == 0:
            level = int(low[1])
            self.parts.append(f"\n{'#' * level} ")
        elif low in {"p", "div", "li", "br", "tr"} and self._skip_depth == 0:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        low = tag.lower()
        if low in {"script", "style", "noscript"} and self._skip_depth > 0:
            self._skip_depth -= 1
        elif low == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return
        cleaned = data.strip()
        if not cleaned:
            return
        if self._in_title and not self.title:
            self.title = cleaned
        else:
            self.parts.append(cleaned + " ")


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _parse_docx(path: Path) -> tuple[str, dict[str, Any]]:
    paragraphs: list[str] = []
    with zipfile.ZipFile(path, "r") as zf:
        if "word/document.xml" not in zf.namelist():
            raise ValidationError(f"无效的 DOCX 文件（缺少 word/document.xml）: {path.name}")
        xml_bytes = zf.read("word/document.xml")
    root = ET.fromstring(xml_bytes)
    for elem in root.iter():
        if elem.tag.endswith("}p") or elem.tag == "p":
            texts = [
                t.text
                for t in elem.iter()
                if (t.tag.endswith("}t") or t.tag == "t") and t.text
            ]
            line = "".join(texts).strip()
            if line:
                paragraphs.append(line)
    return "\n\n".join(paragraphs), {"format": "docx", "paragraph_count": len(paragraphs)}


def _parse_pptx(path: Path) -> tuple[str, dict[str, Any]]:
    slides_text: list[str] = []
    with zipfile.ZipFile(path, "r") as zf:
        slide_names = [
            n
            for n in zf.namelist()
            if re.match(r"^ppt/slides/slide\d+\.xml$", n)
        ]
        slide_names.sort(key=lambda s: int(re.search(r"slide(\d+)\.xml$", s).group(1)))  # type: ignore[union-attr]
        for idx, sname in enumerate(slide_names, 1):
            root = ET.fromstring(zf.read(sname))
            texts = [
                t.text.strip()
                for t in root.iter()
                if (t.tag.endswith("}t") or t.tag == "t") and t.text and t.text.strip()
            ]
            if texts:
                slides_text.append(f"## Slide {idx}\n" + "\n".join(texts))
    return "\n\n".join(slides_text), {"format": "pptx", "slide_count": len(slides_text)}


def _parse_xlsx(path: Path) -> tuple[str, dict[str, Any]]:
    shared_strings: list[str] = []
    sheets_md: list[str] = []
    with zipfile.ZipFile(path, "r") as zf:
        if "xl/sharedStrings.xml" in zf.namelist():
            ss_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in ss_root.iter():
                if si.tag.endswith("}si") or si.tag == "si":
                    parts = [
                        t.text
                        for t in si.iter()
                        if (t.tag.endswith("}t") or t.tag == "t") and t.text
                    ]
                    shared_strings.append("".join(parts))

        sheet_names = sorted(
            [n for n in zf.namelist() if re.match(r"^xl/worksheets/sheet\d+\.xml$", n)],
            key=lambda s: int(re.search(r"sheet(\d+)\.xml$", s).group(1)),  # type: ignore[union-attr]
        )
        for idx, sname in enumerate(sheet_names, 1):
            root = ET.fromstring(zf.read(sname))
            rows_out: list[str] = []
            for row_el in root.iter():
                if not (row_el.tag.endswith("}row") or row_el.tag == "row"):
                    continue
                vals: list[str] = []
                for cell in row_el:
                    if not (cell.tag.endswith("}c") or cell.tag == "c"):
                        continue
                    cell_type = cell.attrib.get("t", "")
                    val_text = ""
                    if cell_type == "inlineStr":
                        val_text = "".join(
                            t.text
                            for t in cell.iter()
                            if (t.tag.endswith("}t") or t.tag == "t") and t.text
                        )
                    else:
                        v_el = next(
                            (ch for ch in cell if ch.tag.endswith("}v") or ch.tag == "v"),
                            None,
                        )
                        if v_el is not None and v_el.text is not None:
                            if cell_type == "s":
                                try:
                                    val_text = shared_strings[int(v_el.text)]
                                except (ValueError, IndexError):
                                    val_text = v_el.text
                            else:
                                val_text = v_el.text
                    if val_text.strip():
                        vals.append(val_text.strip())
                if vals:
                    rows_out.append(" | ".join(vals))
            if rows_out:
                sheets_md.append(f"## Sheet {idx}\n" + "\n".join(rows_out))
    return "\n\n".join(sheets_md), {"format": "xlsx", "sheet_count": len(sheets_md)}


def _extract_pdf_text_fallback(raw: bytes) -> tuple[str, dict[str, Any]]:
    """纯 Python 离线 PDF 文本流提取回退器（支持未压缩流与 FlateDecode 流）。"""
    chunks: list[bytes] = [raw]
    for match in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", raw, re.DOTALL):
        stream_data = match.group(1)
        try:
            chunks.append(zlib.decompress(stream_data))
        except zlib.error:
            chunks.append(stream_data)

    extracted: list[str] = []
    for chunk in chunks:
        # 匹配 PDF 文本算子 (text) Tj 或 [(a) -10 (b)] TJ
        for m in re.finditer(rb"\(([^()\\]*(?:\\.[^()\\]*)*)\)\s*Tj", chunk):
            s = m.group(1).replace(rb"\(", b"(").replace(rb"\)", b")").replace(rb"\\", b"\\")
            decoded = s.decode("utf-8", errors="ignore").strip()
            if decoded:
                extracted.append(decoded)
        for m in re.finditer(rb"\[(.*?)\]\s*TJ", chunk, re.DOTALL):
            inner = b"".join(re.findall(rb"\(([^()\\]*(?:\\.[^()\\]*)*)\)", m.group(1)))
            decoded = inner.decode("utf-8", errors="ignore").strip()
            if decoded:
                extracted.append(decoded)

    page_count = max(1, len(re.findall(rb"/Type\s*/Page\b", raw)))
    text = "\n".join(dict.fromkeys(extracted))
    return text, {"format": "pdf", "parser": "builtin_pdf_fallback", "page_count": page_count}


def _parse_pdf(path: Path) -> tuple[str, dict[str, Any]]:
    try:
        import pypdf  # type: ignore[import-not-found]

        reader = pypdf.PdfReader(str(path))
        pages = []
        for idx, page in enumerate(reader.pages, 1):
            t = (page.extract_text() or "").strip()
            if t:
                pages.append(f"## Page {idx}\n{t}")
        return "\n\n".join(pages), {
            "format": "pdf",
            "parser": "pypdf",
            "page_count": len(reader.pages),
        }
    except ImportError:
        raw = path.read_bytes()
        return _extract_pdf_text_fallback(raw)


class DocumentParser:
    """统一多格式只读文档解析器。"""

    SUPPORTED_TEXT_EXTS = {
        ".md", ".markdown", ".txt", ".json", ".yaml", ".yml", ".toml", ".csv", ".tsv",
        ".py", ".js", ".ts", ".tsx", ".jsx", ".sql", ".ps1", ".sh", ".xml", ".ini", ".cfg",
    }

    @classmethod
    def parse_file(cls, file_path: Path | str, *, max_chars: int = 200000) -> ParsedDocument:
        path = Path(file_path).expanduser().resolve()
        if not path.is_file():
            raise EntityNotFoundError(f"待解析文件不存在: {path}")

        raw_bytes = path.read_bytes()
        content_hash = _sha256_bytes(raw_bytes)
        ext = path.suffix.lower()
        title = path.stem
        metadata: dict[str, Any] = {"file_size": len(raw_bytes), "extension": ext}

        if ext == ".docx":
            text, extra = _parse_docx(path)
            mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            metadata.update(extra)
        elif ext == ".pptx":
            text, extra = _parse_pptx(path)
            mime = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
            metadata.update(extra)
        elif ext == ".xlsx":
            text, extra = _parse_xlsx(path)
            mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            metadata.update(extra)
        elif ext == ".pdf":
            text, extra = _parse_pdf(path)
            mime = "application/pdf"
            metadata.update(extra)
        elif ext in {".html", ".htm"}:
            extractor = _SimpleHTMLTextExtractor()
            extractor.feed(html.unescape(raw_bytes.decode("utf-8", errors="replace")))
            text = re.sub(r"\n{3,}", "\n\n", "".join(extractor.parts)).strip()
            if extractor.title:
                title = extractor.title
            mime = "text/html"
            metadata["format"] = "html"
        elif ext in cls.SUPPORTED_TEXT_EXTS:
            text = raw_bytes.decode("utf-8", errors="replace")
            mime = "text/markdown" if ext in {".md", ".markdown"} else "text/plain"
            metadata["format"] = ext.lstrip(".")
            # 若为 Markdown 且首行是 # 标题，提取为文档标题
            for line in text.splitlines()[:10]:
                stripped = line.strip()
                if stripped.startswith("# "):
                    title = stripped[2:].strip() or title
                    break
        else:
            # 兜底尝试按 UTF-8 文本读取非二进制文件
            if b"\x00" in raw_bytes[:4096]:
                raise ValidationError(f"暂不支持直接提取二进制文件正文: {path.name} ({ext})")
            text = raw_bytes.decode("utf-8", errors="replace")
            mime = "text/plain"
            metadata["format"] = "text_fallback"

        return ParsedDocument(
            title=title[:200],
            text=text[:max_chars].strip(),
            source_type="file",
            mime_type=mime,
            origin_uri=str(path),
            content_hash=content_hash,
            metadata=metadata,
        )

    @classmethod
    def parse_inline_text(
        cls,
        *,
        title: str,
        text: str,
        source_type: str = "manual",
        origin_uri: str = "",
        metadata: dict[str, Any] | None = None,
    ) -> ParsedDocument:
        cleaned = text.strip()
        if not cleaned:
            raise ValidationError("输入文本内容不能为空")
        return ParsedDocument(
            title=(title.strip() or cleaned.splitlines()[0][:80])[:200],
            text=cleaned,
            source_type=source_type,
            mime_type="text/markdown",
            origin_uri=origin_uri.strip(),
            content_hash=_sha256_bytes(cleaned.encode("utf-8")),
            metadata=dict(metadata or {}),
        )
