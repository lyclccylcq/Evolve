#!/usr/bin/env python3
"""Export the repository's requirements Markdown to an editable Word document.

Requires python-docx in a document-tool environment, not the backend runtime.
Supported source features: headings, paragraphs, bullets, tables, inline links,
bold text and code spans. The Markdown remains the maintained source.
"""
import argparse
import re
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.shared import Inches, Pt, RGBColor


def font(properties):
    fonts = properties.find(qn("w:rFonts"))
    if fonts is None:
        fonts = OxmlElement("w:rFonts")
        properties.insert(0, fonts)
    for attribute in list(fonts.attrib):
        if "Theme" in attribute:
            del fonts.attrib[attribute]
    for attribute in ("ascii", "hAnsi", "cs"):
        fonts.set(qn("w:" + attribute), "Times New Roman")
    fonts.set(qn("w:eastAsia"), "Songti SC")


def inline(paragraph, text):
    pattern = r"(\[[^\]]+\]\([^)]+\)|\*\*[^*]+\*\*|`[^`]+`)"
    for token in re.split(pattern, text):
        match = re.fullmatch(r"\[([^\]]+)\]\(([^)]+)\)", token)
        if match:
            label, url = match.groups()
            link = OxmlElement("w:hyperlink")
            link.set(qn("r:id"), paragraph.part.relate_to(url, RT.HYPERLINK, is_external=True))
            run = OxmlElement("w:r")
            properties = OxmlElement("w:rPr")
            font(properties)
            color = OxmlElement("w:color")
            color.set(qn("w:val"), "1F4E79")
            properties.append(color)
            underline = OxmlElement("w:u")
            underline.set(qn("w:val"), "single")
            properties.append(underline)
            run.append(properties)
            value = OxmlElement("w:t")
            value.text = label
            run.append(value)
            link.append(run)
            paragraph._p.append(link)
        elif token.startswith("**") and token.endswith("**"):
            paragraph.add_run(token[2:-2]).bold = True
        elif token.startswith("`") and token.endswith("`"):
            paragraph.add_run(token[1:-1])
        else:
            paragraph.add_run(token)


def configure(document, version):
    section = document.sections[0]
    section.page_width = Inches(8.5)
    section.page_height = Inches(11)
    section.top_margin = section.bottom_margin = Inches(1)
    section.left_margin = section.right_margin = Inches(1)
    section.header_distance = section.footer_distance = Inches(0.45)
    for name in ("Normal", "Title", "Subtitle", "Heading 1", "Heading 2", "Heading 3", "List Bullet", "Header", "Footer"):
        style = document.styles[name]
        style.font.name = "Times New Roman"
        style.font.size = Pt(12)
        style.font.color.rgb = RGBColor(0, 0, 0)
        font(style.element.get_or_add_rPr())
        style.paragraph_format.line_spacing = 1.1
        style.paragraph_format.space_before = Pt(0)
        style.paragraph_format.space_after = Pt(6)
        style.paragraph_format.widow_control = True
    document.styles["Title"].font.size = Pt(18)
    document.styles["Title"].font.bold = True
    document.styles["Title"].paragraph_format.space_after = Pt(12)
    for border in document.styles["Title"].element.xpath("./w:pPr/w:pBdr/w:bottom"):
        border.set(qn("w:val"), "nil")
    for name, size in [("Heading 1", 15), ("Heading 2", 13), ("Heading 3", 12)]:
        style = document.styles[name]
        style.font.size = Pt(size)
        style.font.bold = True
        style.paragraph_format.space_before = Pt(12)
        style.paragraph_format.keep_with_next = True
    document.styles["List Bullet"].paragraph_format.left_indent = Inches(0.18)
    document.styles["List Bullet"].paragraph_format.first_line_indent = Inches(-0.12)
    document.styles["Header"].font.size = Pt(9)
    document.styles["Footer"].font.size = Pt(9)
    header = section.header.paragraphs[0]
    header.text = "Evolve 产品需求与更新计划"
    header.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    footer = section.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    footer.add_run("需求基线 " + version + "    第 ")
    for field_name, after in [("PAGE", " 页，共 "), ("NUMPAGES", " 页")]:
        field = OxmlElement("w:fldSimple")
        field.set(qn("w:instr"), field_name)
        footer._p.append(field)
        footer.add_run(after)
    properties = document.core_properties
    properties.title = "Evolve 产品需求与更新计划"
    properties.subject = "1.18 至 1.22 的需求、依赖和验收基线"
    properties.author = "Evolve 项目"
    properties.keywords = "Evolve, 产品需求, 更新计划, 1.18, 1.19, 1.20, 1.21, 1.22"


