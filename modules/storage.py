# -*- coding: utf-8 -*-
import sqlite3
import json
import re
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
    company_id INTEGER,
    needs_review INTEGER DEFAULT 0,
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
CREATE TABLE IF NOT EXISTS merge_proposals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    normalized_id INTEGER,
    company_id INTEGER,
    inn TEXT,
    proposal_type TEXT,
    field TEXT,
    old_value TEXT,
    new_value TEXT,
    status TEXT DEFAULT 'pending',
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

MERGE_FIELDS = ['name_short', 'activity', 'address', 'director', 'reg_date']

def get_conn():
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA journal_mode=WAL')
    return conn

def migrate(conn):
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
    if 'company_id' not in n:
        conn.execute('ALTER TABLE normalized_rows ADD COLUMN company_id INTEGER')
    if 'needs_review' not in n:
        conn.execute('ALTER TABLE normalized_rows ADD COLUMN needs_review INTEGER DEFAULT 0')
    conn.execute("""
        CREATE TABLE IF NOT EXISTS merge_proposals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            normalized_id INTEGER,
            company_id INTEGER,
            inn TEXT,
            proposal_type TEXT,
            field TEXT,
            old_value TEXT,
            new_value TEXT,
            status TEXT DEFAULT 'pending',
            created_at TEXT
        )
    """)
    conn.commit()

def init_db():
    conn = get_conn()
    conn.executescript(SCHEMA)
    conn.commit()
    migrate(conn)
    conn.close()

def upsert_company(data: dict):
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
    conn = get_conn()
    rows = conn.execute(
        "SELECT * FROM companies WHERE checko_url IS NOT NULL AND checko_url != '' "
        "AND (enrich_status IS NULL OR enrich_status NOT IN ('checko_done', 'fully_done'))"
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]

def get_companies_for_rkn():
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

