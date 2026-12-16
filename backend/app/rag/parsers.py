import csv
import io
import re
from dataclasses import dataclass
from pathlib import Path

import fitz
from bs4 import BeautifulSoup
from docx import Document
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph
from openpyxl import load_workbook
from pptx import Presentation

OCR = "未检测到文本层，暂不支持 OCR"
TYPES = {
    ".pdf": {"application/pdf"},
    ".docx": {"application/vnd.openxmlformats-officedocument.wordprocessingml.document"},
    ".md": {"text/markdown", "text/plain", "text/x-markdown"},
    ".txt": {"text/plain"},
    ".html": {"text/html", "application/xhtml+xml"},
    ".htm": {"text/html", "application/xhtml+xml"},
    ".csv": {"text/csv", "application/csv", "text/plain", "application/vnd.ms-excel"},
    ".xlsx": {"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"},
    ".pptx": {"application/vnd.openxmlformats-officedocument.presentationml.presentation"},
}


class ParseError(Exception):
    def __init__(self, message):
        super().__init__(message)
        self.message = message


@dataclass(frozen=True)
class Block:
    kind: str
    text: str
    page: int | None = None
    section: str = ""
    level: int = 0


@dataclass(frozen=True)
class Parsed:
    blocks: list
    page_count: int
    title: str


def sanitize_filename(filename):
    name = str(filename or "").replace("\\", "/").split("/")[-1]
    name = "".join(char for char in name if char.isprintable() and char not in '<>:"|?*')
    name = name.strip().strip(".")
    return (name or "file")[:180]


def check_upload(filename, content_type, size, limit_bytes):
    cleaned = sanitize_filename(filename)
    suffix = Path(cleaned).suffix.lower()
    if suffix not in TYPES:
        raise ParseError("不支持的文件类型")
    mime = (content_type or "").split(";", 1)[0].strip().lower()
    if mime not in TYPES[suffix]:
        raise ParseError("文件类型与扩展名不一致")
    if size > limit_bytes:
        raise ParseError("文件超过大小限制")
    return cleaned


