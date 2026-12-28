# -*- coding: utf-8 -*-
import os
from config import CHECKO_BASE_URL, DATA_DIR
from modules.fetcher import fetch_checko, sleep_checko
from modules import storage

CHECKO_PAGES_DIR = os.path.join(DATA_DIR, 'checko_pages')
os.makedirs(CHECKO_PAGES_DIR, exist_ok=True)


def build_company_url(checko_url):
    """Склеивает базовый URL Checko с относительным путём карточки."""
    if not checko_url:
        return None
    if checko_url.startswith('http'):
        return checko_url
    return CHECKO_BASE_URL.rstrip('/') + '/' + checko_url.lstrip('/')


def page_filename(inn, ogrn=''):
    """Имя файла для сохранения HTML: по ИНН, если нет — по ОГРН."""
    key = (inn or ogrn or 'unknown').strip()
    return os.path.join(CHECKO_PAGES_DIR, f'{key}.html')


def fetch_company_page(checko_url):
    """Скачивает HTML карточки компании через fetch_checko. Возвращает HTML или None."""
    url = build_company_url(checko_url)
    if not url:
        return None
    try:
        html = fetch_checko(url)
        sleep_checko()
        return html
    except Exception as e:
        print(f'[checko_enrich] ошибка загрузки {url}: {e}')
        return None


def save_company_page(inn, ogrn, html):
    """Сохраняет HTML карточки в data/checko_pages/ (вспомогательный файл)."""
    if not html:
        return None
    path = page_filename(inn, ogrn)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(html)
    return path


def enrich_company(inn):
    """Обогащает компанию из БД: качает карточку Checko и сохраняет HTML.
    Парсинг карточки будет отдельным шагом (checko_parse.py)."""
    company = storage.get_company(inn)
    if not company:
        print(f'[checko_enrich] компания {inn} не найдена в БД')
        return None
    checko_url = company.get('checko_url')
    if not checko_url:
        print(f'[checko_enrich] у компании {inn} нет checko_url')
        return None
    html = fetch_company_page(checko_url)
    if not html:
        return None
    path = save_company_page(inn, company.get('ogrn'), html)
    print(f'[checko_enrich] {inn}: сохранено {len(html)} байт в {path}')
    return path