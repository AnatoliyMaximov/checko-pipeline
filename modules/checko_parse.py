# -*- coding: utf-8 -*-
import os
import re
from bs4 import BeautifulSoup
from config import DATA_DIR
from modules import storage

CHECKO_PAGES_DIR = os.path.join(DATA_DIR, 'checko_pages')


def _text(el):
    return el.get_text(' ', strip=True) if el else ''


def _find_value_after_label(soup, label):
    """Ищет div с fw-700 == label и возвращает текст следующего sibling-div."""
    for div in soup.find_all('div', class_='fw-700'):
        if div.get_text(strip=True) == label:
            sib = div.find_next_sibling('div')
            if sib:
                return sib.get_text(' ', strip=True)
    return ''


def _parse_money_local(s):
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


def _clean_date(s):
    return re.sub(r'\s*года?\s*$', '', (s or '').strip())


def _clean_employees(s):
    m = re.match(r'(\d+)\s*человек', (s or '').strip())
    return m.group(0) if m else (s or '').strip()


def parse_company_page(html):
    """Парсит HTML карточки Checko -> dict с полями companies, persons, contacts."""
    soup = BeautifulSoup(html, 'lxml')
    data = {}

    def _copy_text(id_):
        el = soup.find(id=id_)
        return el.get_text(strip=True) if el else ''

    data['ogrn'] = _copy_text('copy-ogrn')
    data['inn'] = _copy_text('copy-inn')
    data['kpp'] = _copy_text('copy-kpp')
    data['okpo'] = _copy_text('copy-okpo')

    h1 = soup.find('h1', id='cn')
    data['name_short'] = _text(h1)
    cfn = soup.find('span', id='cfn')
    data['name_full'] = _text(cfn)

    data['reg_date'] = _clean_date(_find_value_after_label(soup, 'Дата регистрации'))
    data['address'] = _copy_text('copy-address')

    okved_link = soup.find('a', class_='link', href=re.compile(r'/company/select\?code='))
    data['activity'] = _text(okved_link)
    data['okved_main'] = _copy_text('activity-name')

    data['capital'] = _find_value_after_label(soup, 'Уставный капитал')
    data['capital_num'] = _parse_money_local(data['capital'])

    fin_block = soup.find('div', string=re.compile(r'Финансовая отчетность за \d{4} год'))
    revenue = profit = assets = own_capital = ''
    if fin_block:
        parent = fin_block.find_parent('div')
        for line in parent.find_all('div'):
            txt = _text(line)
            if txt.startswith('Выручка'):
                m = re.search(r'Выручка.*?([\-0-9.,]+\s*(?:млрд|млн|тыс\.?)?\s*руб\.?)', txt)
                if m:
                    revenue = m.group(1)
            elif txt.startswith('Чистая прибыль'):
                m = re.search(r'Чистая прибыль.*?([\-0-9.,]+\s*(?:млрд|млн|тыс\.?)?\s*руб\.?)', txt)
                if m:
                    profit = m.group(1)
            elif txt.startswith('Активы'):
                m = re.search(r'Активы.*?([\-0-9.,]+\s*(?:млрд|млн|тыс\.?)?\s*руб\.?)', txt)
                if m:
                    assets = m.group(1)
            elif txt.startswith('Собственный капитал'):
                m = re.search(r'Собственный капитал.*?([\-0-9.,]+\s*(?:млрд|млн|тыс\.?)?\s*руб\.?)', txt)
                if m:
                    own_capital = m.group(1)
    data['revenue'] = revenue
    data['revenue_num'] = _parse_money_local(revenue)
    data['profit'] = profit
    data['profit_num'] = _parse_money_local(profit)
    data['assets'] = assets
    data['assets_num'] = _parse_money_local(assets)
    data['own_capital'] = own_capital
    data['own_capital_num'] = _parse_money_local(own_capital)

    taxes_block = soup.find('div', string=re.compile(r'Налоги и сборы за \d{4} год'))
    taxes_text = ''
    if taxes_block:
        parent = taxes_block.find_parent('div')
        parts = []
        for d in parent.find_all('div'):
            t = _text(d)
            if t and ('Уплачены' in t or 'налог' in t.lower() or 'УСН' in t or 'Общая' in t or 'Не применяется' in t):
                parts.append(t)
        taxes_text = ' | '.join(parts)
    data['taxes'] = taxes_text

    emp = _find_value_after_label(soup, 'Среднесписочная численность работников')
    data['employees'] = _clean_employees(emp)

    smb = _find_value_after_label(soup, 'Единый реестр субъектов малого и среднего предпринимательства')
    data['smb'] = smb

    def _count_in_section(section_id):
        sec = soup.find('section', id=section_id)
        if not sec:
            return ''
        m = re.search(r'\d+', _text(sec))
        return m.group(0) if m else ''

    data['licenses'] = _count_in_section('licenses')
    data['trademarks'] = _count_in_section('trademarks')
    data['leasing'] = _count_in_section('leasing')

    # ----- persons + company_persons -----
    persons = []

    mgmt = soup.find('section', id='management')
    if mgmt:
        h2 = mgmt.find('h2', class_='header')
        header_text = _text(h2) if h2 else ''

        comp_link = mgmt.find('a', class_='link', href=re.compile(r'/company/'))
        if comp_link and 'Управляющая' in header_text:
            fio = _text(comp_link)
            inn_m = re.search(r'ИНН\s*(\d{10,12})', _text(mgmt))
            persons.append({
                'role': 'Управляющая организация',
                'fio': fio,
                'inn': inn_m.group(1) if inn_m else '',
                'share': '',
                'since': '',
                'is_legal': 1,
            })
        else:
            pos_div = mgmt.find('div', class_='fw-700')
            position = _text(pos_div) if pos_div else (header_text or 'Руководитель')
            person_link = mgmt.find('a', href=re.compile(r'/person/'))
            fio = _text(person_link) if person_link else ''
            inn_m = re.search(r'ИНН\s*(\d{10,12})', _text(mgmt))
            if fio:
                persons.append({
                    'role': position,
                    'fio': fio,
                    'inn': inn_m.group(1) if inn_m else '',
                    'share': '',
                    'since': '',
                    'is_legal': 0,
                })

    founders_sec = soup.find('section', id='founders')
    if founders_sec:
        for tr in founders_sec.find_all('tr'):
            link = tr.find('a', href=re.compile(r'/person/'))
            if not link:
                continue
            fio = _text(link)
            if not fio:
                continue
            inn_m = re.search(r'ИНН\s*(\d{10,12})', _text(tr))
            inn = inn_m.group(1) if inn_m else ''
            share = ''
            tds = tr.find_all('td')
            if len(tds) >= 4:
                share = _text(tds[-1])
            is_legal = 1 if re.search(r'ООО|ЗАО|АО|ПАО|ОАО', fio) else 0
            persons.append({'role': 'Учредитель', 'fio': fio, 'inn': inn, 'share': share, 'since': '', 'is_legal': is_legal})

    # ----- contacts -----
    contacts = []
    contacts_sec = soup.find('section', id='contacts')
    if contacts_sec:
        for a in contacts_sec.find_all('a', href=True):
            href = a['href']
            if href.startswith('tel:'):
                contacts.append({'type': 'phone', 'value': a.get_text(strip=True)})
            elif href.startswith('mailto:'):
                contacts.append({'type': 'email', 'value': a.get_text(strip=True)})
            elif href.startswith('http') and 'yandex.ru/maps' not in href:
                contacts.append({'type': 'website', 'value': a.get_text(strip=True) or href})
        addr = contacts_sec.find(id='copy-x-address')
        if addr:
            contacts.append({'type': 'address', 'value': _text(addr)})

    return {'company': data, 'persons': persons, 'contacts': contacts}


