# -*- coding: utf-8 -*-
"""contracts模块路由 —— 由 app.py 蓝图化拆分生成（2026.8.14），勿手工编辑头部"""
import os, sys, json, time, re, threading, sqlite3, base64
from datetime import datetime, date, timedelta
from flask import request, session, redirect, url_for, jsonify, send_from_directory, abort, render_template
from werkzeug.utils import secure_filename
from PIL import Image, ImageDraw, ImageFont
from core import app, conn, get_db, login, perm_contract

@app.route('/contracts')
def contracts():
    if not session.get('user_id'):
        return redirect(url_for('login'))
    # 合同板块权限：只限指定人员查看
    CONTRACT_USERS = perm_contract()
    if session.get('username') not in CONTRACT_USERS:
        return render_template('no_access.html'), 403
    q = request.args.get('q', '').strip()
    t = request.args.get('type', '')
    conn = get_db()
    where = ''
    params = []
    if t == '施工':
        where = 'AND type=?'
        params.append('施工')
    elif t == '采购':
        where = 'AND (type IS NULL OR type=?)'
        params.append('采购')
    elif t == '询价':
        where = 'AND type=?'
        params.append('询价')
    if q:
        like = f'%{q}%'
        where += ' AND (name LIKE ? OR party LIKE ? OR dept LIKE ? OR seq LIKE ?)'
        params.extend([like, like, like, like])
    
    # SQL排序（不提取年份了，Python做更灵活）
    rows = conn.execute(f"SELECT id, seq, name, sign_date, price, party, dept, code, source, type, has_pdf FROM contracts WHERE 1=1 {where} ORDER BY sign_date DESC, CASE WHEN seq GLOB '[0-9]*' THEN CAST(seq AS INTEGER) ELSE 999999 END, id", params).fetchall()
    conn.close()
    
    # Python提取年份，仅2023按来源文件（H1/H2）分上半年/下半年
    import re as re_yr
    from collections import OrderedDict
    years = OrderedDict()
    for r in rows:
        sd = str(r['sign_date'] or '')
        src = str(r['source'] or '')
        # 优先找20XX
        m = re_yr.search(r'(20\d{2})', sd)
        if m:
            yr = m.group(1)
            # 仅2023年按来源文件分，不按日期
            if yr == '2023':
                if '上半年' in src:
                    yr += '年上半年'
                elif '下半年' in src:
                    yr += '年下半年'
                else:
                    # 无来源标记的旧合同，按月份分
                    mm = re_yr.search(r'(?:20\d{2})[.\-/](\d{1,2})', sd)
                    if mm:
                        month = int(mm.group(1))
                        yr += '年上半年' if month <= 6 else '年下半年'
                    else:
                        yr += '年上半年'
        else:
            m2 = re_yr.match(r'(\d{2})\.', sd)
            if m2:
                yr = '20' + m2.group(1)
                # 两位年份也检查source
                if yr == '2023':
                    if '上半年' in src:
                        yr += '年上半年'
                    elif '下半年' in src:
                        yr += '年下半年'
                    else:
                        yr += '年上半年'
            else:
                yr = '其他'
        if yr not in years:
            years[yr] = []
        years[yr].append(r)
    
    # 每个年份组内按序号升序
    for yr in years:
        years[yr].sort(key=lambda x: int(x['seq']) if x['seq'] and x['seq'].isdigit() else 999999)
    
    # 按来源分表分组（年份→分表→科室→合同列表）
    from collections import OrderedDict as OD
    years_data = OD()
    years_total = {}
    for yr in sorted(years.keys(), key=lambda y: (-int(y[:4]) if y[:4].isdigit() else 9999, 1 if '下半年' in y else 0)):
        contracts_in_yr = years[yr]
        # 按source(分表)分组
        source_map = OD()
        for c in contracts_in_yr:
            src_label = c['source'] or '未分类合同'
            if src_label not in source_map:
                source_map[src_label] = []
            source_map[src_label].append(c)
        years_data[yr] = source_map
        years_total[yr] = len(contracts_in_yr)
    
    return render_template('contracts.html', contracts_by_year=years_data, years_total=years_total, q=q, cur_type=t)

