#!/usr/bin/env python3
"""Build the classroom note template for EXP01."""
from pathlib import Path

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "frontend/public/course-assets/EXP01-report-template.docx"
BLUE = "244A73"
PALE = "EAF2FA"
BORDER = "D9D9D9"


def set_cell_fill(cell, color: str) -> None:
    props = cell._tc.get_or_add_tcPr()
    shade = props.find(qn("w:shd"))
    if shade is None:
        shade = OxmlElement("w:shd")
        props.append(shade)
    shade.set(qn("w:fill"), color)


def set_cell_margins(cell, top=110, start=120, bottom=110, end=120) -> None:
    props = cell._tc.get_or_add_tcPr()
    margins = props.first_child_found_in("w:tcMar")
    if margins is None:
        margins = OxmlElement("w:tcMar")
        props.append(margins)
    for edge, value in (("top", top), ("start", start), ("bottom", bottom), ("end", end)):
        item = margins.find(qn(f"w:{edge}"))
        if item is None:
            item = OxmlElement(f"w:{edge}")
            margins.append(item)
        item.set(qn("w:w"), str(value))
        item.set(qn("w:type"), "dxa")


def style_table(table, header=True, widths=None) -> None:
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    props = table._tbl.tblPr
    borders = props.first_child_found_in("w:tblBorders")
    if borders is None:
        borders = OxmlElement("w:tblBorders")
        props.append(borders)
    for name in ("top", "left", "bottom", "right", "insideH", "insideV"):
        edge = OxmlElement(f"w:{name}")
        edge.set(qn("w:val"), "single")
        edge.set(qn("w:sz"), "5")
        edge.set(qn("w:color"), BORDER)
        borders.append(edge)
    for row_index, row in enumerate(table.rows):
        for col_index, cell in enumerate(row.cells):
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            set_cell_margins(cell)
            if widths:
                cell.width = Cm(widths[col_index])
            for paragraph in cell.paragraphs:
                paragraph.paragraph_format.space_after = Pt(0)
                paragraph.paragraph_format.line_spacing = 1.15
                if col_index in (0, 2) or (header and row_index == 0):
                    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
                for run in paragraph.runs:
                    run.font.size = Pt(9.5)
            if header and row_index == 0:
                set_cell_fill(cell, BLUE)
                for run in cell.paragraphs[0].runs:
                    run.font.color.rgb = RGBColor(255, 255, 255)
                    run.bold = True
            elif row_index % 2 == 0:
                set_cell_fill(cell, "F7FAFD")


def set_repeat_table_header(row) -> None:
    props = row._tr.get_or_add_trPr()
    marker = OxmlElement("w:tblHeader")
    marker.set(qn("w:val"), "true")
    props.append(marker)


def add_heading(doc, text: str, level: int = 1) -> None:
    paragraph = doc.add_heading(text, level=level)
    paragraph.paragraph_format.keep_with_next = True


def add_blank_lines(doc, count: int) -> None:
    for _ in range(count):
        p = doc.add_paragraph("________________________________________________________________________________")
        p.paragraph_format.space_after = Pt(5)
        p.runs[0].font.color.rgb = RGBColor(150, 158, 168)
        p.runs[0].font.size = Pt(9)


