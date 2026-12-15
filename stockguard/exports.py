"""Dependency-free PDF and XLSX report renderers."""

from html import escape
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile


def _flat_summary(summary):
    result = []
    for key, value in (summary or {}).items():
        if isinstance(value, dict):
            for child, amount in value.items():
                result.append((f"{key.replace('_', ' ').title()} · {child}", amount))
        elif isinstance(value, (str, int, float)):
            result.append((key.replace("_", " ").title(), value))
    return result


def _display(value):
    if value is None:
        return "-"
    if isinstance(value, float):
        return f"{value:,.3f}".rstrip("0").rstrip(".")
    if isinstance(value, int):
        return f"{value:,}".replace(",", ".")
    return str(value)


def _pdf_literal(value):
    return str(value).replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)").replace("\n", " ")


def render_pdf(title, outlet, period, shift, creator, generated_at, rows, summary):
    """Render a compact landscape company report as a standalone PDF document."""
    rows = list(rows or [])
    columns = list(rows[0].keys()) if rows else ["Informasi"]
    columns = columns[:7]
    pages = []
    row_pages = [rows[i:i + 18] for i in range(0, len(rows), 18)] or [[]]
    for page_index, page_rows in enumerate(row_pages):
        stream = bytearray()

        def line(x1, y1, x2, y2, gray="0.82"):
            stream.extend(f"{gray} G {x1} {y1} m {x2} {y2} l S 0 G\n".encode("ascii"))

        def text(x, y, value, size=9, bold=False):
            font = "F2" if bold else "F1"
            safe = _pdf_literal(value)
            stream.extend(f"BT /{font} {size} Tf {x} {y} Td ({safe}) Tj ET\n".encode("cp1252", "replace"))

        text(40, 554, "STOCKGUARD", 9, True)
        text(40, 527, title, 19, True)
        text(40, 507, f"Outlet: {outlet or 'Semua Outlet'}", 10)
        text(330, 507, f"Periode: {period or '-'}", 10)
        text(650, 507, f"Shift: {shift or 'Semua Shift'}", 10)
        text(40, 488, f"Dibuat oleh: {creator or '-'}", 9)
        text(330, 488, f"Waktu pembuatan: {generated_at or '-'}", 9)
        line(40, 476, 802, 476, "0.45")
        y = 455
        if page_index == 0:
            text(40, y, "RINGKASAN", 10, True)
            y -= 18
            summary_items = _flat_summary(summary)
            displayed_summary = summary_items[:20]
            for index, (key, value) in enumerate(displayed_summary):
                column_x = 40 + (index % 4) * 190
                row_y = y - (index // 4) * 17
                text(column_x, row_y, f"{key}: {_display(value)}", 8)
            summary_rows = max(1, (len(displayed_summary) + 3) // 4)
            y -= summary_rows * 17 + 13
        line(40, y, 802, y, "0.45")
        y -= 17
        available = 762
        col_width = available / max(1, len(columns))
        for index, name in enumerate(columns):
            text(42 + index * col_width, y, str(name).replace("_", " ").title()[:25], 8, True)
        y -= 7
        line(40, y, 802, y)
        y -= 14
        if not page_rows:
            text(42, y, "Tidak ada data pada filter periode ini.", 9)
        for row in page_rows:
            for index, name in enumerate(columns):
                value = _display(row.get(name, ""))
                text(42 + index * col_width, y, value[:29], 8)
            y -= 17
            line(40, y + 5, 802, y + 5, "0.92")
        text(40, 25, f"Dokumen StockGuard · Halaman {page_index + 1} dari {len(row_pages)}", 8)
        pages.append(bytes(stream))

    objects = [b""]
    font_regular = len(objects)
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    font_bold = len(objects)
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")
    page_ids = []
    for stream in pages:
        content_id = len(objects)
        objects.append(b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"endstream")
        page_id = len(objects)
        objects.append(f"<< /Type /Page /Parent PAGES /MediaBox [0 0 842 595] /Resources << /Font << /F1 {font_regular} 0 R /F2 {font_bold} 0 R >> >> /Contents {content_id} 0 R >>".encode())
        page_ids.append(page_id)
    pages_id = len(objects)
    kids = " ".join(f"{page_id} 0 R" for page_id in page_ids)
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode())
    catalog_id = len(objects)
    objects.append(f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode())
    for page_id in page_ids:
        objects[page_id] = objects[page_id].replace(b"PAGES", f"{pages_id} 0 R".encode())
    pdf = bytearray(b"%PDF-1.4\n%StockGuard report\n")
    offsets = [0]
    for index, obj in enumerate(objects[1:], start=1):
        offsets.append(len(pdf))
        pdf.extend(f"{index} 0 obj\n".encode())
        pdf.extend(obj)
        pdf.extend(b"\nendobj\n")
    xref_offset = len(pdf)
    pdf.extend(f"xref\n0 {len(objects)}\n0000000000 65535 f \n".encode())
    for offset in offsets[1:]:
        pdf.extend(f"{offset:010d} 00000 n \n".encode())
    pdf.extend(f"trailer\n<< /Size {len(objects)} /Root {catalog_id} 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n".encode())
    return bytes(pdf)


def _xlsx_cell(value, cell_ref):
    if value is None:
        return f'<c r="{cell_ref}" t="inlineStr"><is><t></t></is></c>'
    if isinstance(value, bool):
        return f'<c r="{cell_ref}" t="b"><v>{int(value)}</v></c>'
    if isinstance(value, (int, float)):
        return f'<c r="{cell_ref}"><v>{value}</v></c>'
    return f'<c r="{cell_ref}" t="inlineStr"><is><t xml:space="preserve">{escape(str(value))}</t></is></c>'


def _column_name(number):
    name = ""
    while number:
        number, remainder = divmod(number - 1, 26)
        name = chr(65 + remainder) + name
    return name


def render_xlsx(title, rows, summary):
    """Create a minimal, standards-compliant XLSX workbook with no external package."""
    rows = list(rows or [])
    headers = list(rows[0].keys()) if rows else ["Informasi"]
    sheet_rows = [[title], ["Ringkasan"]]
    sheet_rows.extend([[key, value] for key, value in _flat_summary(summary)])
    sheet_rows.append([])
    sheet_rows.append(headers)
    sheet_rows.extend([[row.get(header, "") for header in headers] for row in rows] or [["Tidak ada data"]])
    xml_rows = []
    for row_index, values in enumerate(sheet_rows, start=1):
        cells = "".join(_xlsx_cell(value, f"{_column_name(column_index)}{row_index}") for column_index, value in enumerate(values, start=1))
        xml_rows.append(f'<row r="{row_index}">{cells}</row>')
    sheet = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
             '<sheetData>' + "".join(xml_rows) + '</sheetData></worksheet>')
    files = {
        "[Content_Types].xml": ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            '</Types>'),
        "_rels/.rels": ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            '</Relationships>'),
        "xl/workbook.xml": ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<sheets><sheet name="Laporan" sheetId="1" r:id="rId1"/></sheets></workbook>'),
        "xl/_rels/workbook.xml.rels": ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
            '</Relationships>'),
        "xl/worksheets/sheet1.xml": sheet,
    }
    output = BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        for path, content in files.items():
            archive.writestr(path, content)
    return output.getvalue()
