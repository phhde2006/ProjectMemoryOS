"""网页采集与 HTML 正文提取器（WebClipper，L1 数据采集层）。

支持：
- 带超时与指数退避重试的网页抓取（httpx），兼容离线 MockTransport 测试。
- 纯 HTML 字符串/本地 HTML 快照正文提取（兼容 Obsidian Web Clipper 剪藏工作流）。
- 自动剔除 script/style/nav/footer 噪声，生成结构化 Markdown 文档。
"""

from __future__ import annotations

import hashlib
import html
import re
import time
from datetime import datetime, timezone
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urlparse

import httpx

from app.core.exceptions import MemoryOSError, ValidationError
from app.ingestion.document_parser import ParsedDocument


class _ArticleHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._skip_tags = {"script", "style", "noscript", "nav", "footer", "aside", "svg"}
        self._skip_depth = 0
        self._in_title = False
        self._in_code = False
        self.title = ""
        self.meta_description = ""
        self.blocks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        low = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        if low == "meta":
            if attr_map.get("name", "").lower() in {"description", "og:description"} and attr_map.get("content"):
                if not self.meta_description:
                    self.meta_description = attr_map["content"].strip()
            return
        if low in self._skip_tags:
            self._skip_depth += 1
            return
        if low == "title":
            self._in_title = True
            return
        if self._skip_depth > 0:
            return
        if low in {"h1", "h2", "h3", "h4"}:
            self.blocks.append(f"\n\n{'#' * int(low[1])} ")
        elif low == "li":
            self.blocks.append("\n- ")
        elif low == "pre":
            self._in_code = True
            self.blocks.append("\n\n```\n")
        elif low in {"p", "br", "article", "section", "blockquote"}:
            self.blocks.append("\n\n")

    def handle_endtag(self, tag: str) -> None:
        low = tag.lower()
        if low in self._skip_tags and self._skip_depth > 0:
            self._skip_depth -= 1
        elif low == "title":
            self._in_title = False
        elif low == "pre" and self._in_code:
            self._in_code = False
            self.blocks.append("\n```\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return
        if self._in_title:
            if data.strip() and not self.title:
                self.title = data.strip()
            return
        text = data if self._in_code else re.sub(r"\s+", " ", data)
        if text.strip():
            self.blocks.append(text)


class WebClipper:
    """带重试、超时与纯 HTML 解析的网页采集器。"""

    def __init__(
        self,
        *,
        timeout_seconds: float = 15.0,
        max_retries: int = 2,
        retry_backoff_seconds: float = 0.4,
        http_client: httpx.Client | None = None,
    ) -> None:
        self._timeout = timeout_seconds
        self._max_retries = max_retries
        self._backoff = retry_backoff_seconds
        self._client = http_client

    @staticmethod
    def parse_html(
        html_content: str,
        *,
        url: str = "",
        fallback_title: str = "Web Clip",
    ) -> ParsedDocument:
        if not html_content or not html_content.strip():
            raise ValidationError("HTML 内容不能为空")
        parser = _ArticleHTMLParser()
        parser.feed(html.unescape(html_content))
        body = re.sub(r"\n{3,}", "\n\n", "".join(parser.blocks)).strip()
        title = parser.title.strip() or fallback_title
        header_lines = [f"# {title}"]
        if url:
            header_lines.append(f"\n> 来源 URL：{url}")
        if parser.meta_description:
            header_lines.append(f"> 页面摘要：{parser.meta_description}")
        header_lines.append(f"> 采集时间：{datetime.now(timezone.utc).isoformat()}\n")
        markdown_text = "\n".join(header_lines) + "\n" + body
        content_hash = hashlib.sha256(markdown_text.encode("utf-8")).hexdigest()
        return ParsedDocument(
            title=title[:200],
            text=markdown_text,
            source_type="web",
            mime_type="text/markdown",
            origin_uri=url.strip(),
            content_hash=content_hash,
            metadata={
                "url": url.strip(),
                "domain": urlparse(url).netloc if url else "",
                "meta_description": parser.meta_description,
            },
        )

    def fetch_url(self, url: str) -> ParsedDocument:
        cleaned_url = url.strip()
        parsed = urlparse(cleaned_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValidationError(f"无效的网页 URL: {url!r}")

        headers = {
            "User-Agent": "ProjectMemoryOS/2.0 (Local Personal Knowledge Clipper)",
            "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9,*/*;q=0.8",
        }
        last_exc: Exception | None = None
        for attempt in range(self._max_retries + 1):
            try:
                if self._client is not None:
                    resp = self._client.get(cleaned_url, headers=headers, timeout=self._timeout)
                else:
                    with httpx.Client(timeout=self._timeout, follow_redirects=True) as client:
                        resp = client.get(cleaned_url, headers=headers)
                if resp.status_code >= 500 and attempt < self._max_retries:
                    time.sleep(self._backoff * (2**attempt))
                    continue
                if resp.status_code >= 400:
                    raise MemoryOSError(f"网页采集失败 (HTTP {resp.status_code}): {cleaned_url}")
                ctype = resp.headers.get("content-type", "").lower()
                if "html" in ctype or "<html" in resp.text[:500].lower():
                    return self.parse_html(resp.text, url=cleaned_url, fallback_title=parsed.netloc)
                text = resp.text.strip()
                return ParsedDocument(
                    title=parsed.path.rsplit("/", 1)[-1] or parsed.netloc,
                    text=text,
                    source_type="web",
                    mime_type=ctype.split(";")[0] or "text/plain",
                    origin_uri=cleaned_url,
                    content_hash=hashlib.sha256(text.encode("utf-8")).hexdigest(),
                    metadata={"url": cleaned_url, "domain": parsed.netloc},
                )
            except httpx.HTTPError as exc:
                last_exc = exc
                if attempt < self._max_retries:
                    time.sleep(self._backoff * (2**attempt))
                    continue
                raise MemoryOSError(f"网页采集网络异常 ({cleaned_url}): {exc}") from exc
        raise MemoryOSError(f"网页采集失败 ({cleaned_url}): {last_exc}")
