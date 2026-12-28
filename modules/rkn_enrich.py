# -*- coding: utf-8 -*-
import os
import re
from bs4 import BeautifulSoup
from config import RKN_SEARCH_URL, RKN_OPERATOR_URL, DATA_DIR
from modules.fetcher import fetch_rkn, sleep_rkn
from modules import storage

RKN_SEARCH_DIR = os.path.join(DATA_DIR, 'rkn_search')
RKN_PAGES_DIR = os.path.join(DATA_DIR, 'rkn_pages')
os.makedirs(RKN_SEARCH_DIR, exist_ok=True)
os.makedirs(RKN_PAGES_DIR, exist_ok=True)


def find_regnum(inn):
    """Этап 1: поиск по ИНН -> regnum. Возвращает (regnum, html) или (None, html)."""
    url = RKN_SEARCH_URL.format(inn=inn)
    try:
        html = fetch_rkn(url)
        sleep_rkn()
    except Exception as e:
        print(f'[rkn_enrich] ошибка поиска по ИНН {inn}: {e}')
        return None, None

    soup = BeautifulSoup(html, 'lxml')
    # regnum обычно в теге <nobr> или в ссылке с regn=
    nobr = soup.find('nobr')
    if nobr:
        regnum = nobr.get_text(strip=True)
        return regnum, html
    # fallback: ищем ссылку с regn=
    a = soup.find('a', href=re.compile(r'regn='))
    if a:
        m = re.search(r'regn=([0-9\-]+)', a['href'])
        if m:
            return m.group(1), html
    return None, html


def fetch_operator_page(regnum):
    """Этап 2: страница оператора по regnum. Возвращает HTML или None."""
    url = RKN_OPERATOR_URL.format(regn=regnum)
    try:
        html = fetch_rkn(url)
        sleep_rkn()
        return html
    except Exception as e:
        print(f'[rkn_enrich] ошибка загрузки оператора {regnum}: {e}')
        return None


def save_search_page(inn, html):
    if not html:
        return None
    path = os.path.join(RKN_SEARCH_DIR, f'{inn}.html')
    with open(path, 'w', encoding='utf-8') as f:
        f.write(html)
    return path


def save_operator_page(regnum, html):
    if not html:
        return None
    safe = re.sub(r'[^0-9A-Za-z\-_]', '_', str(regnum))
    path = os.path.join(RKN_PAGES_DIR, f'{safe}.html')
    with open(path, 'w', encoding='utf-8') as f:
        f.write(html)
    return path


def enrich_company_rkn(inn):
    """Полный цикл для одной компании: ИНН -> regnum -> страница оператора.
    Сохраняет HTML и обновляет rkn_regnum/rkn_status в БД."""
    company = storage.get_company(inn)
    if not company:
        print(f'[rkn_enrich] компания {inn} не найдена в БД')
        return None

    regnum, search_html = find_regnum(inn)
    if search_html:
        save_search_page(inn, search_html)

    if not regnum:
        storage.update_company(inn, rkn_status='not_found')
        print(f'[rkn_enrich] {inn}: не найден в РКН')
        return None

    storage.update_company(inn, rkn_regnum=regnum, rkn_status='found')
    op_html = fetch_operator_page(regnum)
    if op_html:
        save_operator_page(regnum, op_html)
        print(f'[rkn_enrich] {inn}: regnum={regnum}, страница сохранена ({len(op_html)} байт)')
    else:
        print(f'[rkn_enrich] {inn}: regnum={regnum}, но страница оператора не загрузилась')
    return regnum