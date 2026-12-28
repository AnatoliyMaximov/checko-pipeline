# -*- coding: utf-8 -*-
import os
import re
import json
import csv
from openpyxl import load_workbook
from modules import storage

# Маппинг колонок: как в Excel -> наше поле
COLUMN_MAP = {
    # старые базы (Baza_tag)
    'наименование организации': 'name_short',
    'наименование': 'name_short',
    'название': 'name_short',
    'вид деятельности': 'activity',
    'деятельность': 'activity',
    'адрес': 'address',
    'юридический адрес': 'address',
    'руководитель': 'director',
    'дата регистрации': 'reg_date',
    'инн': 'inn',
    # РКН-выгрузка (Baza_tag_2)
    'reg_number': 'rkn_regnum',
    'operator_name': 'name_full',
    'inn': 'inn',
    'address': 'address',
    'reg_date': 'reg_date',
    'purpose': 'rkn_purpose',
    'responsible_person': 'rkn_responsible',
    'contacts': 'contacts_raw',
}


def read_excel(path):
    """Читает все листы Excel -> список dict {file, sheet, row, data}."""
    wb = load_workbook(path, read_only=True, data_only=True)
    out = []
    for sheet in wb.sheetnames:
        ws = wb[sheet]
        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            continue
        header = [str(c).strip().lower() if c else '' for c in rows[0]]
        for i, row in enumerate(rows[1:], start=2):
            data = {}
            for j, cell in enumerate(row):
                if j < len(header) and header[j]:
                    data[header[j]] = str(cell).strip() if cell is not None else ''
            if any(data.values()):
                out.append({'file': os.path.basename(path), 'sheet': sheet, 'row': i, 'data': data})
    wb.close()
    return out


def read_csv(path):
    out = []
    with open(path, 'r', encoding='utf-8-sig', newline='') as f:
        reader = csv.reader(f, delimiter=';')
        rows = list(reader)
    if not rows:
        return out
    header = [str(c).strip().lower() for c in rows[0]]
    for i, row in enumerate(rows[1:], start=2):
        data = {}
        for j, cell in enumerate(row):
            if j < len(header) and header[j]:
                data[header[j]] = str(cell).strip() if cell else ''
        if any(data.values()):
            out.append({'file': os.path.basename(path), 'sheet': 'csv', 'row': i, 'data': data})
    return out


def import_raw(path):
    """Импорт Excel/CSV «как есть» в raw_rows."""
    if path.endswith('.xlsx') or path.endswith('.xls'):
        rows = read_excel(path)
    else:
        rows = read_csv(path)
    for r in rows:
        storage.add_raw_row(r['file'], r['sheet'], r['row'], r['data'])
    return len(rows)


def normalize_raw():
    """Сопоставляет колонки raw_rows с нашими полями -> normalized_rows."""
    raw = storage.get_raw_rows()
    count = 0
    for r in raw:
        try:
            data = json.loads(r['data'])
        except Exception:
            continue
        norm = {}
        date_type = ''
        for k, v in data.items():
            key = k.strip().lower()
            if key == 'дата регистрации':
                norm['reg_date'] = v
                date_type = 'company_reg'
            elif key == 'reg_date':
                norm['reg_date'] = v
                date_type = 'rkn_notification'
            else:
                field = COLUMN_MAP.get(key)
                if field:
                    norm[field] = v
        storage.add_normalized_row(
            r['id'],
            norm.get('inn', ''),
            norm.get('name_short', '') or norm.get('name_full', ''),
            norm.get('activity', ''),
            norm.get('address', ''),
            norm.get('director', '') or norm.get('rkn_responsible', ''),
            norm.get('reg_date', ''),
            date_type,
        )
        count += 1
    return count


