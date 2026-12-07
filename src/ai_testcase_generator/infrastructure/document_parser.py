"""Multi-format requirement document parser (PDF, DOCX, XLSX, CSV, TXT, MD)."""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass
from pathlib import Path

from docx import Document
from openpyxl import load_workbook
from pypdf import PdfReader

SUPPORTED_EXTENSIONS: frozenset[str] = frozenset({".pdf", ".docx", ".xlsx", ".csv", ".txt", ".md"})


class DocumentParseError(ValueError):
    """Raised when a document cannot be validated or parsed."""


@dataclass(slots=True)
class DocumentSection:
    """A parsed section retaining source traceability."""

    title: str
    content: str
    source_file: str
    source_location: str
    module_hint: str = "核心模块"


class DocumentParser:
    """Extracts structured text/table sections from supported files."""

    def __init__(self, max_size_bytes: int = 10 * 1024 * 1024) -> None:
        self.max_size_bytes = max_size_bytes

    def validate(self, filename: str, content_bytes: bytes) -> str:
        ext = Path(filename).suffix.lower()
        if ext not in SUPPORTED_EXTENSIONS:
            allowed = ", ".join(sorted(SUPPORTED_EXTENSIONS))
            raise DocumentParseError(f"不支持的文件格式 '{ext}'，当前支持: {allowed}")
        if not content_bytes:
            raise DocumentParseError("上传文件内容为空")
        if len(content_bytes) > self.max_size_bytes:
            max_mb = self.max_size_bytes / (1024 * 1024)
            raise DocumentParseError(f"文件大小超过限制 ({max_mb:.1f} MB)")
        return ext

    def parse_bytes(self, filename: str, content_bytes: bytes) -> list[DocumentSection]:
        ext = self.validate(filename, content_bytes)
        if ext in {".txt", ".md"}:
            text = self._decode_text(content_bytes)
            return self._parse_markdown_or_text(filename, text)
        if ext == ".csv":
            text = self._decode_text(content_bytes)
            return self._parse_csv(filename, text)
        if ext == ".pdf":
            return self._parse_pdf(filename, content_bytes)
        if ext == ".docx":
            return self._parse_docx(filename, content_bytes)
        if ext == ".xlsx":
            return self._parse_xlsx(filename, content_bytes)
        raise DocumentParseError(f"无法处理的文件类型: {ext}")

    def parse_text(self, source_name: str, text: str) -> list[DocumentSection]:
        if not text.strip():
            raise DocumentParseError("输入的需求文本为空")
        return self._parse_markdown_or_text(source_name, text)

    @staticmethod
    def _decode_text(raw: bytes) -> str:
        for encoding in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
            try:
                return raw.decode(encoding)
            except UnicodeDecodeError:
                continue
        raise DocumentParseError("无法识别文本编码，请使用 UTF-8 编码")

    def _parse_markdown_or_text(self, filename: str, text: str) -> list[DocumentSection]:
        lines = text.splitlines()
        sections: list[DocumentSection] = []
        current_module = "核心模块"
        current_title = ""
        current_lines: list[str] = []
        start_line = 1

        heading_re = re.compile(r"^(#{1,4})\s+(.+?)\s*$")
        numbered_re = re.compile(r"^(\d+(?:\.\d+)*)[、.\s]+(.+?)\s*$")

        def flush(end_line: int) -> None:
            nonlocal current_lines
            body = "\n".join(line for line in current_lines if line.strip()).strip()
            if current_title and body:
                sections.append(
                    DocumentSection(
                        title=current_title[:200],
                        content=body,
                        source_file=filename,
                        source_location=f"L{start_line}-L{end_line}",
                        module_hint=current_module,
                    )
                )
            current_lines = []

        for idx, raw_line in enumerate(lines, start=1):
            stripped = raw_line.strip()
            heading_match = heading_re.match(stripped)
            if heading_match:
                level = len(heading_match.group(1))
                title = heading_match.group(2).strip()
                flush(idx - 1)
                if level == 1:
                    current_module = title[:80]
                    current_title = ""
                else:
                    if level == 2:
                        current_module = title[:80]
                    current_title = title
                    start_line = idx
                continue

            if not current_title:
                num_match = numbered_re.match(stripped)
                if num_match and len(stripped) <= 80:
                    current_title = num_match.group(2).strip()
                    start_line = idx
                    continue

            current_lines.append(raw_line)

        flush(len(lines))

        if not sections:
            chunks = [chunk.strip() for chunk in re.split(r"\n\s*\n", text) if chunk.strip()]
            for idx, chunk in enumerate(chunks, start=1):
                first_line = chunk.splitlines()[0].strip("#-* ").strip()
                sections.append(
                    DocumentSection(
                        title=(first_line[:80] or f"需求条目 {idx}"),
                        content=chunk,
                        source_file=filename,
                        source_location=f"段落 {idx}",
                        module_hint="核心模块",
                    )
                )
        return sections

    def _parse_csv(self, filename: str, text: str) -> list[DocumentSection]:
        reader = csv.DictReader(io.StringIO(text))
        sections: list[DocumentSection] = []
        for row_idx, row in enumerate(reader, start=2):
            cleaned = {
                (k or "").strip(): (v or "").strip() for k, v in row.items() if (v or "").strip()
            }
            if not cleaned:
                continue
            title = (
                cleaned.get("title")
                or cleaned.get("需求标题")
                or cleaned.get("功能点")
                or cleaned.get("名称")
                or next(iter(cleaned.values()))[:80]
            )
            module = cleaned.get("module") or cleaned.get("模块") or "核心模块"
            content = "\n".join(f"{k}: {v}" for k, v in cleaned.items())
            sections.append(
                DocumentSection(
                    title=title[:200],
                    content=content,
                    source_file=filename,
                    source_location=f"CSV 第 {row_idx} 行",
                    module_hint=module[:80],
                )
            )
        if not sections:
            raise DocumentParseError("CSV 文件未解析出有效需求行")
        return sections

    def _parse_pdf(self, filename: str, content_bytes: bytes) -> list[DocumentSection]:
        try:
            reader = PdfReader(io.BytesIO(content_bytes))
        except Exception as exc:
            raise DocumentParseError(f"PDF 解析失败: {exc}") from exc

        sections: list[DocumentSection] = []
        for page_idx, page in enumerate(reader.pages, start=1):
            page_text = (page.extract_text() or "").strip()
            if not page_text:
                continue
            sub_sections = self._parse_markdown_or_text(filename, page_text)
            for sec in sub_sections:
                sec.source_location = f"PDF 第 {page_idx} 页 ({sec.source_location})"
                sections.append(sec)
        if not sections:
            raise DocumentParseError("PDF 文件未提取到可读文本")
        return sections

    def _parse_docx(self, filename: str, content_bytes: bytes) -> list[DocumentSection]:
        try:
            doc = Document(io.BytesIO(content_bytes))
        except Exception as exc:
            raise DocumentParseError(f"DOCX 解析失败: {exc}") from exc

        sections: list[DocumentSection] = []
        current_title = ""
        current_module = "核心模块"
        buffer: list[str] = []
        start_para = 1

        def flush(end_para: int) -> None:
            nonlocal buffer
            body = "\n".join(buffer).strip()
            if current_title and body:
                sections.append(
                    DocumentSection(
                        title=current_title[:200],
                        content=body,
                        source_file=filename,
                        source_location=f"DOCX 段落 {start_para}-{end_para}",
                        module_hint=current_module,
                    )
                )
            buffer = []

        for idx, para in enumerate(doc.paragraphs, start=1):
            text = para.text.strip()
            if not text:
                continue
            style_name = (para.style.name if para.style else "") or ""
            if style_name.startswith("Heading"):
                flush(idx - 1)
                if "1" in style_name:
                    current_module = text[:80]
                current_title = text
                start_para = idx
            else:
                if not current_title:
                    current_title = text[:60]
                    start_para = idx
                buffer.append(text)
        flush(len(doc.paragraphs))

        for table_idx, table in enumerate(doc.tables, start=1):
            rows = [[cell.text.strip() for cell in row.cells] for row in table.rows]
            if len(rows) < 2:
                continue
            headers = rows[0]
            for r_idx, row in enumerate(rows[1:], start=2):
                pairs = [f"{h}: {v}" for h, v in zip(headers, row, strict=False) if h and v]
                if not pairs:
                    continue
                sections.append(
                    DocumentSection(
                        title=(row[0] or f"表格 {table_idx} 第 {r_idx} 行")[:200],
                        content="\n".join(pairs),
                        source_file=filename,
                        source_location=f"DOCX 表格 {table_idx} 第 {r_idx} 行",
                        module_hint=current_module,
                    )
                )

        if not sections:
            raise DocumentParseError("DOCX 文件未提取到有效内容")
        return sections

    def _parse_xlsx(self, filename: str, content_bytes: bytes) -> list[DocumentSection]:
        try:
            wb = load_workbook(io.BytesIO(content_bytes), read_only=True, data_only=True)
        except Exception as exc:
            raise DocumentParseError(f"XLSX 解析失败: {exc}") from exc

        sections: list[DocumentSection] = []
        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            rows = list(ws.iter_rows(values_only=True))
            if len(rows) < 2:
                continue
            headers = [str(h or "").strip() for h in rows[0]]
            for r_idx, row in enumerate(rows[1:], start=2):
                values = [str(v or "").strip() for v in row]
                pairs = {h: v for h, v in zip(headers, values, strict=False) if h and v}
                if not pairs:
                    continue
                title = (
                    pairs.get("title")
                    or pairs.get("需求标题")
                    or pairs.get("功能点")
                    or next(iter(pairs.values()))[:80]
                )
                module = pairs.get("module") or pairs.get("模块") or sheet_name
                sections.append(
                    DocumentSection(
                        title=title[:200],
                        content="\n".join(f"{k}: {v}" for k, v in pairs.items()),
                        source_file=filename,
                        source_location=f"Sheet[{sheet_name}] 第 {r_idx} 行",
                        module_hint=module[:80],
                    )
                )
        wb.close()
        if not sections:
            raise DocumentParseError("XLSX 文件未解析出有效数据行")
        return sections