def decode_text(data):
    for encoding in ("utf-8-sig", "utf-8", "gbk"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _rows(header, rows):
    lines = []
    for row in rows:
        pairs = []
        for index, value in enumerate(row):
            key = header[index] if index < len(header) else ""
            key = "" if key is None else str(key).strip()
            shown = "" if value is None else str(value).strip()
            if key or shown:
                pairs.append(f"{key}: {shown}")
        if pairs:
            lines.append("\n".join(pairs))
    return "\n".join(lines)


def _pdf(data):
    doc = fitz.open(stream=data, filetype="pdf")
    blocks = []
    try:
        for number, page in enumerate(doc, start=1):
            tables = list(page.find_tables().tables)
            covered = [fitz.Rect(table.bbox) for table in tables]
            for table in tables:
                extracted = table.extract() or []
                if not extracted:
                    continue
                header = [cell or "" for cell in extracted[0]]
                text = _rows(header, extracted[1:])
                if text.strip():
                    blocks.append(Block("table", text, page=number))
            for item in page.get_text("blocks"):
                if len(item) < 7 or item[6] != 0:
                    continue
                rect = fitz.Rect(item[:4])
                if any(zone.intersects(rect) and zone.get_area() > 0 for zone in covered):
                    continue
                text = str(item[4]).strip()
                if text:
                    blocks.append(Block("paragraph", text, page=number))
        if not any(block.text.strip() for block in blocks):
            raise ParseError(OCR)
        return blocks, doc.page_count
    finally:
        doc.close()


def _heading_level(style):
    match = re.search(r"(\d+)$", style or "")
    if style and style.startswith(("Heading", "标题")) and match:
        return int(match.group(1))
    return 0


def _docx(data):
    doc = Document(io.BytesIO(data))
    blocks = []
    section = ""
    for child in doc.element.body.iterchildren():
        if child.tag == qn("w:p"):
            paragraph = Paragraph(child, doc)
            text = paragraph.text.strip()
            if not text:
                continue
            level = _heading_level(paragraph.style.name if paragraph.style is not None else "")
            if level:
                section = text
                blocks.append(Block("heading", text, section=section, level=level))
            else:
                blocks.append(Block("paragraph", text, section=section))
        elif child.tag == qn("w:tbl"):
            table = Table(child, doc)
            rows = [[cell.text.strip() for cell in row.cells] for row in table.rows]
            if rows:
                text = _rows(rows[0], rows[1:])
                if text.strip():
                    blocks.append(Block("table", text, section=section))
    return blocks, 1


def _xlsx(data):
    book = load_workbook(io.BytesIO(data), data_only=True, read_only=True)
    blocks = []
    try:
        for sheet in book.worksheets:
            rows = [list(row) for row in sheet.iter_rows(values_only=True) if any(cell is not None for cell in row)]
            if len(rows) < 2:
                continue
            header = ["" if cell is None else str(cell) for cell in rows[0]]
            text = _rows(header, rows[1:])
            if text.strip():
                blocks.append(Block("table", text, section=sheet.title or ""))
    finally:
        book.close()
    return blocks, 1


def _csv(data):
    rows = [row for row in csv.reader(io.StringIO(decode_text(data))) if any(cell.strip() for cell in row)]
    if len(rows) < 2:
        return [], 1
    return [Block("table", _rows(rows[0], rows[1:]))], 1


def _pptx(data):
    deck = Presentation(io.BytesIO(data))
    blocks = []
    for number, slide in enumerate(deck.slides, start=1):
        title = slide.shapes.title.text.strip() if slide.shapes.title is not None else ""
        body = []
        for shape in slide.shapes:
            if not getattr(shape, "has_text_frame", False):
                continue
            if slide.shapes.title is not None and shape == slide.shapes.title:
                continue
            text = shape.text_frame.text.strip()
            if text:
                body.append(text)
        notes = ""
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame:
            notes = slide.notes_slide.notes_text_frame.text.strip()
        text = "\n".join(part for part in (title, *body, notes) if part)
        if text:
            blocks.append(Block("slide", text, page=number, section=title or f"第{number}页"))
    return blocks, len(deck.slides) or 1


def _markdown(data):
    lines = decode_text(data).splitlines()
    blocks = []
    stack = []
    index = 0
    while index < len(lines):
        line = lines[index]
        if line.startswith("```"):
            fenced = [line]
            index += 1
            while index < len(lines) and not lines[index].startswith("```"):
                fenced.append(lines[index])
                index += 1
            if index < len(lines):
                fenced.append(lines[index])
                index += 1
            blocks.append(Block("code", "\n".join(fenced), section=" > ".join(item[1] for item in stack)))
            continue
        if line.startswith("#"):
            marks = len(line) - len(line.lstrip("#"))
            title = line[marks:].strip()
            stack = [item for item in stack if item[0] < marks]
            stack.append((marks, title))
            blocks.append(Block("heading", title, section=" > ".join(item[1] for item in stack), level=marks))
            index += 1
            continue
        if not line.strip():
            index += 1
            continue
        paragraph = []
        while index < len(lines) and lines[index].strip() and not lines[index].startswith(("#", "```")):
            paragraph.append(lines[index])
            index += 1
        blocks.append(Block("paragraph", "\n".join(paragraph), section=" > ".join(item[1] for item in stack)))
    return blocks, 1


def _html(data):
    soup = BeautifulSoup(data, "html.parser")
    for tag in soup.find_all(["script", "style", "nav", "noscript"]):
        tag.decompose()
    root = soup.find("article") or soup.body or soup
    blocks = []
    section = ""
    for node in root.find_all(["h1", "h2", "h3", "h4", "h5", "h6", "p", "li"]):
        text = node.get_text(" ", strip=True)
        if not text:
            continue
        if node.name.startswith("h"):
            section = text
            blocks.append(Block("heading", text, section=section, level=int(node.name[1])))
        else:
            blocks.append(Block("paragraph", text, section=section))
    return blocks, 1


def _txt(data):
    return [Block("paragraph", decode_text(data).strip(), section="正文")], 1


READERS = {
    ".pdf": _pdf,
    ".docx": _docx,
    ".xlsx": _xlsx,
    ".csv": _csv,
    ".pptx": _pptx,
    ".md": _markdown,
    ".html": _html,
    ".htm": _html,
    ".txt": _txt,
}


def parse_bytes(filename, data):
    suffix = Path(sanitize_filename(filename)).suffix.lower()
    reader = READERS.get(suffix)
    if reader is None:
        raise ParseError("不支持的文件类型")
    blocks, pages = reader(data)
    if not any(block.text.strip() for block in blocks):
        raise ParseError(OCR if suffix == ".pdf" else "没有可索引的文本")
    title = Path(sanitize_filename(filename)).stem or "未命名"
    return Parsed(blocks, pages, title)