def parse_and_save(inn):
    """Читает data/checko_pages/<inn>.html, парсит и обновляет БД."""
    path = os.path.join(CHECKO_PAGES_DIR, f'{inn}.html')
    if not os.path.exists(path):
        print(f'[checko_parse] файл не найден: {path}')
        return None
    with open(path, 'r', encoding='utf-8') as f:
        html = f.read()
    parsed = parse_company_page(html)

    company_data = parsed['company']
    company_data['inn'] = company_data.get('inn') or inn

    # статус: fully_done, если РКН уже был; иначе checko_done
    cur = storage.get_company(company_data['inn'])
    if cur and (cur.get('rkn_status') in ('parsed', 'found') or cur.get('rkn_regnum')):
        company_data['enrich_status'] = 'fully_done'
    else:
        company_data['enrich_status'] = 'checko_done'

    cid = storage.upsert_company(company_data)

    for p in parsed['persons']:
        pid = storage.upsert_person(p['fio'], p.get('inn'), p.get('is_legal', 0))
        storage.add_company_person(cid, pid, p['role'], p.get('share', ''), p.get('since', ''), 'checko')

    for c in parsed['contacts']:
        storage.add_contact(cid, c['type'], c['value'], 'checko')

    print(f'[checko_parse] {inn}: company_id={cid}, persons={len(parsed["persons"])}, contacts={len(parsed["contacts"])}, status={company_data["enrich_status"]}')
    return cid

def parse_and_save_from_html(inn, html):
    """Парсит HTML карточки Checko (переданный напрямую) и сохраняет в БД."""
    parsed = parse_company_page(html)
    
    company_data = parsed['company']
    company_data['inn'] = company_data.get('inn') or inn
    
    # Статус: fully_done, если РКН уже был; иначе checko_done
    cur = storage.get_company(company_data['inn'])
    if cur and (cur.get('rkn_status') in ('parsed', 'found') or cur.get('rkn_regnum')):
        company_data['enrich_status'] = 'fully_done'
    else:
        company_data['enrich_status'] = 'checko_done'
    
    cid = storage.upsert_company(company_data)
    
    for p in parsed['persons']:
        pid = storage.upsert_person(p['fio'], p.get('inn'), p.get('is_legal', 0))
        storage.add_company_person(cid, pid, p['role'], p.get('share', ''), p.get('since', ''), 'checko')
    
    for c in parsed['contacts']:
        storage.add_contact(cid, c['type'], c['value'], 'checko')
    
    print(f'[checko_parse] {inn}: company_id={cid}, persons={len(parsed["persons"])}, contacts={len(parsed["contacts"])}, status={company_data["enrich_status"]}')
    return cid