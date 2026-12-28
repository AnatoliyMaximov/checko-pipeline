# -*- coding: utf-8 -*-
import re
from modules import storage

# порог уверенности
THRESHOLD = 0.9


def _clean(v):
    return (v or '').strip()


def _is_inn(v):
    v = re.sub(r'\s|-', '', _clean(v))
    return bool(re.fullmatch(r'\d{10}|\d{12}', v))


def _is_ogrn(v):
    v = re.sub(r'\s|-', '', _clean(v))
    return bool(re.fullmatch(r'\d{13}', v))


def _is_kpp(v):
    v = re.sub(r'\s|-', '', _clean(v))
    return bool(re.fullmatch(r'\d{9}', v))


def _is_date(v):
    v = _clean(v)
    return bool(
        re.fullmatch(r'\d{2}\.\d{2}\.\d{4}', v)
        or re.fullmatch(r'\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}', v)
        or re.fullmatch(r'\d{4}-\d{2}-\d{2}', v)
    )


def _is_email(v):
    return bool(re.search(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}', _clean(v)))


def _is_phone(v):
    v = _clean(v)
    if not v:
        return False
    if re.search(r'(\+?7|8)\s*[\(\-]?\d{3,4}[\)\-]?\s*\d{2,3}[\-\s]?\d{2,3}', v):
        return True
    return False


def _is_address(v):
    v = _clean(v)
    if not v:
        return False
    if re.match(r'\d{6}', v):
        return True
    low = v.lower()
    return any(k in low for k in ('обл', 'г.', 'ул.', 'д.', 'пер.', 'ш.', 'пр-кт', 'проспект', 'помещ', 'офис', 'корп'))


def _is_name(v):
    v = _clean(v)
    if not v:
        return False
    if any(k in v for k in ('ООО', 'АО', 'ЗАО', 'ПАО', 'ОАО', 'ИП ', 'НКО', 'МУП', 'ГУП', 'ФГУП', 'ТСЖ')):
        return True
    if '"' in v or '«' in v:
        return True
    return False


def _is_fio(v):
    v = _clean(v)
    if not v:
        return False
    words = v.split()
    if len(words) < 2 or len(words) > 4:
        return False
    return all(w and w[0].isupper() for w in words)


def _is_activity(v):
    v = _clean(v)
    if len(v) < 15:
        return False
    if _is_address(v) or _is_name(v):
        return False
    return True


def _is_rkn_regnum(v):
    v = _clean(v)
    return bool(re.fullmatch(r'\d{2}-\d{2}-\d{6}|\d{2}-\d{7}', v))


CHECKS = [
    ('inn', _is_inn),
    ('ogrn', _is_ogrn),
    ('kpp', _is_kpp),
    ('rkn_regnum', _is_rkn_regnum),
    ('reg_date', _is_date),
    ('email', _is_email),
    ('phone', _is_phone),
    ('address', _is_address),
    ('name', _is_name),
    ('director', _is_fio),
    ('activity', _is_activity),
]


def infer_column(values):
    """Определяет тип колонки по значениям. Возвращает (field, confidence) или (None, 0)."""
    values = [v for v in values if _clean(v)]
    if not values:
        return None, 0.0
    total = len(values)
    best = (None, 0.0)
    for field, fn in CHECKS:
        hits = sum(1 for v in values if fn(v))
        conf = hits / total
        if conf > best[1]:
            best = (field, conf)
    if best[1] >= THRESHOLD:
        return best
    return None, best[1]


def infer_mapping(clear=True):
    """Проходит по raw_rows, определяет тип каждой колонки, пишет в column_map."""
    if clear:
        storage.clear_column_map()
    raw = storage.get_raw_rows()
    if not raw:
        return 0
    # группируем по (file, sheet): собираем значения по колонкам
    groups = {}
    for r in raw:
        key = (r['file_name'], r['sheet_name'])
        try:
            data = json.loads(r['data'])
        except Exception:
            continue
        g = groups.setdefault(key, {})
        for col, val in data.items():
            g.setdefault(col, []).append(val)
    count = 0
    for (fname, sheet), cols in groups.items():
        for col, vals in cols.items():
            field, conf = infer_column(vals)
            if field:
                storage.add_column_map(fname, sheet, col, field, conf)
                count += 1
    return count


import json


def normalize_by_map():
    """Нормализация raw_rows с использованием column_map."""
    raw = storage.get_raw_rows()
    cmap = storage.get_column_map()
    # карта (file, sheet) -> {column_name: field}
    by_file = {}
    for m in cmap:
        by_file.setdefault((m['file_name'], m['sheet_name']), {})[m['column_name']] = m['field']
    count = 0
    for r in raw:
        try:
            data = json.loads(r['data'])
        except Exception:
            continue
        fields_map = by_file.get((r['file_name'], r['sheet_name']), {})
        norm = {}
        date_type = ''
        for col, val in data.items():
            f = fields_map.get(col)
            if f:
                norm[f] = val
                if f == 'reg_date' and date_type == '':
                    date_type = 'rkn_notification' if re.search(r'^\d{4}-\d{2}-\d{2}', val or '') else 'company_reg'
        storage.add_normalized_row(
            r['id'],
            norm.get('inn', ''),
            norm.get('name', '') or norm.get('name_short', ''),
            norm.get('activity', ''),
            norm.get('address', ''),
            norm.get('director', ''),
            norm.get('reg_date', ''),
            date_type,
        )
        count += 1
    return count