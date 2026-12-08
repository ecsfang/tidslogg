import csv
import ezodf
import sys
import os
import zipfile
import re
import copy
from lxml import etree
from datetime import datetime, timedelta

import marks as mk

def time_to_day_fraction(val):
    if not isinstance(val, str) or ':' not in val:
        return val
    try:
        parts = val.split(':')
        if len(parts) == 3:
            h, m, s = map(float, parts)
        elif len(parts) == 2:
            h, m = map(float, parts)
            s = 0.0
        else:
            return val
        return (h + (m / 60.0) + (s / 3600.0)) / 24.0
    except (ValueError, TypeError):
        return val

def force_recalculate(ods_path):
    OFFICE_NS = "urn:oasis:names:tc:opendocument:xmlns:office:1.0"
    CONFIG_NS = "urn:oasis:names:tc:opendocument:xmlns:config:1.0"
    TABLE_NS = "urn:oasis:names:tc:opendocument:xmlns:table:1.0"
    TEXT_NS = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
    
    temp_ods = ods_path + ".tmp"
    try:
        with zipfile.ZipFile(ods_path, 'r') as zin:
            with zipfile.ZipFile(temp_ods, 'w') as zout:
                for item in zin.infolist():
                    data = zin.read(item.filename)
                    if item.filename == 'settings.xml':
                        root = etree.fromstring(data)
                        config_set = root.find(f".//{{{CONFIG_NS}}}config-item-set[@{{{CONFIG_NS}}}name='ooo:configuration-settings']")
                        for flag in ['FullRecalculateOnLoad', 'CalculationEnabled', 'AutoCalculate']:
                            node = config_set.find(f"./{{{CONFIG_NS}}}config-item[@{{{CONFIG_NS}}}name='{flag}']")
                            if node is None:
                                node = etree.SubElement(config_set, f"{{{CONFIG_NS}}}config-item")
                                node.set(f"{{{CONFIG_NS}}}name", flag)
                                node.set(f"{{{CONFIG_NS}}}type", "boolean")
                            node.text = "true"
                        data = etree.tostring(root, xml_declaration=True, encoding='UTF-8')
                    elif item.filename == 'content.xml':
                        root = etree.fromstring(data)
                        formula_cells = root.xpath("//table:table-cell[@table:formula]", namespaces={'table': TABLE_NS})
                        for cell in formula_cells:
                            for attr in [f"{{{OFFICE_NS}}}value", f"{{{OFFICE_NS}}}string-value", f"{{{OFFICE_NS}}}date-value", f"{{{OFFICE_NS}}}time-value"]:
                                if attr in cell.attrib: del cell.attrib[attr]
                            for p in cell.findall(f"{{{TEXT_NS}}}p"): cell.remove(p)
                        data = etree.tostring(root, xml_declaration=True, encoding='UTF-8')
                    zout.writestr(item, data)
        os.replace(temp_ods, ods_path)
    except Exception:
        pass

def get_calculated_date(cell, r, row_date_cache):
    OFFICE_NS = "urn:oasis:names:tc:opendocument:xmlns:office:1.0"
    TABLE_NS = "urn:oasis:names:tc:opendocument:xmlns:table:1.0"
    
    date_val = cell.xmlnode.get(f"{{{OFFICE_NS}}}date-value")
    if date_val:
        try:
            return datetime.strptime(date_val.split('T')[0], '%Y-%m-%d')
        except: pass

    formula = cell.xmlnode.get(f"{{{TABLE_NS}}}formula")
    if formula:
        match = re.search(r'\[\.B(\d+)\]\+(\d+)', formula)
        if match:
            ref_row_idx = int(match.group(1)) - 1
            days_to_add = int(match.group(2))
            if ref_row_idx in row_date_cache:
                return row_date_cache[ref_row_idx] + timedelta(days=days_to_add)

    text = cell.plaintext().strip()
    if len(text) >= 10 and text[4] == '-' and text[7] == '-':
        try:
            return datetime.strptime(text[:10], '%Y-%m-%d')
        except: pass
    return None

STYLE_NS = "urn:oasis:names:tc:opendocument:xmlns:style:1.0"
FO_NS = "urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0"
TABLE_NS_ = "urn:oasis:names:tc:opendocument:xmlns:table:1.0"


