"""Unit tests for multi-format DocumentParser."""

from __future__ import annotations

import io

import pytest
from docx import Document
from openpyxl import Workbook

from ai_testcase_generator.infrastructure.document_parser import (
    DocumentParseError,
    DocumentParser,
)


def test_parse_markdown_extracts_sections_with_traceability() -> None:
    parser = DocumentParser()
    md = (
        "# 订单模块\n"
        "## 创建订单\n"
        "- 前置条件：用户已登录且库存充足\n"
        "- 业务规则：提交商品列表和收货地址后生成待支付订单\n"
        "- 业务约束：单笔订单商品数量不超过 50 件\n"
    ).encode()

    sections = parser.parse_bytes("order.md", md)
    assert len(sections) == 1
    assert sections[0].title == "创建订单"
    assert sections[0].source_file == "order.md"
    assert sections[0].source_location.startswith("L")


def test_parse_csv_extracts_rows() -> None:
    parser = DocumentParser()
    csv_data = "模块,需求标题,描述\n支付,微信支付,支持扫码支付且超时自动关闭\n".encode()
    sections = parser.parse_bytes("reqs.csv", csv_data)
    assert len(sections) == 1
    assert sections[0].title == "微信支付"
    assert sections[0].module_hint == "支付"


def test_parse_docx_extracts_headings_and_paragraphs() -> None:
    doc = Document()
    doc.add_heading("账户中心", level=1)
    doc.add_heading("修改密码", level=2)
    doc.add_paragraph("旧密码校验通过后允许修改，新密码长度 8-20 位。")
    buf = io.BytesIO()
    doc.save(buf)

    parser = DocumentParser()
    sections = parser.parse_bytes("account.docx", buf.getvalue())
    assert len(sections) == 1
    assert "修改密码" in sections[0].title
    assert "DOCX" in sections[0].source_location


def test_parse_xlsx_extracts_sheet_rows() -> None:
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "用户需求"
    ws.append(["模块", "需求标题", "业务约束"])
    ws.append(["登录", "短信登录", "验证码5分钟内有效"])
    buf = io.BytesIO()
    wb.save(buf)

    parser = DocumentParser()
    sections = parser.parse_bytes("reqs.xlsx", buf.getvalue())
    assert len(sections) == 1
    assert sections[0].title == "短信登录"
    assert "Sheet[用户需求]" in sections[0].source_location


def test_reject_unsupported_extension_and_oversized_file() -> None:
    parser = DocumentParser(max_size_bytes=16)
    with pytest.raises(DocumentParseError, match="不支持的文件格式"):
        parser.parse_bytes("malware.exe", b"hello")
    with pytest.raises(DocumentParseError, match="文件大小超过限制"):
        parser.parse_bytes("big.txt", b"x" * 32)
