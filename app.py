# -*- coding: utf-8 -*-
from flask import Flask, render_template, request, jsonify, send_file
import io
import csv

from modules import storage
from modules.checko_search import parse_and_save as checko_search_parse_and_save
from modules.checko_enrich import enrich_company as checko_enrich_company
from modules.checko_parse import parse_and_save as checko_parse_and_save
from modules.rkn_enrich import enrich_company_rkn
from modules.rkn_parse import parse_and_save_rkn

app = Flask(__name__)
storage.init_db()


@app.route('/')
def index():
    return render_template('index.html')


@app.route('/company/<inn>')
def company_page(inn):
    return render_template('company.html', inn=inn)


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


if __name__ == '__main__':
    app.run(host='127.0.0.1', port=5000, debug=True)