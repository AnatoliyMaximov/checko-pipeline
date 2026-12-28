# -*- coding: utf-8 -*-
import re
from bs4 import BeautifulSoup


def parse_money(s):
    if not s:
        return None
    s = str(s).replace('\u00a0', ' ').strip()
    if not s:
        return None
    neg = bool(re.match(r'^\s*-', s)) or bool(re.search(r'-\s*\d', s))
    m = re.search(r'(\d[\d\s.,]*)\s*(млрд|млн|тыс\.?)?', s.replace('−', '-'))
    if not m:
        return None
    num = float(m.group(1).replace(' ', '').replace(',', '.'))
    unit = (m.group(2) or '').lower()
    if unit.startswith('млрд'):
        num *= 1e9
    elif unit.startswith('млн'):
        num *= 1e6
    elif unit.startswith('тыс'):
        num *= 1e3
    if neg:
        num = -abs(num)
    return int(round(num))


def parse_companies(html):
    """Парсит HTML страницы выдачи Checko -> список dict."""
    soup = BeautifulSoup(html, 'lxml')
    rows = []
    for tr in soup.select('table tr'):
        link = tr.select_one('a[href*="/company/"]')
        if not link:
            continue
        tds = tr.find_all('td')
        count = tds[0].get_text(strip=True).rstrip('.') if tds else ''
        name = link.get_text(strip=True)
        href = link.get('href', '')
        cell = link.find_parent('td') or tr

        direct_divs = cell.find_all('div', recursive=False)

        activity = address = ''
        meta_div = None
        fin_div = None
        for d in direct_divs:
            t = d.get_text(' ', strip=True)
            if not t:
                continue
            if d.select_one('.text-meta') and meta_div is None:
                meta_div = d
            elif 'Выручка' in t and fin_div is None:
                fin_div = d
            elif not activity:
                activity = t
            elif not address:
                address = t

        position = director = reg_date = inn = ''
        if meta_div is not None:
            parts = []
            state = {'label': None, 'val': ''}

            def flush():
                if state['label'] is not None:
                    parts.append((state['label'], state['val'].strip()))
                state['label'] = None
                state['val'] = ''

            def walk(node):
                name_ = getattr(node, 'name', None)
                if name_ is None:
                    state['val'] += str(node)
                    return
                cls = node.get('class') or []
                if 'text-meta' in cls:
                    flush()
                    state['label'] = node.get_text(' ', strip=True)
                else:
                    for ch in node.children:
                        walk(ch)

            for ch in meta_div.children:
                walk(ch)
            flush()

            for label, val in parts:
                if 'Дата регистрации' in label:
                    reg_date = re.sub(r'\s*года?\s*$', '', val)
                elif label.strip() == 'ИНН':
                    m = re.search(r'\d{10,12}', val)
                    if m:
                        inn = m.group(0)
                elif any(k in label for k in ('Директор', 'Руководитель', 'Управляющая организация', 'ИП')):
                    position, director = label, val

        revenue = profit = capital = ''
        if fin_div is not None:
            full = fin_div.get_text(' ', strip=True)
            num_re = r'([\-0-9.,]+\s*(?:млрд|млн|тыс\.?)?\s*руб\.?)'
            m = re.search(r'Выручка\s+' + num_re, full)
            if m: revenue = m.group(1)
            m = re.search(r'Чистая прибыль\s+' + num_re, full)
            if m: profit = m.group(1)
            m = re.search(r'Капитал\s+' + num_re, full)
            if m: capital = m.group(1)

        rows.append({
            'count': count,
            'name_short': name,
            'checko_url': href,
            'activity': activity,
            'address': address,
            'director': (position + ' ' + director).strip(),
            'reg_date': reg_date,
            'inn': inn,
            'revenue': revenue,
            'profit': profit,
            'capital': capital,
            'revenue_num': parse_money(revenue),
            'profit_num': parse_money(profit),
            'capital_num': parse_money(capital),
        })
    return rows


from modules import storage


def save_companies(rows):
    """Сохраняет распарсенные компании в SQLite.
    Использует upsert_from_search: не сбрасывает обогащённые компании."""
    saved = 0
    skipped = 0
    for r in rows:
        inn = (r.get('inn') or '').strip()
        if not inn:
            skipped += 1
            continue
        data = {
            'inn': inn,
            'name_short': r.get('name_short'),
            'checko_url': r.get('checko_url'),
            'activity': r.get('activity'),
            'address': r.get('address'),
            'director': r.get('director'),
            'reg_date': r.get('reg_date'),
            'revenue': r.get('revenue'),
            'profit': r.get('profit'),
            'capital': r.get('capital'),
            'revenue_num': r.get('revenue_num'),
            'profit_num': r.get('profit_num'),
            'capital_num': r.get('capital_num'),
        }
        storage.upsert_from_search(data)
        saved += 1
    return saved, skipped


def parse_and_save(html):
    rows = parse_companies(html)
    saved, skipped = save_companies(rows)
    return {'parsed': len(rows), 'saved': saved, 'skipped': skipped}