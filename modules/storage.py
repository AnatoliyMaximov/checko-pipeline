# -*- coding: utf-8 -*-
import sqlite3
import json
from datetime import datetime
from config import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS companies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    inn TEXT UNIQUE,
    ogrn TEXT,
    kpp TEXT,
    okpo TEXT,
    name_short TEXT,
    name_full TEXT,
    checko_url TEXT,
    activity TEXT,
    okved_main TEXT,
    address TEXT,
    director TEXT,
    reg_date TEXT,
    revenue TEXT,
    revenue_num INTEGER,
    profit TEXT,
    profit_num INTEGER,
    capital TEXT,
    capital_num INTEGER,
    assets TEXT,
    assets_num INTEGER,
    own_capital TEXT,
    own_capital_num INTEGER,
    phones TEXT,
    emails TEXT,
    websites TEXT,
    founders TEXT,
    employees TEXT,
    taxes TEXT,
    smb TEXT,
    licenses TEXT,
    trademarks TEXT,
    leasing TEXT,
    rkn_regnum TEXT,
    rkn_status TEXT,
    rkn_phone TEXT,
    rkn_email TEXT,
    rkn_address TEXT,
    rkn_purpose TEXT,
    rkn_responsible TEXT,
    segment TEXT,
    tags TEXT,
    enrich_status TEXT DEFAULT 'new',
    last_enriched_at TEXT,
    last_seen_at TEXT,
    created_at TEXT,
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT,
    finished_at TEXT,
    stage TEXT,
    params TEXT,
    total INTEGER,
    processed INTEGER,
    success INTEGER,
    errors INTEGER,
    status TEXT
);
CREATE TABLE IF NOT EXISTS persons (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    inn TEXT,
    fio TEXT,
    is_legal INTEGER DEFAULT 0,
    created_at TEXT,
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS company_persons (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id INTEGER,
    person_id INTEGER,
    role TEXT,
    share TEXT,
    since TEXT,
    source TEXT,
    created_at TEXT
);
CREATE TABLE IF NOT EXISTS contacts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id INTEGER,
    type TEXT,
    value TEXT,
    source TEXT,
    created_at TEXT
);
CREATE TABLE IF NOT EXISTS raw_rows (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    file_name TEXT,
    sheet_name TEXT,
    row_num INTEGER,
    data TEXT,
    created_at TEXT
);
CREATE TABLE IF NOT EXISTS normalized_rows (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    raw_id INTEGER,
    inn TEXT,
    name_short TEXT,
    activity TEXT,
    address TEXT,
    director TEXT,
    reg_date TEXT,
    date_type TEXT,
    created_at TEXT
);
CREATE TABLE IF NOT EXISTS validation_report (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    normalized_id INTEGER,
    field TEXT,
    problem TEXT,
    value TEXT,
    created_at TEXT
);
CREATE TABLE IF NOT EXISTS column_map (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    file_name TEXT,
    sheet_name TEXT,
    column_name TEXT,
    field TEXT,
    confidence REAL,
    created_at TEXT
);
"""

STATUS_NEW = 'new'
STATUS_CHECKO_DONE = 'checko_done'
STATUS_RKN_DONE = 'rkn_done'
STATUS_FULLY_DONE = 'fully_done'
STATUS_ERROR = 'error'
STATUS_NOT_FOUND = 'not_found'

BASE_FIELDS = {
    'name_short', 'name_full', 'checko_url', 'activity', 'address',
    'director', 'reg_date', 'revenue', 'profit', 'capital',
    'revenue_num', 'profit_num', 'capital_num',
}

ENRICHED_STATUSES = {STATUS_CHECKO_DONE, STATUS_RKN_DONE, STATUS_FULLY_DONE}


def get_conn():
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA journal_mode=WAL')
    return conn


def migrate(conn):
    """Добавляет новые колонки в существующие таблицы, если их нет."""
    def cols(table):
        return {r[1] for r in conn.execute(f'PRAGMA table_info({table})').fetchall()}
    c = cols('companies')
    for name, typ in [
        ('okpo', 'TEXT'),
        ('assets', 'TEXT'), ('assets_num', 'INTEGER'),
        ('own_capital', 'TEXT'), ('own_capital_num', 'INTEGER'),
        ('last_seen_at', 'TEXT'),
    ]:
        if name not in c:
            conn.execute(f'ALTER TABLE companies ADD COLUMN {name} {typ}')
    p = cols('persons')
    if 'is_legal' not in p:
        conn.execute('ALTER TABLE persons ADD COLUMN is_legal INTEGER DEFAULT 0')
    n = cols('normalized_rows')
    if 'date_type' not in n:
        conn.execute('ALTER TABLE normalized_rows ADD COLUMN date_type TEXT')
    conn.commit()


def init_db():
    conn = get_conn()
    conn.executescript(SCHEMA)
    conn.commit()
    migrate(conn)
    conn.close()


def upsert_company(data: dict):
    """Базовый upsert (для обогащения и ручных правок): обновляет все переданные поля."""
    conn = get_conn()
    now = datetime.utcnow().isoformat()
    inn = (data.get('inn') or '').strip()
    if not inn:
        conn.close()
        raise ValueError('inn is required')

    row = conn.execute('SELECT id FROM companies WHERE inn = ?', (inn,)).fetchone()
    if row:
        fields = [k for k in data.keys() if k not in ('inn',)]
        if not fields:
            conn.close()
            return row['id']
        sets = ', '.join(f'{k} = ?' for k in fields)
        vals = [data[k] for k in fields] + [now, inn]
        conn.execute(f'UPDATE companies SET {sets}, updated_at = ? WHERE inn = ?', vals)
        cid = row['id']
    else:
        d = dict(data)
        d.setdefault('created_at', now)
        d['updated_at'] = now
        cols_ = ', '.join(d.keys())
        qs = ', '.join('?' for _ in d)
        cur = conn.execute(f'INSERT INTO companies ({cols_}) VALUES ({qs})', list(d.values()))
        cid = cur.lastrowid
    conn.commit()
    conn.close()
    return cid


def upsert_from_search(data: dict):
    """Upsert при вкиде HTML-выдачи.
    - если компании нет — INSERT (enrich_status='new', created_at=now, last_seen_at=now);
    - если есть и обогащена (checko_done/rkn_done/fully_done) — НЕ трогаем (только last_seen_at);
    - если есть и new/error — обновляем базовые поля (BASE_FIELDS), статус не сбрасываем.
    """
    conn = get_conn()
    now = datetime.utcnow().isoformat()
    inn = (data.get('inn') or '').strip()
    if not inn:
        conn.close()
        raise ValueError('inn is required')

    row = conn.execute('SELECT * FROM companies WHERE inn = ?', (inn,)).fetchone()
    if row:
        status = row['enrich_status'] or STATUS_NEW
        if status in ENRICHED_STATUSES:
            conn.execute('UPDATE companies SET last_seen_at = ? WHERE inn = ?', (now, inn))
            cid = row['id']
        else:
            fields = [k for k in data.keys() if k in BASE_FIELDS]
            if fields:
                sets = ', '.join(f'{k} = ?' for k in fields)
                vals = [data[k] for k in fields] + [now, now, inn]
                conn.execute(
                    f'UPDATE companies SET {sets}, last_seen_at = ?, updated_at = ? WHERE inn = ?',
                    vals
                )
            else:
                conn.execute('UPDATE companies SET last_seen_at = ? WHERE inn = ?', (now, inn))
            cid = row['id']
    else:
        d = dict(data)
        d.setdefault('enrich_status', STATUS_NEW)
        d.setdefault('created_at', now)
        d['last_seen_at'] = now
        d['updated_at'] = now
        cols_ = ', '.join(d.keys())
        qs = ', '.join('?' for _ in d)
        cur = conn.execute(f'INSERT INTO companies ({cols_}) VALUES ({qs})', list(d.values()))
        cid = cur.lastrowid
    conn.commit()
    conn.close()
    return cid


def get_companies(limit=None, offset=0):
    conn = get_conn()
    q = 'SELECT * FROM companies ORDER BY id'
    if limit:
        q += f' LIMIT {int(limit)} OFFSET {int(offset)}'
    rows = conn.execute(q).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_companies_for_checko():
    """Компании, которым нужно обогащение Checko."""
    conn = get_conn()
    rows = conn.execute(
        "SELECT * FROM companies WHERE checko_url IS NOT NULL AND checko_url != '' "
        "AND (enrich_status IS NULL OR enrich_status NOT IN ('checko_done', 'fully_done'))"
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_companies_for_rkn():
    """Компании, которым нужно обогащение РКН."""
    conn = get_conn()
    rows = conn.execute(
        "SELECT * FROM companies WHERE (rkn_regnum IS NULL OR rkn_regnum = '') "
        "AND (enrich_status IS NULL OR enrich_status NOT IN ('rkn_done', 'fully_done'))"
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_company(inn):
    conn = get_conn()
    row = conn.execute('SELECT * FROM companies WHERE inn = ?', (inn,)).fetchone()
    conn.close()
    return dict(row) if row else None


def update_company(inn, **fields):
    if not fields:
        return
    conn = get_conn()
    now = datetime.utcnow().isoformat()
    sets = ', '.join(f'{k} = ?' for k in fields)
    vals = list(fields.values()) + [now, inn]
    conn.execute(f'UPDATE companies SET {sets}, updated_at = ? WHERE inn = ?', vals)
    conn.commit()
    conn.close()


def count_companies():
    conn = get_conn()
    n = conn.execute('SELECT COUNT(*) FROM companies').fetchone()[0]
    conn.close()
    return n


def create_run(stage, params=None, total=0):
    conn = get_conn()
    cur = conn.execute(
        'INSERT INTO runs (started_at, stage, params, total, processed, success, errors, status) '
        'VALUES (?, ?, ?, ?, 0, 0, 0, ?)',
        (datetime.utcnow().isoformat(), stage, json.dumps(params or {}, ensure_ascii=False), total, 'running')
    )
    conn.commit()
    rid = cur.lastrowid
    conn.close()
    return rid


def finish_run(run_id, processed=0, success=0, errors=0, status='done'):
    conn = get_conn()
    conn.execute(
        'UPDATE runs SET finished_at = ?, processed = ?, success = ?, errors = ?, status = ? WHERE id = ?',
        (datetime.utcnow().isoformat(), processed, success, errors, status, run_id)
    )
    conn.commit()
    conn.close()


# ---------- persons / company_persons / contacts ----------

def upsert_person(fio, inn=None, is_legal=0):
    conn = get_conn()
    now = datetime.utcnow().isoformat()
    fio = (fio or '').strip()
    inn = (inn or '').strip()
    if not fio:
        conn.close()
        return None
    if inn:
        row = conn.execute('SELECT id FROM persons WHERE fio = ? AND inn = ?', (fio, inn)).fetchone()
    else:
        row = conn.execute('SELECT id FROM persons WHERE fio = ?', (fio,)).fetchone()
    if row:
        pid = row['id']
    else:
        cur = conn.execute(
            'INSERT INTO persons (inn, fio, is_legal, created_at, updated_at) VALUES (?, ?, ?, ?, ?)',
            (inn or None, fio, is_legal, now, now)
        )
        pid = cur.lastrowid
    conn.commit()
    conn.close()
    return pid


def add_company_person(company_id, person_id, role, share='', since='', source='checko'):
    if not company_id or not person_id:
        return
    conn = get_conn()
    now = datetime.utcnow().isoformat()
    row = conn.execute(
        'SELECT id FROM company_persons WHERE company_id = ? AND person_id = ? AND role = ?',
        (company_id, person_id, role)
    ).fetchone()
    if row:
        conn.execute(
            'UPDATE company_persons SET share = ?, since = ?, source = ? WHERE id = ?',
            (share, since, source, row['id'])
        )
    else:
        conn.execute(
            'INSERT INTO company_persons (company_id, person_id, role, share, since, source, created_at) '
            'VALUES (?, ?, ?, ?, ?, ?, ?)',
            (company_id, person_id, role, share, since, source, now)
        )
    conn.commit()
    conn.close()


def add_contact(company_id, ctype, value, source='checko'):
    if not company_id or not value:
        return
    conn = get_conn()
    now = datetime.utcnow().isoformat()
    row = conn.execute(
        'SELECT id, source FROM contacts WHERE company_id = ? AND type = ? AND value = ?',
        (company_id, ctype, value)
    ).fetchone()
    if row:
        src = row['source'] or ''
        if source not in src.split(','):
            new_src = (src + ',' + source) if src else source
            conn.execute('UPDATE contacts SET source = ? WHERE id = ?', (new_src, row['id']))
        conn.commit()
        conn.close()
        return
    conn.execute(
        'INSERT INTO contacts (company_id, type, value, source, created_at) VALUES (?, ?, ?, ?, ?)',
        (company_id, ctype, value, source, now)
    )
    conn.commit()
    conn.close()


def get_company_persons(company_id):
    conn = get_conn()
    rows = conn.execute(
        'SELECT p.fio, p.inn, p.is_legal, cp.role, cp.share, cp.since, cp.source '
        'FROM company_persons cp JOIN persons p ON p.id = cp.person_id '
        'WHERE cp.company_id = ?', (company_id,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_company_contacts(company_id):
    conn = get_conn()
    rows = conn.execute(
        'SELECT type, value, source FROM contacts WHERE company_id = ?', (company_id,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


# ---------- raw_rows / normalized_rows / validation_report ----------

def add_raw_row(file_name, sheet_name, row_num, data):
    conn = get_conn()
    now = datetime.utcnow().isoformat()
    cur = conn.execute(
        'INSERT INTO raw_rows (file_name, sheet_name, row_num, data, created_at) VALUES (?, ?, ?, ?, ?)',
        (file_name, sheet_name, row_num, json.dumps(data, ensure_ascii=False), now)
    )
    conn.commit()
    rid = cur.lastrowid
    conn.close()
    return rid


def get_raw_rows():
    conn = get_conn()
    rows = conn.execute('SELECT * FROM raw_rows ORDER BY id').fetchall()
    conn.close()
    return [dict(r) for r in rows]


def clear_raw_rows():
    conn = get_conn()
    conn.execute('DELETE FROM raw_rows')
    conn.commit()
    conn.close()


def add_normalized_row(raw_id, inn, name_short, activity, address, director, reg_date, date_type=''):
    conn = get_conn()
    now = datetime.utcnow().isoformat()
    cur = conn.execute(
        'INSERT INTO normalized_rows (raw_id, inn, name_short, activity, address, director, reg_date, date_type, created_at) '
        'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
        (raw_id, inn, name_short, activity, address, director, reg_date, date_type, now)
    )
    conn.commit()
    rid = cur.lastrowid
    conn.close()
    return rid


def get_normalized_rows():
    conn = get_conn()
    rows = conn.execute('SELECT * FROM normalized_rows ORDER BY id').fetchall()
    conn.close()
    return [dict(r) for r in rows]


def clear_normalized_rows():
    conn = get_conn()
    conn.execute('DELETE FROM normalized_rows')
    conn.commit()
    conn.close()


def add_validation_issue(normalized_id, field, problem, value):
    conn = get_conn()
    now = datetime.utcnow().isoformat()
    conn.execute(
        'INSERT INTO validation_report (normalized_id, field, problem, value, created_at) VALUES (?, ?, ?, ?, ?)',
        (normalized_id, field, problem, value, now)
    )
    conn.commit()
    conn.close()


def get_validation_report():
    conn = get_conn()
    rows = conn.execute('SELECT * FROM validation_report ORDER BY id').fetchall()
    conn.close()
    return [dict(r) for r in rows]


def clear_validation_report():
    conn = get_conn()
    conn.execute('DELETE FROM validation_report')
    conn.commit()
    conn.close()


# ---------- column_map ----------

def add_column_map(file_name, sheet_name, column_name, field, confidence):
    conn = get_conn()
    now = datetime.utcnow().isoformat()
    conn.execute(
        'INSERT INTO column_map (file_name, sheet_name, column_name, field, confidence, created_at) '
        'VALUES (?, ?, ?, ?, ?, ?)',
        (file_name, sheet_name, column_name, field, confidence, now)
    )
    conn.commit()
    conn.close()


def get_column_map():
    conn = get_conn()
    rows = conn.execute('SELECT * FROM column_map ORDER BY id').fetchall()
    conn.close()
    return [dict(r) for r in rows]


def clear_column_map():
    conn = get_conn()
    conn.execute('DELETE FROM column_map')
    conn.commit()
    conn.close()


if __name__ == '__main__':
    init_db()
    print('DB initialized at', DB_PATH)
    print('companies:', count_companies())