def table(document, rows):
    count = len(rows[0])
    item = document.add_table(rows=1, cols=count)
    item.alignment = WD_TABLE_ALIGNMENT.CENTER
    item.autofit = False
    header = rows[0]
    if header[0] == "版本" and count == 4:
        widths = [0.55, 0.55, 2.45, 2.95]
    elif header[0] == "范围":
        widths = [0.85, 2.75, 2.9]
    elif header[0] == "编号":
        widths = [0.65, 3.35, 1.35, 1.15]
    else:
        widths = [0.65, 3.25, 2.6]
    assert len(widths) == count and abs(sum(widths) - 6.5) < 0.01
    for column, width in zip(item.columns, widths):
        column.width = Inches(width)
    properties = item._tbl.tblPr
    borders = OxmlElement("w:tblBorders")
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        border = OxmlElement("w:" + side)
        for key, value in (("val", "single"), ("sz", "4"), ("color", "D9D9D9")):
            border.set(qn("w:" + key), value)
        borders.append(border)
    properties.append(borders)
    for row_number, values in enumerate(rows):
        row = item.rows[0] if row_number == 0 else item.add_row()
        row_properties = row._tr.get_or_add_trPr()
        row_properties.append(OxmlElement("w:cantSplit"))
        if row_number == 0:
            row_properties.append(OxmlElement("w:tblHeader"))
        for cell, value, width in zip(row.cells, values, widths):
            cell.width = Inches(width)
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.TOP
            cell_properties = cell._tc.get_or_add_tcPr()
            margins = OxmlElement("w:tcMar")
            for side, amount in (("top", "75"), ("bottom", "75"), ("left", "70"), ("right", "70")):
                edge = OxmlElement("w:" + side)
                edge.set(qn("w:w"), amount)
                edge.set(qn("w:type"), "dxa")
                margins.append(edge)
            cell_properties.append(margins)
            if row_number == 0:
                shading = OxmlElement("w:shd")
                shading.set(qn("w:fill"), "EFEFEF")
                cell_properties.append(shading)
            paragraph = cell.paragraphs[0]
            paragraph.paragraph_format.space_after = Pt(3)
            paragraph.paragraph_format.keep_with_next = row_number == 0
            inline(paragraph, value)
            for run in paragraph.runs:
                run.font.size = Pt(10.5)
                if row_number == 0:
                    run.bold = True
    document.add_paragraph().paragraph_format.space_after = Pt(0)


def build(source, output):
    text = source.read_text(encoding="utf-8")
    version = re.search(r"^文档版本：(.+)$", text, re.MULTILINE)
    if version is None:
        raise ValueError("The source must declare 文档版本 before export")
    document = Document()
    configure(document, version.group(1).strip())
    lines = text.splitlines()
    position = 0
    while position < len(lines):
        line = lines[position].strip()
        if not line:
            position += 1
            continue
        if line.startswith("|"):
            rows = []
            while position < len(lines) and lines[position].strip().startswith("|"):
                cells = [c.strip() for c in lines[position].strip().strip("|").split("|")]
                if not all(re.fullmatch(r":?-+:?", c) for c in cells):
                    rows.append(cells)
                position += 1
            table(document, rows)
            continue
        match = re.match(r"^(#{1,4})\s+(.+)$", line)
        if match:
            level = len(match.group(1))
            paragraph = document.add_paragraph(style="Title" if level == 1 else f"Heading {level - 1}")
            inline(paragraph, match.group(2))
        elif line.startswith("- "):
            inline(document.add_paragraph(style="List Bullet"), line[2:])
        else:
            inline(document.add_paragraph(), line)
        position += 1
    output.parent.mkdir(parents=True, exist_ok=True)
    document.save(output)
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    print(build(args.source, args.output))


if __name__ == "__main__":
    main()