OFFICE_NS_ = "urn:oasis:names:tc:opendocument:xmlns:office:1.0"
TEXT_NS_ = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
CALCEXT_NS = "urn:org:documentfoundation:names:experimental:calc:xmlns:calcext:1.0"


def column_default_styles(sheet):
    """Map column index -> default cell style name.

    Cells without their own style-name get their number format (HH:MM), borders and
    alignment from the column, so a clone of a cell's style must start from that.
    """
    styles = {}
    col = 0
    for el in sheet.xmlnode.iter(f"{{{TABLE_NS_}}}table-column"):
        repeat = int(el.get(f"{{{TABLE_NS_}}}number-columns-repeated", "1"))
        default = el.get(f"{{{TABLE_NS_}}}default-cell-style-name")
        for c in range(col, min(col + repeat, col + 64)):
            styles[c] = default
        col += repeat
    return styles


def set_cell_background(doc, cell, color, style_cache, base_name=None):
    """Give `cell` a background colour but keep its number format and borders.

    `base_name` is the style to clone (normally the column default style). A clone
    with the new background colour is created once per (base style, colour) pair.
    """
    style_attr = f"{{{TABLE_NS_}}}style-name"
    name_attr = f"{{{STYLE_NS}}}name"
    base_name = base_name or cell.xmlnode.get(style_attr)
    key = (base_name, color)
    if key not in style_cache:
        auto = doc.content.automatic_styles.xmlnode
        styles = {st.get(name_attr): st for st in auto.findall(f"{{{STYLE_NS}}}style")}
        new_name = f"{base_name or 'ce'}_mark_{color.lstrip('#')}"
        if new_name not in styles:
            base = styles.get(base_name)
            if base is not None:
                new = copy.deepcopy(base)
            else:
                new = etree.Element(f"{{{STYLE_NS}}}style")
                new.set(f"{{{STYLE_NS}}}family", "table-cell")
                if base_name:
                    new.set(f"{{{STYLE_NS}}}parent-style-name", base_name)
            new.set(name_attr, new_name)
            props = new.find(f"{{{STYLE_NS}}}table-cell-properties")
            if props is None:
                props = etree.SubElement(new, f"{{{STYLE_NS}}}table-cell-properties")
            props.set(f"{{{FO_NS}}}background-color", color)
            auto.append(new)
        style_cache[key] = new_name
    cell.xmlnode.set(style_attr, style_cache[key])


def cell_is_blank(cell):
    """True if the cell holds nothing but 00:00 / 0 / empty."""
    node = cell.xmlnode
    time_value = node.get(f"{{{OFFICE_NS_}}}time-value")
    if time_value not in (None, "PT00H00M00S"):
        return False
    value = node.get(f"{{{OFFICE_NS_}}}value")
    if value not in (None, "") and float(value) != 0:
        return False
    return "".join(node.itertext()).strip() in ("", "00:00", "0", "12:00:00 AM")


def set_marked_content(start_cell, end_cell):
    """Write a marked day the way it is done by hand: In = 00:00, Out = empty."""
    for cell, empty in ((start_cell, False), (end_cell, True)):
        node = cell.xmlnode
        for attr in ("value-type", "value", "time-value", "string-value",
                     "date-value", "boolean-value"):
            node.attrib.pop(f"{{{OFFICE_NS_}}}{attr}", None)
        node.attrib.pop(f"{{{CALCEXT_NS}}}value-type", None)
        for p in node.findall(f"{{{TEXT_NS_}}}p"):
            node.remove(p)
        if not empty:
            node.set(f"{{{OFFICE_NS_}}}value-type", "time")
            node.set(f"{{{OFFICE_NS_}}}time-value", "PT00H00M00S")
            etree.SubElement(node, f"{{{TEXT_NS_}}}p").text = "00:00"


def build_date_rows(sheet, col_idx):
    """Map row index -> date for every row that has a date in column `col_idx`."""
    cache = {}
    rows = {}
    for r in range(sheet.nrows()):
        dt = get_calculated_date(sheet.get_cell((r, col_idx)), r, cache)
        if dt:
            cache[r] = dt
            rows[r] = dt.date()
    return rows


