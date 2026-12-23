"""Minimal .xlsx writer, standard library only (an .xlsx is a zip of XML files).

    write_xlsx(path, [Sheet("Summary", rows, widths=[...], freeze=(1, 1), autofilter=True), ...])

rows: list of lists; a cell is a value (str / int / float / None) or (value, style).
Styles: "header", "yes", "partial", "no", "unknown", "na", "wrap", "bold", "title".
Enough for reports: inline strings, a few fills, frozen panes, column widths, autofilter. No formulas.
"""
import re
import zipfile
from xml.sax.saxutils import escape

# style name -> cellXfs index (order of XFS below)
STYLE = {None: 0, "header": 1, "yes": 2, "partial": 3, "no": 4, "unknown": 5, "na": 6, "wrap": 7, "bold": 8, "title": 9}

_FONTS = ['<font><sz val="11"/><name val="Calibri"/></font>',
          '<font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font>',
          '<font><sz val="11"/><color rgb="FF808080"/><name val="Calibri"/></font>',
          '<font><b/><sz val="11"/><name val="Calibri"/></font>',
          '<font><b/><sz val="14"/><name val="Calibri"/></font>']
_FILLS = ['<fill><patternFill patternType="none"/></fill>', '<fill><patternFill patternType="gray125"/></fill>'] + [
    f'<fill><patternFill patternType="solid"><fgColor rgb="FF{c}"/><bgColor indexed="64"/></patternFill></fill>'
    for c in ("1F4E78", "C6EFCE", "FFEB9C", "FFC7CE", "DDEBF7", "F2F2F2")]
_BORDERS = ['<border><left/><right/><top/><bottom/><diagonal/></border>',
            '<border><left style="thin"><color rgb="FFBFBFBF"/></left><right style="thin"><color rgb="FFBFBFBF"/></right>'
            '<top style="thin"><color rgb="FFBFBFBF"/></top><bottom style="thin"><color rgb="FFBFBFBF"/></bottom><diagonal/></border>']
_TOP = '<alignment vertical="top" wrapText="1"/>'
_MID = '<alignment horizontal="center" vertical="top"/>'
# (font, fill, border, alignment)
_XFS = [(0, 0, 0, '<alignment vertical="top"/>'), (1, 2, 1, _TOP), (0, 3, 1, _MID), (0, 4, 1, _MID), (0, 5, 1, _MID),
        (0, 6, 1, _MID), (2, 7, 1, _MID), (0, 0, 1, _TOP), (3, 0, 1, _TOP), (4, 0, 0, "")]


class Sheet:
    def __init__(self, name, rows, widths=None, freeze=None, autofilter=False, header_row=1):
        self.name = re.sub(r"[\[\]:*?/\\]", "-", name)[:31]
        self.rows, self.widths, self.freeze = rows, widths or [], freeze
        self.autofilter, self.header_row = autofilter, header_row


def col(n):
    """1 -> A, 27 -> AA"""
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


_BAD = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _cell(ref, v):
    style = None
    if isinstance(v, tuple):
        v, style = v
    s = STYLE.get(style, 0)
    sa = f' s="{s}"' if s else ""
    if v is None or v == "":
        return f'<c r="{ref}"{sa}/>' if s else ""
    if isinstance(v, bool):
        v = str(v)
    if isinstance(v, (int, float)):
        return f'<c r="{ref}"{sa}><v>{v}</v></c>'
    t = escape(_BAD.sub("", str(v))[:32000])
    return f'<c r="{ref}" t="inlineStr"{sa}><is><t xml:space="preserve">{t}</t></is></c>'


def _sheet_xml(sh):
    ncols = max((len(r) for r in sh.rows), default=1)
    view = '<sheetView workbookViewId="0"'
    if sh.freeze:
        r, c = sh.freeze
        tl = f"{col(c + 1)}{r + 1}"
        pane = "bottomRight" if r and c else "bottomLeft" if r else "topRight"
        split = (f' xSplit="{c}"' if c else "") + (f' ySplit="{r}"' if r else "")
        view += (f'><pane{split} topLeftCell="{tl}" activePane="{pane}" state="frozen"/>'
                 f'<selection pane="{pane}"/></sheetView>')
    else:
        view += "/>"
    cols = "".join(f'<col min="{i}" max="{i}" width="{w}" customWidth="1"/>' for i, w in enumerate(sh.widths, 1) if w)
    data = []
    for i, row in enumerate(sh.rows, 1):
        cells = "".join(_cell(f"{col(j)}{i}", v) for j, v in enumerate(row, 1))
        data.append(f'<row r="{i}">{cells}</row>')
    af = f'<autoFilter ref="A{sh.header_row}:{col(ncols)}{len(sh.rows)}"/>' if sh.autofilter and len(sh.rows) > sh.header_row else ""
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            f'<sheetViews>{view}</sheetViews><sheetFormatPr defaultRowHeight="15"/>'
            + (f"<cols>{cols}</cols>" if cols else "") + f'<sheetData>{"".join(data)}</sheetData>{af}</worksheet>')


def write_xlsx(path, sheets):
    n = len(sheets)
    ct = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
          '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
          '<Default Extension="xml" ContentType="application/xml"/>'
          '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
          '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
          + "".join(f'<Override PartName="/xl/worksheets/sheet{i}.xml" '
                    'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' for i in range(1, n + 1))
          + "</Types>")
    rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
            'Target="xl/workbook.xml"/></Relationships>')
    defined = "".join(
        f'<definedName name="_xlnm._FilterDatabase" localSheetId="{i}" hidden="1">'
        f"'{escape(sh.name)}'!$A${sh.header_row}:${col(max(len(r) for r in sh.rows))}${len(sh.rows)}</definedName>"
        for i, sh in enumerate(sheets) if sh.autofilter and len(sh.rows) > sh.header_row)
    wb = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
          '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
          'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
          + "".join(f'<sheet name="{escape(sh.name)}" sheetId="{i}" r:id="rId{i}"/>' for i, sh in enumerate(sheets, 1))
          + "</sheets>" + (f"<definedNames>{defined}</definedNames>" if defined else "") + "</workbook>")
    wbrels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
              '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
              + "".join(f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
                        f'Target="worksheets/sheet{i}.xml"/>' for i in range(1, n + 1))
              + f'<Relationship Id="rId{n + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
                'Target="styles.xml"/></Relationships>')
    xfs = "".join(f'<xf numFmtId="0" fontId="{f}" fillId="{fi}" borderId="{b}" xfId="0"'
                  + (' applyFont="1"' if f else "") + (' applyFill="1"' if fi else "") + (' applyBorder="1"' if b else "")
                  + (f' applyAlignment="1">{a}</xf>' if a else "/>") for f, fi, b, a in _XFS)
    styles = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
              '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
              f'<fonts count="{len(_FONTS)}">{"".join(_FONTS)}</fonts><fills count="{len(_FILLS)}">{"".join(_FILLS)}</fills>'
              f'<borders count="{len(_BORDERS)}">{"".join(_BORDERS)}</borders>'
              '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
              f'<cellXfs count="{len(_XFS)}">{xfs}</cellXfs>'
              '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>')
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", ct)
        z.writestr("_rels/.rels", rels)
        z.writestr("xl/workbook.xml", wb)
        z.writestr("xl/_rels/workbook.xml.rels", wbrels)
        z.writestr("xl/styles.xml", styles)
        for i, sh in enumerate(sheets, 1):
            z.writestr(f"xl/worksheets/sheet{i}.xml", _sheet_xml(sh))
