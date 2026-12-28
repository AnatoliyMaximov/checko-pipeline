# -*- coding: utf-8 -*-
from concurrent.futures import ThreadPoolExecutor, as_completed
from config import RKN_WORKERS
from modules import storage
from modules.rkn_enrich import enrich_company_rkn
from modules.rkn_parse import parse_and_save_rkn


def process_one(inn):
    """Одна компания: ИНН -> regnum -> страница оператора -> парсинг."""
    try:
        regnum = enrich_company_rkn(inn)
        if not regnum:
            storage.update_company(inn, rkn_status='not_found')
            return (inn, False, 'not found')
        data = parse_and_save_rkn(inn)
        return (inn, True, f'regnum={regnum}')
    except Exception as e:
        return (inn, False, str(e))


def main():
    storage.init_db()
    companies = storage.get_companies_for_rkn()
    total = len(companies)
    if total == 0:
        print('[worker_rkn] нет компаний для обогащения')
        return
    print(f'[worker_rkn] компаний к обогащению: {total}, потоков: {RKN_WORKERS}')

    run_id = storage.create_run('rkn_enrich', {'workers': RKN_WORKERS}, total)
    processed = success = errors = 0

    with ThreadPoolExecutor(max_workers=RKN_WORKERS) as ex:
        futures = {ex.submit(process_one, c['inn']): c['inn'] for c in companies}
        for fut in as_completed(futures):
            inn, ok, msg = fut.result()
            processed += 1
            if ok:
                success += 1
                print(f'[worker_rkn] {inn}: OK ({msg})')
            else:
                errors += 1
                print(f'[worker_rkn] {inn}: FAIL ({msg})')
            storage.finish_run(run_id, processed=processed, success=success, errors=errors, status='running')

    storage.finish_run(run_id, processed=processed, success=success, errors=errors, status='done')
    print(f'[worker_rkn] готово: {success} успешно, {errors} ошибок')


if __name__ == '__main__':
    main()