def validate_normalized():
    """Проверяет normalized_rows, пишет проблемы в validation_report."""
    rows = storage.get_normalized_rows()
    issues = 0
    seen_inn = {}
    for r in rows:
        nid = r['id']
        inn = (r.get('inn') or '').strip()
        if not inn or inn == '-':
            storage.add_validation_issue(nid, 'inn', 'нет ИНН', inn)
            issues += 1
        elif not re.fullmatch(r'\d{10}|\d{12}', inn):
            storage.add_validation_issue(nid, 'inn', 'ИНН должен быть 10 или 12 цифр', inn)
            issues += 1
        else:
            if inn in seen_inn:
                storage.add_validation_issue(nid, 'inn', f'дубль ИНН (уже в строке {seen_inn[inn]})', inn)
                issues += 1
            else:
                seen_inn[inn] = r['raw_id']

        d = (r.get('reg_date') or '').strip()
        dtype = (r.get('date_type') or '').strip()
        if d:
            if dtype == 'rkn_notification':
                if not re.fullmatch(r'\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}', d):
                    storage.add_validation_issue(nid, 'reg_date', 'дата не в формате YYYY-MM-DD HH:MM:SS', d)
                    issues += 1
            else:
                if not re.fullmatch(r'\d{2}\.\d{2}\.\d{4}', d):
                    storage.add_validation_issue(nid, 'reg_date', 'дата не в формате ДД.ММ.ГГГГ', d)
                    issues += 1
                else:
                    year = int(d[-4:])
                    if year < 1990 or year > 2026:
                        storage.add_validation_issue(nid, 'reg_date', 'год вне диапазона 1990–2026', d)
                        issues += 1

        name = (r.get('name_short') or '').strip()
        if not name or 'без названия' in name.lower():
            storage.add_validation_issue(nid, 'name_short', 'нет названия', name)
            issues += 1

        addr = (r.get('address') or '').strip()
        if addr and not re.match(r'\d{6}', addr):
            storage.add_validation_issue(nid, 'address', 'нет индекса в начале адреса', addr)
            issues += 1
    return issues


def validation_stats():
    """Статистика проблем по полям/типам."""
    rows = storage.get_validation_report()
    stats = {}
    for r in rows:
        key = f"{r['field']}: {r['problem']}"
        stats[key] = stats.get(key, 0) + 1
    return stats


def export_validation_csv(path):
    """Выгружает validation_report в CSV."""
    import csv as _csv
    rows = storage.get_validation_report()
    with open(path, 'w', encoding='utf-8-sig', newline='') as f:
        w = _csv.writer(f, delimiter=';')
        w.writerow(['normalized_id', 'field', 'problem', 'value'])
        for r in rows:
            w.writerow([r['normalized_id'], r['field'], r['problem'], r['value']])
    return len(rows)# -*- coding: utf-8 -*-
import os
import re
import json
import csv
from openpyxl import load_workbook
from modules import storage

# Маппинг колонок: как в Excel -> наше поле
COLUMN_MAP = {
    # старые базы (Baza_tag)
    'наименование организации': 'name_short',
    'наименование': 'name_short',
    'название': 'name_short',
    'вид деятельности': 'activity',
    'деятельность': 'activity',
    'адрес': 'address',
    'юридический адрес': 'address',
    'руководитель': 'director',
    'дата регистрации': 'reg_date',
    'инн': 'inn',
    # РКН-выгрузка (Baza_tag_2)
    'reg_number': 'rkn_regnum',
    'operator_name': 'name_full',
    'inn': 'inn',
    'address': 'address',
    'reg_date': 'reg_date',
    'purpose': 'rkn_purpose',
    'responsible_person': 'rkn_responsible',
    'contacts': 'contacts_raw',
}


def read_excel(path):
    """Читает все листы Excel -> список dict {file, sheet, row, data}."""
    wb = load_workbook(path, read_only=True, data_only=True)
    out = []
    for sheet in wb.sheetnames:
        ws = wb[sheet]
        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            continue
        header = [str(c).strip().lower() if c else '' for c in rows[0]]
        for i, row in enumerate(rows[1:], start=2):
            data = {}
            for j, cell in enumerate(row):
                if j < len(header) and header[j]:
                    data[header[j]] = str(cell).strip() if cell is not None else ''
            if any(data.values()):
                out.append({'file': os.path.basename(path), 'sheet': sheet, 'row': i, 'data': data})
    wb.close()
    return out


def read_csv(path):
    out = []
    with open(path, 'r', encoding='utf-8-sig', newline='') as f:
        reader = csv.reader(f, delimiter=';')
        rows = list(reader)
    if not rows:
        return out
    header = [str(c).strip().lower() for c in rows[0]]
    for i, row in enumerate(rows[1:], start=2):
        data = {}
        for j, cell in enumerate(row):
            if j < len(header) and header[j]:
                data[header[j]] = str(cell).strip() if cell else ''
        if any(data.values()):
            out.append({'file': os.path.basename(path), 'sheet': 'csv', 'row': i, 'data': data})
    return out


