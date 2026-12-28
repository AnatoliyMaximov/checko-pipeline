# -*- coding: utf-8 -*-
"""Отдельный скрипт валидации normalized_rows -> txt-отчёт."""
import os
import re
from datetime import datetime
from modules import storage
from config import DATA_DIR

OUTPUT_DIR = os.path.join(DATA_DIR, 'output')
os.makedirs(OUTPUT_DIR, exist_ok=True)


def validate():
    rows = storage.get_normalized_rows()
    issues = []
    seen_inn = {}

    for r in rows:
        nid = r['id']
        inn = (r.get('inn') or '').strip()

        if not inn or inn == '-':
            issues.append((nid, r.get('raw_id'), 'inn', 'нет ИНН', inn))
        elif not re.fullmatch(r'\d{10}|\d{12}', inn):
            issues.append((nid, r.get('raw_id'), 'inn', 'ИНН должен быть 10 или 12 цифр', inn))
        else:
            if inn in seen_inn:
                issues.append((nid, r.get('raw_id'), 'inn', f'дубль ИНН (уже в строке {seen_inn[inn]})', inn))
            else:
                seen_inn[inn] = r['raw_id']

        d = (r.get('reg_date') or '').strip()
        dtype = (r.get('date_type') or '').strip()
        if d:
            if dtype == 'rkn_notification':
                if not re.fullmatch(r'\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}', d):
                    issues.append((nid, r.get('raw_id'), 'reg_date', 'дата не в формате YYYY-MM-DD HH:MM:SS', d))
            else:
                if not re.fullmatch(r'\d{2}\.\d{2}\.\d{4}', d):
                    issues.append((nid, r.get('raw_id'), 'reg_date', 'дата не в формате ДД.ММ.ГГГГ', d))
                else:
                    year = int(d[-4:])
                    if year < 1990 or year > 2026:
                        issues.append((nid, r.get('raw_id'), 'reg_date', 'год вне диапазона 1990–2026', d))

        name = (r.get('name_short') or '').strip()
        if not name or 'без названия' in name.lower():
            issues.append((nid, r.get('raw_id'), 'name_short', 'нет названия', name))

        addr = (r.get('address') or '').strip()
        if addr and not re.match(r'\d{6}', addr):
            issues.append((nid, r.get('raw_id'), 'address', 'нет индекса в начале адреса', addr))

    return issues


def write_txt(issues, path):
    ts = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    stats = {}
    for it in issues:
        key = f"{it[2]}: {it[3]}"
        stats[key] = stats.get(key, 0) + 1
    with open(path, 'w', encoding='utf-8') as f:
        f.write(f'Отчёт валидации\n')
        f.write(f'Дата: {ts}\n')
        f.write(f'Всего проблем: {len(issues)}\n\n')
        f.write('Статистика по типам:\n')
        for k, v in sorted(stats.items(), key=lambda x: -x[1]):
            f.write(f'  {k}: {v}\n')
        f.write('\nДетали:\n')
        for nid, raw_id, field, problem, value in issues:
            f.write(f'  normalized_id={nid} raw_id={raw_id} [{field}] {problem} | {value}\n')
    return path


def main():
    storage.init_db()
    issues = validate()
    path = write_txt(issues, os.path.join(OUTPUT_DIR, f'validation_{datetime.now().strftime("%Y%m%d_%H%M%S")}.txt'))
    print(f'Проблем: {len(issues)}')
    print(f'Отчёт: {path}')


if __name__ == '__main__':
    main()