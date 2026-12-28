# -*- coding: utf-8 -*-
"""Проверка: импорт модулей + доступ к БД + количество компаний."""
import sys


def main():
    print('Python:', sys.version)
    print('Executable:', sys.executable)
    print()

    try:
        from modules import storage
        print('[OK] modules.storage')
    except Exception as e:
        print('[FAIL] modules.storage:', e)
        return

    try:
        from modules import fetcher
        print('[OK] modules.fetcher')
    except Exception as e:
        print('[FAIL] modules.fetcher:', e)

    try:
        from modules import checko_search
        print('[OK] modules.checko_search')
    except Exception as e:
        print('[FAIL] modules.checko_search:', e)

    try:
        from modules import checko_enrich
        print('[OK] modules.checko_enrich')
    except Exception as e:
        print('[FAIL] modules.checko_enrich:', e)

    try:
        from modules import checko_parse
        print('[OK] modules.checko_parse')
    except Exception as e:
        print('[FAIL] modules.checko_parse:', e)

    try:
        from modules import rkn_enrich
        print('[OK] modules.rkn_enrich')
    except Exception as e:
        print('[FAIL] modules.rkn_enrich:', e)

    try:
        from modules import rkn_parse
        print('[OK] modules.rkn_parse')
    except Exception as e:
        print('[FAIL] modules.rkn_parse:', e)

    print()
    try:
        storage.init_db()
        n = storage.count_companies()
        print(f'[OK] БД доступна, компаний: {n}')
    except Exception as e:
        print('[FAIL] БД:', e)
        return

    # пример: первая компания
    rows = storage.get_companies(limit=1)
    if rows:
        c = rows[0]
        print(f'[OK] Пример компании: inn={c["inn"]}, name={c["name_short"]}, status={c["enrich_status"]}')
    else:
        print('[WARN] В БД нет компаний')

    print()
    print('Всё работает.')


if __name__ == '__main__':
    main()