def import_raw(path):
    """Импорт Excel/CSV «как есть» в raw_rows."""
    if path.endswith('.xlsx') or path.endswith('.xls'):
        rows = read_excel(path)
    else:
        rows = read_csv(path)
    for r in rows:
        storage.add_raw_row(r['file'], r['sheet'], r['row'], r['data'])
    return len(rows)


def normalize_raw():
    """Сопоставляет колонки raw_rows с нашими полями -> normalized_rows."""
    raw = storage.get_raw_rows()
    count = 0
    for r in raw:
        try:
            data = json.loads(r['data'])
        except Exception:
            continue
        norm = {}
        date_type = ''
        for k, v in data.items():
            key = k.strip().lower()
            if key == 'дата регистрации':
                norm['reg_date'] = v
                date_type = 'company_reg'
            elif key == 'reg_date':
                norm['reg_date'] = v
                date_type = 'rkn_notification'
            else:
                field = COLUMN_MAP.get(key)
                if field:
                    norm[field] = v
        storage.add_normalized_row(
            r['id'],
            norm.get('inn', ''),
            norm.get('name_short', '') or norm.get('name_full', ''),
            norm.get('activity', ''),
            norm.get('address', ''),
            norm.get('director', '') or norm.get('rkn_responsible', ''),
            norm.get('reg_date', ''),
            date_type,
        )
        count += 1
    return count


def validate_normalized():
    """Проверяет normalized_rows, пишет проблемы в validation_report."""
    rows = storage.get_normalized_rows()
    issues = 0
    seen_inn = {}
    for r in rows:
        nid = r['id']
        inn = (r.get('inn') or '').strip()
        if not inn or inn == '-':
            storage.add_validation_issue(nid, 'inn', 'нет ИНН', inn)
            issues += 1
        elif not re.fullmatch(r'\d{10}|\d{12}', inn):
            storage.add_validation_issue(nid, 'inn', 'ИНН должен быть 10 или 12 цифр', inn)
            issues += 1
        else:
            if inn in seen_inn:
                storage.add_validation_issue(nid, 'inn', f'дубль ИНН (уже в строке {seen_inn[inn]})', inn)
                issues += 1
            else:
                seen_inn[inn] = r['raw_id']

        d = (r.get('reg_date') or '').strip()
        dtype = (r.get('date_type') or '').strip()
        if d:
            if dtype == 'rkn_notification':
                if not re.fullmatch(r'\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}', d):
                    storage.add_validation_issue(nid, 'reg_date', 'дата не в формате YYYY-MM-DD HH:MM:SS', d)
                    issues += 1
            else:
                if not re.fullmatch(r'\d{2}\.\d{2}\.\d{4}', d):
                    storage.add_validation_issue(nid, 'reg_date', 'дата не в формате ДД.ММ.ГГГГ', d)
                    issues += 1
                else:
                    year = int(d[-4:])
                    if year < 1990 or year > 2026:
                        storage.add_validation_issue(nid, 'reg_date', 'год вне диапазона 1990–2026', d)
                        issues += 1

        name = (r.get('name_short') or '').strip()
        if not name or 'без названия' in name.lower():
            storage.add_validation_issue(nid, 'name_short', 'нет названия', name)
            issues += 1

        addr = (r.get('address') or '').strip()
        if addr and not re.match(r'\d{6}', addr):
            storage.add_validation_issue(nid, 'address', 'нет индекса в начале адреса', addr)
            issues += 1
    return issues


def validation_stats():
    """Статистика проблем по полям/типам."""
    rows = storage.get_validation_report()
    stats = {}
    for r in rows:
        key = f"{r['field']}: {r['problem']}"
        stats[key] = stats.get(key, 0) + 1
    return stats


def export_validation_csv(path):
    """Выгружает validation_report в CSV."""
    import csv as _csv
    rows = storage.get_validation_report()
    with open(path, 'w', encoding='utf-8-sig', newline='') as f:
        w = _csv.writer(f, delimiter=';')
        w.writerow(['normalized_id', 'field', 'problem', 'value'])
        for r in rows:
            w.writerow([r['normalized_id'], r['field'], r['problem'], r['value']])
    return len(rows)