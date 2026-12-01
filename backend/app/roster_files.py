"""Bounded roster parsing and spreadsheet output; never evaluates formulas."""

import csv
import io
import re
import zipfile
from openpyxl import Workbook, load_workbook
from .errors import DomainValidationError

MAX_BYTES = 5 * 1024 * 1024
MAX_ROWS = 2000
ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
HEADERS = {
    "学号": "student_no",
    "姓名": "name",
    "行政班": "administrative_class",
    "教学班编号": "class_code",
    "教学班名称": "class_name",
}


def workbook_bytes(headers, rows):
    wb = Workbook()
    ws = wb.active
    ws.title = "学生名单"
    ws.append(headers)
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{chr(64+len(headers))}{max(1,len(rows)+1)}"
    for values in rows:
        for col, value in enumerate(values, 1):
            cell = ws.cell(ws.max_row + 1 if col == 1 else ws.max_row, col)
            cell.value = "" if value is None else str(value)
            cell.data_type = "s"
            cell.number_format = "@"
    from openpyxl.styles import Font, PatternFill

    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1554AD")
    for col in range(1, len(headers) + 1):
        ws.column_dimensions[chr(64 + col)].width = (
            24 if headers[col - 1] != "登录地址" else 38
        )
    for row in range(2, max(32, len(rows) + 2)):
        ws.cell(row, 1).number_format = "@"
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def parse_roster(filename, content, single_class):
    if len(content) > MAX_BYTES:
        raise DomainValidationError("FILE_TOO_LARGE", "名单文件最大为 5 MiB")
    if filename.lower().endswith(".xlsx"):
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                entries = archive.infolist()
                if (
                    len(entries) > 1000
                    or sum(i.file_size for i in entries) > 25 * 1024 * 1024
                ):
                    raise ValueError("解压后的工作簿过大")
                if any(
                    "vbaproject" in i.filename.lower()
                    or "externallinks/" in i.filename.lower()
                    for i in entries
                ):
                    raise ValueError("不允许宏或外部链接")
            wb = load_workbook(
                io.BytesIO(content), read_only=True, data_only=False, keep_links=False
            )
            if len(wb.sheetnames) != 1:
                raise ValueError("请使用仅含一张工作表的名单模板")
            ws = wb.active
            if ws.max_row and ws.max_row > MAX_ROWS + 1:
                # Templates may have styled empty cells; nonempty rows are bounded below.
                if ws.max_row > 10000:
                    raise ValueError("工作表行数过多")
            raw = []
            for index, cells in enumerate(ws.iter_rows(max_col=16), 1):
                if index > 10000:
                    raise ValueError("工作表行数过多")
                values = []
                for cell in cells:
                    value = cell.value
                    if cell.data_type == "f":
                        value = {"error": "不允许公式，请粘贴为文本值"}
                    elif value is not None and not isinstance(value, str):
                        value = {
                            "error": "请将学号及名单字段保存为文本，不能使用数值或日期"
                        }
                    values.append(value)
                raw.append(values)
            wb.close()
        except (ValueError, OSError, KeyError, zipfile.BadZipFile) as exc:
            raise DomainValidationError(
                "INVALID_XLSX", f"无法读取名单：{exc}"
            ) from None
    elif filename.lower().endswith(".csv"):
        try:
            content_text = content.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise DomainValidationError(
                "CSV_ENCODING", "请将 CSV 另存为 UTF-8 编码"
            ) from None
        raw = []
        try:
            for row in csv.reader(io.StringIO(content_text), strict=True):
                if len(row) > 16:
                    raise ValueError("列数过多")
                raw.append(row)
                if len(raw) > MAX_ROWS + 1:
                    raise ValueError("每批最多导入 2000 人")
        except (csv.Error, ValueError) as exc:
            raise DomainValidationError("INVALID_CSV", str(exc)) from None
    else:
        raise DomainValidationError("FILE_FORMAT", "仅支持 .xlsx 和 UTF-8 .csv 名单")
    if not raw:
        raise DomainValidationError("EMPTY_FILE", "名单为空")
    headers = [str(x or "").strip() for x in raw[0]]
    while headers and not headers[-1]:
        headers.pop()
    required = ["学号", "姓名"] + ([] if single_class else ["教学班编号", "教学班名称"])
    if (
        any(h not in headers for h in required)
        or len(set(headers)) != len(headers)
        or any(h not in HEADERS for h in headers)
    ):
        raise DomainValidationError(
            "INVALID_HEADERS", "请使用模板列名：" + "、".join(required + ["行政班"])
        )
    result = []
    for line, values in enumerate(raw[1:], 2):
        if not any(v not in (None, "") for v in values):
            continue
        errors = []
        row = {"line": line}
        for index, h in enumerate(headers):
            value = values[index] if index < len(values) else ""
            if isinstance(value, dict):
                errors.append(h + "：" + value["error"])
                value = ""
            value = str(value or "").strip()
            if value.startswith(("=", "+", "@")):
                errors.append(h + "：不允许公式或表达式")
            row[HEADERS[h]] = value
        if any(v not in (None, "") for v in values[len(headers) :]):
            errors.append("存在没有列名的数据")
        if not ID_PATTERN.fullmatch(row.get("student_no", "")):
            errors.append("学号不能为空，须为 1–64 位字母、数字、下划线或短横线")
        if re.fullmatch(r"\d+(?:\.\d+)?[Ee][+-]?\d+", row.get("student_no", "")):
            errors.append("学号不能使用科学计数法")
        if not 1 <= len(row.get("name", "")) <= 64:
            errors.append("姓名长度须为 1–64 字符")
        if len(row.get("administrative_class", "")) > 128:
            errors.append("行政班名称过长")
        if not single_class:
            if not ID_PATTERN.fullmatch(row.get("class_code", "")):
                errors.append("教学班编号格式不正确")
            if not 1 <= len(row.get("class_name", "")) <= 128:
                errors.append("教学班名称长度须为 1–128 字符")
        row["errors"] = errors
        result.append(row)
        if len(result) > MAX_ROWS:
            raise DomainValidationError("TOO_MANY_ROWS", "每批最多导入 2000 人")
    if not result:
        raise DomainValidationError("EMPTY_FILE", "没有学生数据")
    return result