def build() -> None:
    doc = Document()
    section = doc.sections[0]
    section.page_width, section.page_height = Cm(21), Cm(29.7)
    section.top_margin, section.bottom_margin = Cm(1.8), Cm(1.8)
    section.left_margin, section.right_margin = Cm(1.8), Cm(1.8)
    section.header_distance, section.footer_distance = Cm(0.8), Cm(0.8)

    styles = doc.styles
    normal = styles["Normal"]
    normal.font.name = "Noto Sans CJK SC"
    normal._element.rPr.rFonts.set(qn("w:eastAsia"), "Noto Sans CJK SC")
    normal.font.size = Pt(10.5)
    normal.paragraph_format.space_after = Pt(7)
    normal.paragraph_format.line_spacing = 1.35
    for name, size in (("Title", 22), ("Heading 1", 15), ("Heading 2", 12)):
        style = styles[name]
        style.font.name = "Noto Sans CJK SC"
        style._element.rPr.rFonts.set(qn("w:eastAsia"), "Noto Sans CJK SC")
        style.font.color.rgb = RGBColor(0, 0, 0)
        style.font.size = Pt(size)
        style.font.bold = True
        style.paragraph_format.space_before = Pt(14 if name != "Title" else 0)
        style.paragraph_format.space_after = Pt(7)

    title = doc.add_paragraph(style="Title")
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title.add_run("实验一 传感器安装启动试验报告")
    subtitle = doc.add_paragraph("安装检查  设备通信  数据采集")
    subtitle.alignment = WD_ALIGN_PARAGRAPH.CENTER
    subtitle.runs[0].font.size = Pt(11)
    subtitle.runs[0].font.color.rgb = RGBColor(78, 89, 104)
    subtitle.paragraph_format.space_after = Pt(18)

    intro = doc.add_paragraph()
    intro.add_run("使用说明  ").bold = True
    intro.add_run("本模板用于课堂记录和补充分析。平台生成的正式报告会自动写入后台实测结果、证据编号和评分，无需手工抄写系统已经采集的数据。")

    add_heading(doc, "基本信息")
    info = doc.add_table(rows=3, cols=4)
    values = (("姓名", "", "学号", ""), ("教学班", "", "教学车编号", ""), ("实验日期", "", "指导教师", ""))
    for row, values_row in zip(info.rows, values):
        for cell, value in zip(row.cells, values_row):
            cell.text = value
    style_table(info, header=False, widths=[2.4, 6.1, 2.4, 6.1])
    for row in info.rows:
        set_cell_fill(row.cells[0], PALE)
        set_cell_fill(row.cells[2], PALE)
        for index in (0, 2):
            row.cells[index].paragraphs[0].runs[0].bold = True

    add_heading(doc, "一 实验目的")
    objectives = (
        "认识相机、激光雷达、IMU、GNSS RTK 和 CAN 等车载传感器。",
        "掌握设备供电、接口、ROS 2 话题、数据频率和数据时效的检查方法。",
        "掌握 rosbag2 MCAP 数据采集、命名和完整性验证规范。",
    )
    for text in objectives:
        doc.add_paragraph(text, style="List Number")

    add_heading(doc, "二 实验设备与连接关系")
    doc.add_paragraph("记录教学车、计算平台、相机 Hub、网卡、串口、CAN 和各传感器的连接关系。")
    add_blank_lines(doc, 3)

    add_heading(doc, "三 实验过程")
    add_heading(doc, "3.1 传感器安装检查", 2)
    checklist = doc.add_table(rows=1, cols=3)
    for cell, text in zip(checklist.rows[0].cells, ("检查项目", "结果", "观察记录")):
        cell.text = text
    items = ("相机方向与镜头遮挡", "激光雷达固定与视窗", "GNSS RTK 天线", "IMU 固定与坐标方向", "网线 串口 CAN 线束", "供电 接地与安全驻车")
    for item in items:
        cells = checklist.add_row().cells
        cells[0].text, cells[1].text, cells[2].text = item, "□ 正常  □ 异常", ""
    style_table(checklist, widths=[5.3, 4.1, 8.0])
    set_repeat_table_header(checklist.rows[0])

    add_heading(doc, "3.2 设备通信检查", 2)
    doc.add_paragraph("相机记录 Hub 原生采集帧率、原始分辨率和网页预览分辨率；其他设备记录 ROS 2 话题实测结果。")
    communication = doc.add_table(rows=1, cols=6)
    for cell, text in zip(communication.rows[0].cells, ("传感器", "数据来源", "状态", "实测频率", "数据时效", "结果")):
        cell.text = text
    for name in ("相机 0", "相机 1", "相机 2", "相机 3", "激光雷达", "IMU", "GNSS RTK", "CAN"):
        cells = communication.add_row().cells
        cells[0].text = name
        for cell in cells[1:]:
            cell.text = ""
    style_table(communication, widths=[3.0, 4.2, 2.2, 3.0, 3.0, 2.0])
    set_repeat_table_header(communication.rows[0])

    add_heading(doc, "3.3 数据采集与验证", 2)
    capture = doc.add_table(rows=4, cols=4)
    fields = (("数据集名称", "", "采集时长", ""), ("存储格式", "MCAP SQLite3", "文件大小", ""), ("必需 Topic", "", "服务端验证", ""), ("异常与处理", "", "Evidence ID", ""))
    for row, values_row in zip(capture.rows, fields):
        for cell, value in zip(row.cells, values_row):
            cell.text = value
    style_table(capture, header=False, widths=[2.7, 6.0, 2.7, 6.0])
    for row in capture.rows:
        for index in (0, 2):
            set_cell_fill(row.cells[index], PALE)
            row.cells[index].paragraphs[0].runs[0].bold = True

    add_heading(doc, "四 实验结果与分析")
    for question in (
        "1. 本次实验接入了哪些类型的传感器？分别采用什么数据接口？",
        "2. LiDAR Topic 存在但没有点云时，应检查哪些环节？",
    ):
        paragraph = doc.add_paragraph()
        paragraph.add_run(question).bold = True
        add_blank_lines(doc, 3)

    add_heading(doc, "五 实验总结")
    doc.add_paragraph("总结本次安装、通信和采集过程中的异常、处理方法与学习收获。")
    add_blank_lines(doc, 5)

    add_heading(doc, "六 教师评价")
    teacher = doc.add_table(rows=3, cols=2)
    teacher.rows[0].cells[0].text, teacher.rows[0].cells[1].text = "评分", "______ / 100"
    teacher.rows[1].cells[0].text, teacher.rows[1].cells[1].text = "评语", "\n\n\n"
    teacher.rows[2].cells[0].text, teacher.rows[2].cells[1].text = "签名与日期", "教师签名：________________    日期：________________"
    style_table(teacher, header=False, widths=[3.0, 14.4])
    for row in teacher.rows:
        set_cell_fill(row.cells[0], PALE)
        row.cells[0].paragraphs[0].runs[0].bold = True

    footer = section.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    footer.add_run("EXP01 传感器安装启动试验")
    footer.runs[0].font.size = Pt(8.5)
    footer.runs[0].font.color.rgb = RGBColor(100, 110, 122)

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    doc.save(OUTPUT)
    print(OUTPUT)


if __name__ == "__main__":
    build()
