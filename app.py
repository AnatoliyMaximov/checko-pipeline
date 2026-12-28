# -*- coding: utf-8 -*-
from flask import Flask, render_template, request, jsonify, send_file
import io
import csv
import threading

from modules import storage
from modules.checko_search import parse_and_save as checko_search_parse_and_save
from modules.checko_enrich import enrich_company as checko_enrich_company
from modules.checko_parse import parse_and_save as checko_parse_and_save
from modules.rkn_enrich import enrich_company_rkn
from modules.rkn_parse import parse_and_save_rkn

app = Flask(__name__)
storage.init_db()

# Глобальный прогресс для массового обогащения РКН
rkn_progress = {
    'total': 0,
    'done': 0,
    'success': 0,
    'errors': 0,
    'running': False,
    'current_inn': ''
}

def run_rkn_enrich_background():
    """Фоновое обогащение через РКН."""
    global rkn_progress
    rkn_progress['running'] = True
    rkn_progress['done'] = 0
    rkn_progress['success'] = 0
    rkn_progress['errors'] = 0
    
    companies = storage.get_companies_for_rkn()
    rkn_progress['total'] = len(companies)
    
    for c in companies:
        inn = c.get('inn', '').strip()
        if not inn:
            rkn_progress['errors'] += 1
            rkn_progress['done'] += 1
            continue
        
        rkn_progress['current_inn'] = inn
        
        try:
            regnum = enrich_company_rkn(inn)
            if regnum:
                data = parse_and_save_rkn(inn)
                rkn_progress['success'] += 1
            else:
                storage.update_company(inn, rkn_status='not_found')
                rkn_progress['errors'] += 1
        except Exception as e:
            print(f'[rkn_enrich] {inn}: error - {e}')
            rkn_progress['errors'] += 1
        
        rkn_progress['done'] += 1
    
    rkn_progress['running'] = False
    rkn_progress['current_inn'] = ''

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/dashboard')
def dashboard_page():
    """Страница дашборда."""
    return render_template('dashboard.html')

@app.route('/analytics')
def analytics_page():
    """Страница аналитики."""
    return render_template('analytics.html')

@app.route('/checko-parse')
def checko_parse_page():
    """Страница парсинга HTML Checko."""
    return render_template('checko_parse.html')

@app.route('/company/<inn>')
def company_page(inn):
    return render_template('company.html', inn=inn)

@app.route('/rkn-enrich')
def rkn_enrich_page():
    """Страница обогащения через РКН."""
    return render_template('rkn_enrich.html')

@app.route('/api/companies')
def api_companies():
    rows = storage.get_companies()
    out = []
    for r in rows:
        out.append({
            'inn': r.get('inn'),
            'name_short': r.get('name_short'),
            'name_full': r.get('name_full'),
            'enrich_status': r.get('enrich_status'),
            'rkn_regnum': r.get('rkn_regnum'),
            'rkn_status': r.get('rkn_status'),
            'last_seen_at': r.get('last_seen_at'),
            'checko_url': r.get('checko_url'),
        })
    return jsonify(out)

@app.route('/api/company/<inn>')
def api_company(inn):
    c = storage.get_company(inn)
    if not c:
        return jsonify({'error': 'not found'}), 404
    persons = storage.get_company_persons(c['id'])
    contacts = storage.get_company_contacts(c['id'])
    return jsonify({'company': c, 'persons': persons, 'contacts': contacts})

@app.route('/api/checko/search', methods=['POST'])
def api_checko_search():
    html = request.form.get('html', '')
    if not html:
        return jsonify({'error': 'пустой HTML'}), 400
    try:
        res = checko_search_parse_and_save(html)
        return jsonify(res)
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/checko/enrich', methods=['POST'])
def api_checko_enrich():
    inn = request.form.get('inn', '').strip()
    if not inn:
        return jsonify({'error': 'нет inn'}), 400
    try:
        path = checko_enrich_company(inn)
        if not path:
            return jsonify({'error': 'не удалось скачать'}), 500
        cid = checko_parse_and_save(inn)
        return jsonify({'ok': True, 'path': path, 'company_id': cid})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/rkn/enrich', methods=['POST'])
