"""Export service supporting JSON, CSV (UTF-8 BOM), and styled Excel (.xlsx)."""

from __future__ import annotations

import csv
import io
import json
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

from ai_testcase_generator.infrastructure.database import TestCaseORM

_HEADERS = [
    ("case_id", "用例 ID"),
    ("requirement_id", "需求 ID"),
    ("test_point_id", "测试点 ID"),
    ("title", "用例标题"),
    ("module", "所属模块"),
    ("case_type", "用例类型"),
    ("priority", "优先级"),
    ("review_status", "审核状态"),
    ("automation_status", "自动化状态"),
    ("preconditions", "前置条件"),
    ("test_data", "测试数据"),
    ("steps", "测试步骤"),
    ("expected_result", "预期结果"),
    ("tags", "标签"),
    ("source", "生成来源"),
    ("version", "版本"),
]


class ExportService:
    """Exports structured test cases into JSON, CSV, and Excel formats."""

    @staticmethod
    def _serialize_case(tc: TestCaseORM) -> dict[str, Any]:
        return {
            "case_id": tc.case_id,
            "requirement_id": tc.requirement_id,
            "test_point_id": tc.test_point_id or "",
            "title": tc.title,
            "module": tc.module,
            "case_type": tc.case_type,
            "priority": tc.priority,
            "review_status": tc.review_status,
            "automation_status": tc.automation_status,
            "preconditions": tc.preconditions,
            "test_data": tc.test_data,
            "steps": tc.steps,
            "expected_result": tc.expected_result,
            "tags": tc.tags,
            "source": tc.source,
            "version": tc.version,
            "created_at": tc.created_at.isoformat(),
        }

    @classmethod
    def to_json_bytes(cls, cases: list[TestCaseORM]) -> bytes:
        payload = [cls._serialize_case(tc) for tc in cases]
        return json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")

    @classmethod
    def to_csv_bytes(cls, cases: list[TestCaseORM]) -> bytes:
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow([label for _, label in _HEADERS])
        for tc in cases:
            writer.writerow(
                [
                    tc.case_id,
                    tc.requirement_id,
                    tc.test_point_id or "",
                    tc.title,
                    tc.module,
                    tc.case_type,
                    tc.priority,
                    tc.review_status,
                    tc.automation_status,
                    "\n".join(tc.preconditions),
                    json.dumps(tc.test_data, ensure_ascii=False),
                    "\n".join(f"{i}. {s}" for i, s in enumerate(tc.steps, start=1)),
                    tc.expected_result,
                    ", ".join(tc.tags),
                    tc.source,
                    f"v{tc.version}",
                ]
            )
        # UTF-8 with BOM so Microsoft Excel renders Chinese properly
        return output.getvalue().encode("utf-8-sig")

    @classmethod
    def to_excel_bytes(cls, cases: list[TestCaseORM]) -> bytes:
        wb = Workbook()
        ws = wb.active
        assert ws is not None
        ws.title = "TestCases"

        header_fill = PatternFill(start_color="1E3A5F", end_color="1E3A5F", fill_type="solid")
        header_font = Font(color="FFFFFF", bold=True, size=11)

        ws.append([label for _, label in _HEADERS])
        for col_idx in range(1, len(_HEADERS) + 1):
            cell = ws.cell(row=1, column=col_idx)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center", vertical="center")

        for tc in cases:
            ws.append(
                [
                    tc.case_id,
                    tc.requirement_id,
                    tc.test_point_id or "",
                    tc.title,
                    tc.module,
                    tc.case_type,
                    tc.priority,
                    tc.review_status,
                    tc.automation_status,
                    "\n".join(tc.preconditions),
                    json.dumps(tc.test_data, ensure_ascii=False),
                    "\n".join(f"{i}. {s}" for i, s in enumerate(tc.steps, start=1)),
                    tc.expected_result,
                    ", ".join(tc.tags),
                    tc.source,
                    f"v{tc.version}",
                ]
            )

        widths = [16, 16, 16, 32, 16, 12, 10, 16, 14, 28, 30, 42, 36, 22, 18, 8]
        for idx, width in enumerate(widths, start=1):
            col_letter = ws.cell(row=1, column=idx).column_letter
            ws.column_dimensions[col_letter].width = width

        for row in ws.iter_rows(min_row=2, max_row=ws.max_row):
            for cell in row:
                cell.alignment = Alignment(vertical="top", wrap_text=True)

        ws.freeze_panes = "A2"
        buffer = io.BytesIO()
        wb.save(buffer)
        return buffer.getvalue()