def add_normalized_row(raw_id, inn, name_short, activity, address, director, reg_date, date_type='', company_id=None, needs_review=0):
    conn = get_conn()
    now = datetime.utcnow().isoformat()
    cur = conn.execute(
        'INSERT INTO normalized_rows (raw_id, inn, name_short, activity, address, director, reg_date, date_type, company_id, needs_review, created_at) '
        'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
        (raw_id, inn, name_short, activity, address, director, reg_date, date_type, company_id, needs_review, now)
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

def link_to_companies():
    conn = get_conn()
    rows = conn.execute('SELECT * FROM normalized_rows').fetchall()
    linked = 0
    review = 0
    for r in rows:
        inn = (r['inn'] or '').strip()
        cid = None
        needs = 0
        if re.fullmatch(r'\d{10}', inn):
            c = conn.execute('SELECT id FROM companies WHERE inn = ?', (inn,)).fetchone()
            if c:
                cid = c['id']
                needs = 1
                review += 1
            linked += 1
        conn.execute(
            'UPDATE normalized_rows SET company_id = ?, needs_review = ? WHERE id = ?',
            (cid, needs, r['id'])
        )
    conn.commit()
    conn.close()
    return linked, review

def generate_merge_proposals(clear=True):
    conn = get_conn()
    now = datetime.utcnow().isoformat()
    
    if clear:
        conn.execute('DELETE FROM merge_proposals')
    
    rows = conn.execute('SELECT * FROM normalized_rows').fetchall()
    proposals_count = 0
    by_type = {'add': 0, 'update': 0, 'add_new': 0}
    
    for r in rows:
        nid = r['id']
        inn = (r['inn'] or '').strip()
        cid = r['company_id']
        
        if cid:
            company = conn.execute('SELECT * FROM companies WHERE id = ?', (cid,)).fetchone()
            if not company:
                continue
            for field in MERGE_FIELDS:
                old_val = (company[field] or '').strip() if company[field] else ''
                new_val = (r[field] or '').strip() if r[field] else ''
                
                if not new_val:
                    continue
                if old_val == new_val:
                    continue
                
                ptype = 'add' if not old_val else 'update'
                conn.execute(
                    'INSERT INTO merge_proposals (normalized_id, company_id, inn, proposal_type, field, old_value, new_value, status, created_at) '
                    'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
                    (nid, cid, inn, ptype, field, old_val or None, new_val, 'pending', now)
                )
                proposals_count += 1
                by_type[ptype] += 1
        else:
            conn.execute(
                'INSERT INTO merge_proposals (normalized_id, company_id, inn, proposal_type, field, old_value, new_value, status, created_at) '
                'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
                (nid, None, inn, 'add_new', '*', None,
                 json.dumps({f: (r[f] or '') for f in MERGE_FIELDS}, ensure_ascii=False),
                 'pending', now)
            )
            proposals_count += 1
            by_type['add_new'] += 1
    
    conn.commit()
    conn.close()
    return proposals_count, by_type

def get_merge_proposals(status='pending', company_id=None, inn=None, limit=100, offset=0):
    conn = get_conn()
    q = 'SELECT * FROM merge_proposals WHERE status = ?'
    params = [status]
    if company_id is not None:
        q += ' AND company_id = ?'
        params.append(company_id)
    if inn is not None:
        q += ' AND inn = ?'
        params.append(inn)
    q += ' ORDER BY id LIMIT ? OFFSET ?'
    params.extend([limit, offset])
    rows = conn.execute(q, params).fetchall()
    conn.close()
    return [dict(r) for r in rows]

def count_pending_proposals():
    conn = get_conn()
    n = conn.execute("SELECT COUNT(*) FROM merge_proposals WHERE status = 'pending'").fetchone()[0]
    conn.close()
    return n

def count_proposals_by_type():
    conn = get_conn()
    rows = conn.execute(
        "SELECT proposal_type, COUNT(*) as cnt FROM merge_proposals WHERE status = 'pending' GROUP BY proposal_type"
    ).fetchall()
    conn.close()
    return {r['proposal_type']: r['cnt'] for r in rows}

def apply_proposal(proposal_id, action):
    if action not in ('approve', 'reject'):
        raise ValueError(f'invalid action: {action}')
    
    conn = get_conn()
    p = conn.execute('SELECT * FROM merge_proposals WHERE id = ?', (proposal_id,)).fetchone()
    if not p:
        conn.close()
        return False
    
    if action == 'approve':
        if p['proposal_type'] == 'add_new':
            try:
                new_data = json.loads(p['new_value']) if p['new_value'] else {}
                new_data['inn'] = p['inn']
                upsert_company(new_data)
            except Exception:
                conn.close()
                raise
        elif p['proposal_type'] in ('add', 'update'):
            conn.execute(
                f'UPDATE companies SET {p["field"]} = ?, updated_at = ? WHERE id = ?',
                (p['new_value'], datetime.utcnow().isoformat(), p['company_id'])
            )
    
    conn.execute(
        "UPDATE merge_proposals SET status = ? WHERE id = ?",
        (action, proposal_id)
    )
    conn.commit()
    conn.close()
    return True

def apply_all_approved_for_company(company_id):
    conn = get_conn()
    proposals = conn.execute(
        "SELECT * FROM merge_proposals WHERE company_id = ? AND status = 'pending'",
        (company_id,)
    ).fetchall()
    conn.close()
    
    applied = 0
    for p in proposals:
        apply_proposal(p['id'], 'approve')
        applied += 1
    return applied

def reject_all_for_company(company_id):
    conn = get_conn()
    cur = conn.execute(
        "UPDATE merge_proposals SET status = 'rejected' WHERE company_id = ? AND status = 'pending'",
        (company_id,)
    )
    n = cur.rowcount
    conn.commit()
    conn.close()
    return n

def apply_all_pending():
    conn = get_conn()
    proposals = conn.execute(
        "SELECT * FROM merge_proposals WHERE status = 'pending' ORDER BY id"
    ).fetchall()
    conn.close()
    
    applied = 0
    for p in proposals:
        apply_proposal(p['id'], 'approve')
        applied += 1
    return applied

def clear_merge_proposals(status=None):
    conn = get_conn()
    if status:
        conn.execute('DELETE FROM merge_proposals WHERE status = ?', (status,))
    else:
        conn.execute('DELETE FROM merge_proposals')
    conn.commit()
    conn.close()

def get_companies_by_status():
    conn = get_conn()
    rows = conn.execute(
        "SELECT enrich_status, COUNT(*) as cnt FROM companies GROUP BY enrich_status"
    ).fetchall()
    conn.close()
    result = {}
    for r in rows:
        status = r['enrich_status'] or 'new'
        result[status] = r['cnt']
    return result

def count_normalized_rows():
    conn = get_conn()
    n = conn.execute('SELECT COUNT(*) FROM normalized_rows').fetchone()[0]
    conn.close()
    return n

def count_raw_rows():
    conn = get_conn()
    n = conn.execute('SELECT COUNT(*) FROM raw_rows').fetchone()[0]
    conn.close()
    return n

# ---------- Analytics ----------

def get_analytics_summary():
    """Общая сводка по полноте данных."""
    conn = get_conn()
    total = conn.execute('SELECT COUNT(*) FROM companies').fetchone()[0]
    with_name = conn.execute("SELECT COUNT(*) FROM companies WHERE name_short IS NOT NULL AND name_short != ''").fetchone()[0]
    with_address = conn.execute("SELECT COUNT(*) FROM companies WHERE address IS NOT NULL AND address != ''").fetchone()[0]
    with_phone = conn.execute("SELECT COUNT(*) FROM companies WHERE phones IS NOT NULL AND phones != ''").fetchone()[0]
    with_email = conn.execute("SELECT COUNT(*) FROM companies WHERE emails IS NOT NULL AND emails != ''").fetchone()[0]
    with_financials = conn.execute("SELECT COUNT(*) FROM companies WHERE revenue_num IS NOT NULL").fetchone()[0]
    with_employees = conn.execute("SELECT COUNT(*) FROM companies WHERE employees IS NOT NULL AND employees != ''").fetchone()[0]
    with_director = conn.execute("SELECT COUNT(*) FROM companies WHERE director IS NOT NULL AND director != ''").fetchone()[0]
    with_rkn = conn.execute("SELECT COUNT(*) FROM companies WHERE rkn_regnum IS NOT NULL AND rkn_regnum != ''").fetchone()[0]
    conn.close()
    return {
        'total': total,
        'with_name': with_name,
        'with_address': with_address,
        'with_phone': with_phone,
        'with_email': with_email,
        'with_financials': with_financials,
        'with_employees': with_employees,
        'with_director': with_director,
        'with_rkn': with_rkn,
    }

def get_top_industries(limit=10):
    """Топ отраслей по activity."""
    conn = get_conn()
    rows = conn.execute(
        "SELECT activity, COUNT(*) as cnt FROM companies WHERE activity IS NOT NULL AND activity != '' GROUP BY activity ORDER BY cnt DESC LIMIT ?",
        (limit,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]

def get_top_regions(limit=10):
    """Топ регионов по адресу."""
    conn = get_conn()
    rows = conn.execute(
        "SELECT address FROM companies WHERE address IS NOT NULL AND address != ''"
    ).fetchall()
    conn.close()
    
    regions = {}
    for r in rows:
        addr = (r['address'] or '').strip()
        if not addr:
            continue
        m = re.search(r'([^,]*(?:обл|респ|край|г\.|г |область|республика|край))', addr, re.IGNORECASE)
        if m:
            region = re.sub(r'\s+', ' ', m.group(1).strip())
            regions[region] = regions.get(region, 0) + 1
        else:
            words = addr.split()[:2]
            region = ' '.join(words)
            regions[region] = regions.get(region, 0) + 1
    
    sorted_regions = sorted(regions.items(), key=lambda x: -x[1])[:limit]
    return [{'region': k, 'cnt': v} for k, v in sorted_regions]

def get_top_companies_by_revenue(limit=10):
    """Топ компаний по выручке."""
    conn = get_conn()
    rows = conn.execute(
        "SELECT inn, name_short, revenue_num FROM companies WHERE revenue_num IS NOT NULL ORDER BY revenue_num DESC LIMIT ?",
        (limit,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]

def get_top_companies_by_profit(limit=10):
    """Топ компаний по прибыли."""
    conn = get_conn()
    rows = conn.execute(
        "SELECT inn, name_short, profit_num FROM companies WHERE profit_num IS NOT NULL ORDER BY profit_num DESC LIMIT ?",
        (limit,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]

def get_employees_distribution():
    """Распределение по численности сотрудников."""
    conn = get_conn()
    rows = conn.execute(
        "SELECT employees FROM companies WHERE employees IS NOT NULL AND employees != ''"
    ).fetchall()
    conn.close()
    
    buckets = {
        '1-15': 0,
        '16-100': 0,
        '101-250': 0,
        '251-1000': 0,
        '1000+': 0,
    }
    
    for r in rows:
        emp = (r['employees'] or '').strip()
        m = re.search(r'(\d+)', emp)
        if m:
            n = int(m.group(1))
            if n <= 15:
                buckets['1-15'] += 1
            elif n <= 100:
                buckets['16-100'] += 1
            elif n <= 250:
                buckets['101-250'] += 1
            elif n <= 1000:
                buckets['251-1000'] += 1
            else:
                buckets['1000+'] += 1
    
    return buckets

def get_age_distribution():
    """Распределение по возрасту компаний."""
    conn = get_conn()
    rows = conn.execute(
        "SELECT reg_date FROM companies WHERE reg_date IS NOT NULL AND reg_date != ''"
    ).fetchall()
    conn.close()
    
    now = datetime.now().year
    buckets = {
        '0-3 года': 0,
        '4-10 лет': 0,
        '11-20 лет': 0,
        '21+ лет': 0,
    }
    
    for r in rows:
        d = (r['reg_date'] or '').strip()
        m = re.search(r'(\d{4})', d)
        if m:
            year = int(m.group(1))
            age = now - year
            if age <= 3:
                buckets['0-3 года'] += 1
            elif age <= 10:
                buckets['4-10 лет'] += 1
            elif age <= 20:
                buckets['11-20 лет'] += 1
            else:
                buckets['21+ лет'] += 1
    
    return buckets

def get_smb_distribution():
    """Распределение по МСП."""
    conn = get_conn()
    rows = conn.execute(
        "SELECT smb FROM companies WHERE smb IS NOT NULL AND smb != ''"
    ).fetchall()
    conn.close()
    
    buckets = {}
    for r in rows:
        smb = (r['smb'] or '').strip()
        buckets[smb] = buckets.get(smb, 0) + 1
    
    return buckets

def get_rkn_purposes(limit=10):
    """Топ целей обработки ПД в РКН."""
    conn = get_conn()
    rows = conn.execute(
        "SELECT rkn_purpose FROM companies WHERE rkn_purpose IS NOT NULL AND rkn_purpose != ''"
    ).fetchall()
    conn.close()
    
    purposes = {}
    for r in rows:
        p = (r['rkn_purpose'] or '').strip()
        purposes[p] = purposes.get(p, 0) + 1
    
    sorted_p = sorted(purposes.items(), key=lambda x: -x[1])[:limit]
    return [{'purpose': k, 'cnt': v} for k, v in sorted_p]

def get_enrichment_stats():
    """Статистика по статусам обогащения."""
    conn = get_conn()
    rows = conn.execute(
        "SELECT enrich_status, COUNT(*) as cnt FROM companies GROUP BY enrich_status ORDER BY cnt DESC"
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]

if __name__ == '__main__':
    init_db()
    print('DB initialized at', DB_PATH)
    print('companies:', count_companies())
    print('pending proposals:', count_pending_proposals())