# ---- API: 按年份加载合同数据（懒加载） ----
@app.route('/api/contracts/<year>')
def api_contracts_year(year):
    """返回指定年份的合同数据（JSON），供前端按需加载"""
    if not session.get('user_id'):
        return jsonify({'ok': False, 'error': '未登录'}), 401
    CONTRACT_USERS = perm_contract()
    if session.get('username') not in CONTRACT_USERS:
        return jsonify({'ok': False, 'error': '无权限'}), 403
    
    conn = get_db()
    where = ''
    params = []
    import re as re_ap, calendar
    
    # 年份条件
    if year == '其他':
        where = "AND (sign_date NOT LIKE '20%' AND (sign_date NOT LIKE '__.__%' OR sign_date IS NULL OR sign_date=''))"
    else:
        ym = re_ap.match(r'(20\d{2})', year)
        if ym:
            base_yr = ym.group(1)
            if base_yr == '2023' and '上半年' in year:
                where = "AND (source LIKE '%上半年%' OR (sign_date LIKE ? OR sign_date LIKE ?))"
                params.append(f'{base_yr}%')
                params.append(f'{base_yr[2:]}.%')
            elif base_yr == '2023' and '下半年' in year:
                where = "AND (source LIKE '%下半年%' OR (sign_date LIKE ? OR sign_date LIKE ?))"
                params.append(f'{base_yr}%')
                params.append(f'{base_yr[2:]}.%')
            else:
                where = "AND (sign_date LIKE ? OR sign_date LIKE ?)"
                params.append(f'{base_yr}%')
                params.append(f'{base_yr[2:]}.%')
        else:
            where = "AND (sign_date LIKE ? OR sign_date LIKE ?)"
            params.append(f'{year}%')
            params.append(f'{year[2:]}.%')
    
    t = request.args.get('type', '')
    if t == '施工':
        where += ' AND type=?'
        params.append('施工')
    elif t == '采购':
        where += ' AND (type IS NULL OR type=?)'
        params.append('采购')
    elif t == '询价':
        where += ' AND type=?'
        params.append('询价')
    q = request.args.get('q', '').strip()
    if q:
        like = f'%{q}%'
        where += ' AND (name LIKE ? OR party LIKE ? OR dept LIKE ? OR seq LIKE ?)'
        params.extend([like, like, like, like])
    
    rows = conn.execute(f"SELECT seq, name, sign_date, price, party, dept, code, source, has_pdf FROM contracts WHERE 1=1 {where} ORDER BY CASE WHEN seq GLOB '[0-9]*' THEN CAST(seq AS INTEGER) ELSE 999999 END", params).fetchall()
    conn.close()
    
    # 按分表分组（分表→合同列表，不按科室分）
    sources_map = {}
    for r in rows:
        src_label = r['source'] or '未分类合同'
        if src_label not in sources_map:
            sources_map[src_label] = []
        sources_map[src_label].append({
            'seq': r['seq'],
            'name': r['name'],
            'sign_date': r['sign_date'],
            'price': r['price'] or '—',
            'party': r['party'] or '—',
            'code': r['code'] or r['seq'],
            'has_pdf': bool(r['has_pdf']),
        })
    return jsonify({'ok': True, 'year': year, 'sources': sources_map})

# ---- 在线人数 ----
@app.route('/preview/<code>')
def preview_pdf(code):
    if not session.get('user_id'):
        return redirect(url_for('login'))
    CONTRACT_USERS = perm_contract()
    if session.get('username') not in CONTRACT_USERS:
        return render_template('no_access.html'), 403
    thumb_dir = os.path.join(os.path.dirname(__file__), 'static', 'thumbs', code)
    total_pages = 0
    kb_per_page = ''
    if os.path.isdir(thumb_dir):
        files = sorted([f for f in os.listdir(thumb_dir) if f.endswith('.jpg')], key=lambda x: int(x.split('.')[0]))
        total_pages = len(files)
        if files:
            first_size = os.path.getsize(os.path.join(thumb_dir, files[0]))
            kb_per_page = str(first_size // 1024)
    return render_template('pdf_preview.html', code=code, total_pages=total_pages, kb_per_page=kb_per_page)

# ---- PDF查看/下载（带权限） ----
@app.route('/pdf/<code>')
def view_pdf(code):
    """查看/下载合同PDF，需有合同权限"""
    if not session.get('user_id'):
        return redirect(url_for('login'))
    CONTRACT_USERS = perm_contract()
    if session.get('username') not in CONTRACT_USERS:
        return abort(403)
    
    app_dir = os.path.dirname(__file__)
    pdf_dirs = [
        os.path.join(app_dir, 'static', 'contracts'),
        os.path.join(app_dir, 'pdfs'),
    ]
    import glob as _glob
    for pd_dir in pdf_dirs:
        for fname in [f'{code}.pdf', f'{code}.PDF']:
            _cands = [os.path.join(pd_dir, fname)]
            # 2026.9.23 兼容「科室/年份」归档子文件夹（原先只在顶层找）
            _cands.extend(_glob.glob(os.path.join(pd_dir, '*', '*', fname)))
            for path in _cands:
                if os.path.exists(path):
                    from flask import send_file
                    resp = send_file(path, mimetype='application/pdf',
                                    as_attachment='download' in request.args)
                    resp.headers['Cache-Control'] = 'public, max-age=3600'
                    resp.headers['Accept-Ranges'] = 'bytes'
                    return resp
    
    return '文件不存在', 404

# ---- 修改密码 ----
