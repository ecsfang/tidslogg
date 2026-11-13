import csv
import ezodf
import sys
import os
import zipfile
import re
from lxml import etree
from datetime import datetime, timedelta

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

def insert(csv_path, ods_path, sheet_name, unused_start_row, search_col):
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

    doc.save()
    force_recalculate(ods_path)
    print(f"Klart. {updated_count} rader importerade till '{sheet_name}'.")

if __name__ == "__main__":
    if len(sys.argv) < 6:
        print("Användning: python3 insert-time.py <csv_fil> <ods_fil> <fliknamn> <rad_ignore> <kolumn>")
    else:
        insert(sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4]), int(sys.argv[5]))