def api_rkn_enrich():
    inn = request.form.get('inn', '').strip()
    if not inn:
        return jsonify({'error': 'нет inn'}), 400
    try:
        regnum = enrich_company_rkn(inn)
        if not regnum:
            return jsonify({'error': 'не найден в РКН'}), 500
        data = parse_and_save_rkn(inn)
        return jsonify({'ok': True, 'regnum': regnum, 'data': data})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/rkn/enrich-all', methods=['POST'])
def api_rkn_enrich_all():
    """Запуск массового обогащения через РКН в фоне."""
    global rkn_progress
    if rkn_progress['running']:
        return jsonify({'error': 'обогащение уже запущено'}), 400
    
    thread = threading.Thread(target=run_rkn_enrich_background)
    thread.start()
    
    return jsonify({'ok': True, 'message': 'обогащение запущено'})

@app.route('/api/rkn/progress')
def api_rkn_progress():
    """Текущий прогресс массового обогащения."""
    return jsonify(rkn_progress)

@app.route('/api/export.csv')
def api_export_csv():
    rows = storage.get_companies()
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=';')
    fields = ['inn', 'name_short', 'name_full', 'okved_main', 'activity',
              'address', 'director', 'reg_date', 'revenue', 'profit', 'capital',
              'employees', 'smb', 'taxes', 'enrich_status', 'rkn_regnum',
              'rkn_phone', 'rkn_email', 'rkn_responsible']
    writer.writerow(fields)
    for r in rows:
        writer.writerow([r.get(f, '') for f in fields])
    data = '\ufeff' + buf.getvalue()
    return send_file(
        io.BytesIO(data.encode('utf-8')),
        mimetype='text/csv; charset=utf-8',
        as_attachment=True,
        download_name='companies.csv'
    )

# ---------- Dashboard API ----------

