# -*- coding: utf-8 -*-
from concurrent.futures import ThreadPoolExecutor, as_completed
from config import CHECKO_WORKERS
from modules import storage
from modules.checko_enrich import enrich_company
from modules.checko_parse import parse_and_save


def process_one(inn):
    """Одна компания: скачать карточку + распарсить."""
    try:
        path = enrich_company(inn)
        if not path:
            return (inn, False, 'download failed')
        cid = parse_and_save(inn)
        return (inn, True, f'cid={cid}')
    except Exception as e:
        return (inn, False, str(e))


def main():
    storage.init_db()
    companies = storage.get_companies_for_checko()
    total = len(companies)
    if total == 0:
        print('[worker_checko] нет компаний для обогащения')
        return
    print(f'[worker_checko] компаний к обогащению: {total}, потоков: {CHECKO_WORKERS}')

    run_id = storage.create_run('checko_enrich', {'workers': CHECKO_WORKERS}, total)
    processed = success = errors = 0

    with ThreadPoolExecutor(max_workers=CHECKO_WORKERS) as ex:
        futures = {ex.submit(process_one, c['inn']): c['inn'] for c in companies}
        for fut in as_completed(futures):
            inn, ok, msg = fut.result()
            processed += 1
            if ok:
                success += 1
                print(f'[worker_checko] {inn}: OK ({msg})')
            else:
                errors += 1
                print(f'[worker_checko] {inn}: FAIL ({msg})')
            storage.finish_run(run_id, processed=processed, success=success, errors=errors, status='running')

    storage.finish_run(run_id, processed=processed, success=success, errors=errors, status='done')
    print(f'[worker_checko] готово: {success} успешно, {errors} ошибок')


if __name__ == '__main__':
    main()