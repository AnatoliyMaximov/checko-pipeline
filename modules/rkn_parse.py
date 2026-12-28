# -*- coding: utf-8 -*-
import os
import re
from bs4 import BeautifulSoup
from config import DATA_DIR
from modules import storage

RKN_PAGES_DIR = os.path.join(DATA_DIR, 'rkn_pages')


def _text(el):
    return el.get_text(' ', strip=True) if el else ''


def _parse_contacts(raw):
    """Разбирает строку контактов на телефон, адрес, email."""
    phone = email = address = ''
    if not raw:
        return phone, email, address
    raw = raw.replace('\n', ' ').strip()

    m = re.search(r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b', raw)
    if m:
        email = m.group(0)

    m = re.search(r'(?:\+?7|8)\s*[\(\-]?\d{3,4}[\)\-]?\s*\d{3}[\-\s]?\d{2,3}', raw)
    if m:
        phone = m.group(0).strip()

    rest = re.sub(r'(?:\+?7|8)\s*[\(\-]?\d{3,4}[\)\-]?\s*\d{3}[\-\s]?\d{2,3}', '', raw)
    rest = re.sub(r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b', '', rest)
    address = re.sub(r'\s+', ' ', rest).strip(' ,;')
    return phone, email, address


def parse_operator_page(html):
    """Парсит HTML страницы оператора РКН -> dict."""
    soup = BeautifulSoup(html, 'lxml')
    data = {}

    tbl = soup.find('table', id='tblGeneral')
    kv = {}
    if tbl:
        for tr in tbl.find_all('tr'):
            tds = tr.find_all('td')
            if len(tds) >= 2:
                key = _text(tds[0]).lower()
                val = tds[1].get_text('\n', strip=True)
                kv[key] = val

    def _get(substr):
        for k, v in kv.items():
            if substr in k:
                return v
        return ''

    data['rkn_regnum'] = _get('регистрационный номер')
    data['rkn_name'] = _get('наименование оператора')
    data['rkn_inn'] = _get('инн')
    data['rkn_address'] = _get('юридический адрес')
    data['rkn_purpose'] = _get('цель обработки')
    data['rkn_responsible'] = _get('ответственных за организацию')

    raw_contacts = _get('контактных телефонов')
    phone, email, address = _parse_contacts(raw_contacts)
    data['rkn_phone'] = phone
    data['rkn_email'] = email
    data['rkn_contact_address'] = address
    data['rkn_contacts_raw'] = raw_contacts

    return data


def parse_and_save_rkn(inn):
    """Читает data/rkn_pages/<regnum>.html (regnum берёт из БД), парсит, обновляет БД."""
    company = storage.get_company(inn)
    if not company:
        print(f'[rkn_parse] компания {inn} не найдена в БД')
        return None
    regnum = company.get('rkn_regnum')
    if not regnum:
        print(f'[rkn_parse] у компании {inn} нет rkn_regnum')
        return None

    safe = re.sub(r'[^0-9A-Za-z\-_]', '_', str(regnum))
    path = os.path.join(RKN_PAGES_DIR, f'{safe}.html')
    if not os.path.exists(path):
        print(f'[rkn_parse] файл не найден: {path}')
        return None
    with open(path, 'r', encoding='utf-8') as f:
        html = f.read()
    data = parse_operator_page(html)

    fields = {
        'rkn_regnum': data.get('rkn_regnum') or regnum,
        'rkn_status': 'parsed',
        'rkn_phone': data.get('rkn_phone', ''),
        'rkn_email': data.get('rkn_email', ''),
        'rkn_address': data.get('rkn_address', ''),
        'rkn_purpose': data.get('rkn_purpose', ''),
        'rkn_responsible': data.get('rkn_responsible', ''),
    }
    storage.update_company(inn, **fields)

    resp = data.get('rkn_responsible', '').strip()
    if resp:
        pid = storage.upsert_person(resp, data.get('rkn_inn') or None, is_legal=0)
        storage.add_company_person(company['id'], pid, 'Ответственный за ПДн', '', '', 'rkn')
        if data.get('rkn_phone'):
            storage.add_contact(company['id'], 'phone', data['rkn_phone'], 'rkn')
        if data.get('rkn_email'):
            storage.add_contact(company['id'], 'email', data['rkn_email'], 'rkn')
        if data.get('rkn_contact_address'):
            storage.add_contact(company['id'], 'address', data['rkn_contact_address'], 'rkn')
        # «Сырые» контакты — как ввёл человек (может быть некорректно)
        raw = (data.get('rkn_contacts_raw') or '').strip()
        if raw:
            storage.add_contact(company['id'], 'raw', raw, 'rkn')

    print(f'[rkn_parse] {inn}: regnum={fields["rkn_regnum"]}, ответственный={resp or "—"}, телефон={fields["rkn_phone"] or "—"}, email={fields["rkn_email"] or "—"}')
    return data