def apply_marks(doc, sheet, sheet_name, col_idx, marks, worked):
    """Colour the in/out cells of every marked day, using the legend colours."""
    if not marks:
        return
    year = int(sheet_name) if sheet_name.isdigit() else None
    date_rows = build_date_rows(sheet, col_idx)
    col_styles = column_default_styles(sheet)
    style_cache = {}
    count = 0
    for day in sorted(marks):
        if year and day.year != year:
            continue  # belongs to another year's sheet
        mark_type = marks[day]
        if day in worked:
            print(f"Varning: {day} är markerad som {mark_type} men har loggade tider, hoppar över")
            continue
        # Row = the latest row starting on or before the day (rows hold one week)
        candidates = [(rd, r) for r, rd in date_rows.items()
                      if rd <= day and (day - rd).days <= 6]
        if not candidates:
            print(f"Varning: hittade ingen rad för {day} ({mark_type})")
            continue
        row = max(candidates)[1]
        first_col = col_idx + 1 + 2 * day.weekday()  # Monday -> C, Tuesday -> E, ...
        color = mk.TYPES[mark_type][0]
        start_cell = sheet.get_cell((row, first_col))
        end_cell = sheet.get_cell((row, first_col + 1))
        if not (cell_is_blank(start_cell) and cell_is_blank(end_cell)):
            print(f"Varning: {day} är markerad som {mark_type} men arket har redan tider, hoppar över")
            continue
        for c, cell in ((first_col, start_cell), (first_col + 1, end_cell)):
            set_cell_background(doc, cell, color, style_cache, col_styles.get(c))
        set_marked_content(start_cell, end_cell)
        count += 1
    print(f"Färgmarkerade {count} dagar (semester/ledig/komp/sjuk).")


def insert(csv_path, ods_path, sheet_name, unused_start_row, search_col, marks_path=None):
    doc = ezodf.opendoc(ods_path)
    sheet = doc.sheets[sheet_name]
    
    # Detektera separator (komma eller tab) automatiskt
    with open(csv_path, 'r') as f:
        sample = f.read(1024)
        f.seek(0)
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=',\t')
            reader = csv.reader(f, dialect)
        except csv.Error:
            reader = csv.reader(f) # Fallback till standard
        csv_data = list(reader)

    col_idx = search_col - 1
    num_rows = sheet.nrows()
    updated_count = 0
    row_date_cache = {}

    for csv_row in csv_data:
        if not csv_row: continue
        target_date_str = csv_row[0].strip()
        found_row_idx = None
        
        for r in range(num_rows):
            cell = sheet.get_cell((r, col_idx))
            dt = get_calculated_date(cell, r, row_date_cache)
            
            if dt:
                row_date_cache[r] = dt
                if dt.strftime('%Y-%m-%d') == target_date_str:
                    found_row_idx = r
                    break
        
        if found_row_idx is not None:
            for i, value in enumerate(csv_row):
                processed_value = time_to_day_fraction(value)
                sheet.get_cell((found_row_idx, col_idx + i)).set_value(processed_value)
            updated_count += 1
            print(f"Uppdaterade {target_date_str} på rad {found_row_idx + 1}")

    # Colour days marked as vacation / holiday / ... (never days with logged times)
    marks = mk.load_marks(marks_path or mk.DEFAULT_PATH)
    worked = set()
    for csv_row in csv_data:
        try:
            monday = datetime.strptime(csv_row[0].strip(), '%Y-%m-%d').date()
        except (ValueError, IndexError):
            continue
        for i in range(5):
            idx = 1 + 2 * i
            if idx < len(csv_row) and csv_row[idx].strip() not in ("", "00:00"):
                worked.add(monday + timedelta(days=i))
    apply_marks(doc, sheet, sheet_name, col_idx, marks, worked)

    doc.save()
    force_recalculate(ods_path)
    print(f"Klart. {updated_count} rader importerade till '{sheet_name}'.")

if __name__ == "__main__":
    if len(sys.argv) < 6:
        print("Användning: python3 insert-time.py <csv_fil> <ods_fil> <fliknamn> <rad_ignore> <kolumn> [dagar_fil]")
    else:
        try:
            insert(sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4]), int(sys.argv[5]),
                   sys.argv[6] if len(sys.argv) > 6 else None)
        except ValueError as e:
            sys.exit(f"Fel: {e}")