@app.route('/api/dashboard/stats')
def api_dashboard_stats():
    """Статистика для дашборда."""
    try:
        total = storage.count_companies()
        by_status = storage.get_companies_by_status()
        needs_checko = len(storage.get_companies_for_checko())
        needs_rkn = len(storage.get_companies_for_rkn())
        pending_proposals = storage.count_pending_proposals()
        by_proposal_type = storage.count_proposals_by_type()
        normalized_rows = storage.count_normalized_rows()
        raw_rows = storage.count_raw_rows()
        
        return jsonify({
            'total_companies': total,
            'by_status': by_status,
            'needs_checko': needs_checko,
            'needs_rkn': needs_rkn,
            'pending_proposals': pending_proposals,
            'by_proposal_type': by_proposal_type,
            'normalized_rows': normalized_rows,
            'raw_rows': raw_rows
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500

# ---------- Analytics API ----------

@app.route('/api/analytics/summary')
def api_analytics_summary():
    """Общая сводка по полноте данных."""
    try:
        return jsonify(storage.get_analytics_summary())
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/analytics/industries')
def api_analytics_industries():
    """Топ отраслей."""
    try:
        return jsonify(storage.get_top_industries(limit=10))
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/analytics/regions')
def api_analytics_regions():
    """Топ регионов."""
    try:
        return jsonify(storage.get_top_regions(limit=10))
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/analytics/revenue')
def api_analytics_revenue():
    """Топ компаний по выручке."""
    try:
        return jsonify(storage.get_top_companies_by_revenue(limit=10))
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/analytics/profit')
def api_analytics_profit():
    """Топ компаний по прибыли."""
    try:
        return jsonify(storage.get_top_companies_by_profit(limit=10))
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/analytics/employees')
def api_analytics_employees():
    """Распределение по численности сотрудников."""
    try:
        return jsonify(storage.get_employees_distribution())
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/analytics/age')
def api_analytics_age():
    """Распределение по возрасту компаний."""
    try:
        return jsonify(storage.get_age_distribution())
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/analytics/smb')
def api_analytics_smb():
    """Распределение по МСП."""
    try:
        return jsonify(storage.get_smb_distribution())
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/analytics/rkn-purposes')
def api_analytics_rkn_purposes():
    """Топ целей обработки ПД в РКН."""
    try:
        return jsonify(storage.get_rkn_purposes(limit=10))
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/analytics/enrichment')
def api_analytics_enrichment():
    """Статистика по статусам обогащения."""
    try:
        return jsonify(storage.get_enrichment_stats())
    except Exception as e:
        return jsonify({'error': str(e)}), 500

# ---------- Merge Proposals API ----------

@app.route('/api/proposals')
def api_proposals():
    """Список предложений с фильтрами."""
    status = request.args.get('status', 'pending')
    proposal_type = request.args.get('type')
    inn = request.args.get('inn')
    company_id = request.args.get('company_id', type=int)
    limit = request.args.get('limit', 100, type=int)
    offset = request.args.get('offset', 0, type=int)
    
    try:
        proposals = storage.get_merge_proposals(
            status=status,
            company_id=company_id,
            inn=inn,
            limit=limit,
            offset=offset
        )
        return jsonify({
            'proposals': proposals,
            'total': len(proposals),
            'limit': limit,
            'offset': offset
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/proposals/stats')
def api_proposals_stats():
    """Статистика по типам предложений."""
    try:
        by_type = storage.count_proposals_by_type()
        pending = storage.count_pending_proposals()
        return jsonify({
            'pending': pending,
            'by_type': by_type
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/proposals/generate', methods=['POST'])
def api_generate_proposals():
    """Перегенерировать предложения из normalized_rows."""
    try:
        total, by_type = storage.generate_merge_proposals(clear=True)
        return jsonify({
            'ok': True,
            'total': total,
            'by_type': by_type
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/proposals/<int:proposal_id>/approve', methods=['POST'])
def api_approve_proposal(proposal_id):
    """Применить предложение."""
    try:
        success = storage.apply_proposal(proposal_id, 'approve')
        if success:
            return jsonify({'ok': True, 'proposal_id': proposal_id, 'action': 'approved'})
        else:
            return jsonify({'error': 'proposal not found'}), 404
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/proposals/<int:proposal_id>/reject', methods=['POST'])
def api_reject_proposal(proposal_id):
    """Отклонить предложение."""
    try:
        success = storage.apply_proposal(proposal_id, 'reject')
        if success:
            return jsonify({'ok': True, 'proposal_id': proposal_id, 'action': 'rejected'})
        else:
            return jsonify({'error': 'proposal not found'}), 404
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/proposals/apply-all', methods=['POST'])
def api_apply_all_proposals():
    """Применить все pending-предложения (массово)."""
    try:
        count = storage.apply_all_pending()
        return jsonify({
            'ok': True,
            'applied': count
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/proposals/apply-all-for-company/<int:company_id>', methods=['POST'])
def api_apply_all_for_company(company_id):
    """Применить все pending-предложения для одной компании."""
    try:
        count = storage.apply_all_approved_for_company(company_id)
        return jsonify({
            'ok': True,
            'company_id': company_id,
            'applied': count
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/proposals/reject-all-for-company/<int:company_id>', methods=['POST'])
def api_reject_all_for_company(company_id):
    """Отклонить все pending-предложения для одной компании."""
    try:
        count = storage.reject_all_for_company(company_id)
        return jsonify({
            'ok': True,
            'company_id': company_id,
            'rejected': count
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/link-to-companies', methods=['POST'])
def api_link_to_companies():
    """Связать normalized_rows с companies по ИНН."""
    try:
        linked, review = storage.link_to_companies()
        return jsonify({
            'ok': True,
            'linked': linked,
            'needs_review': review
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/proposals')
def proposals_page():
    """Страница управления предложениями."""
    return render_template('proposals.html')

@app.route('/api/company/<inn>/enrich-from-html', methods=['POST'])
def api_company_enrich_from_html(inn):
    """Обогащение компании из вставленного HTML страницы Checko."""
    html = request.form.get('html', '')
    if not html:
        return jsonify({'error': 'пустой HTML'}), 400
    
    try:
        from modules.checko_parse import parse_and_save_from_html
        cid = parse_and_save_from_html(inn, html)
        if cid:
            return jsonify({'ok': True, 'company_id': cid, 'message': 'компания обновлена'})
        else:
            return jsonify({'error': 'не удалось распарсить'}), 500
    except Exception as e:
        return jsonify({'error': str(e)}), 500

if __name__ == '__main__':
    app.run(host='127.0.0.1', port=5000, debug=True)