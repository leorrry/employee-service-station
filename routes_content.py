# -*- coding: utf-8 -*-
"""content模块路由 —— 由 app.py 蓝图化拆分生成（2026.8.14），勿手工编辑头部"""
import os, sys, json, time, re, threading, sqlite3, base64
from datetime import datetime, date, timedelta
from flask import request, session, redirect, url_for, jsonify, send_from_directory, abort, render_template
from werkzeug.utils import secure_filename
from PIL import Image, ImageDraw, ImageFont
from core import (ALBUM_DIR, ALBUM_ORIGINAL_DIR, ALBUM_THUMB_DIR, app, conn, count,
                  get_db, is_night_now, login, perm_repair, perm_supply)

@app.route('/phonebook')
def phonebook():
    if not session.get('user_id'):
        return redirect(url_for('login'))
    conn = get_db()
    rows = conn.execute('''SELECT * FROM phonebook 
        ORDER BY 
            CASE 
                WHEN dept LIKE '%副经理%' THEN 0
                WHEN dept LIKE '%安全总监%' THEN 1
                WHEN dept LIKE '%经理助理%' THEN 2
                WHEN dept LIKE '%综合部%' THEN 3
                WHEN dept LIKE '%财务%' THEN 4
                WHEN dept LIKE '%运维一队%' THEN 5
                WHEN dept LIKE '%运维二队%' THEN 6
                WHEN dept LIKE '%运维三队%' THEN 7
                WHEN dept LIKE '%运维四队%' THEN 8
                WHEN dept LIKE '%运维五队%' THEN 9
                WHEN dept LIKE '%运维六队%' THEN 10
                WHEN dept LIKE '%预算%' THEN 11
                WHEN dept LIKE '%安全监管%' THEN 12
                WHEN dept LIKE '%保管%' THEN 13
                WHEN dept LIKE '%抢修%' THEN 14
                WHEN dept LIKE '%设备%' THEN 15
                WHEN dept LIKE '%汽修%' THEN 16
                WHEN dept LIKE '%电焊%' THEN 17
                WHEN dept LIKE '%车队%' THEN 18
                WHEN dept LIKE '%食堂%' THEN 19
                ELSE 20
            END,
            dept, name''').fetchall()
    conn.close()
    depts = {}
    total_people = 0
    for r in rows:
        d = r['dept'].strip()
        if d not in depts:
            depts[d] = []
        depts[d].append({'name': r['name'], 'phone': r['phone']})
        total_people += 1
    total_depts = len(depts)
    # 查找当前用户的电话
    conn2 = get_db()
    me = conn2.execute("SELECT name, phone FROM phonebook WHERE name LIKE ?", ('%' + session.get('display_name','')[:2] + '%',)).fetchone()
    conn2.close()
    my_name = me['name'] if me else session.get('display_name', '')
    my_phone = me['phone'] if me else ''
    return render_template('phonebook.html', depts=depts, total_depts=total_depts, total_people=total_people, my_name=my_name, my_phone=my_phone)

# ---- 菜品喜好投票（2026.8.12 业务方需求：每道菜❤喜欢/👎讨厌，按月/季/年统计导出） ----
@app.route('/notes')
def notes():
    if not session.get('user_id'):
        return redirect(url_for('login'))
    conn = get_db()
    rows = conn.execute('SELECT * FROM study_notes ORDER BY month DESC').fetchall()
    conn.close()
    return render_template('notes.html', notes=rows)

@app.route('/note/<int:id>')
def note_detail(id):
    if not session.get('user_id'):
        return redirect(url_for('login'))
    conn = get_db()
    n = conn.execute('SELECT * FROM study_notes WHERE id=?', (id,)).fetchone()
    conn.close()
    return render_template('note_detail.html', note=n)

# ---- 表格样表 ----
@app.route('/templates')
def templates():
    if not session.get('user_id'):
        return redirect(url_for('login'))
    conn = get_db()
    rows = conn.execute('SELECT * FROM form_templates ORDER BY created_at DESC').fetchall()
    conn.close()
    return render_template('form_templates.html', templates=rows)

@app.route('/uploads/<path:filename>')
def uploaded_file(filename):
    if not session.get('user_id'):
        return redirect(url_for('login'))
    if '\\' in filename:
        abort(404)
    parts = filename.split('/')
    if len(parts) > 1:
        # Report and project documents have their own scoped download endpoints.
        if len(parts) != 2 or parts[0] not in ('repair_photos', 'supply_photos'):
            abort(404)
        username = session.get('username')
        if parts[0] == 'repair_photos':
            table, allowed = 'repairs', perm_repair()
        else:
            table, allowed = 'office_supply_orders', perm_supply()
        c = get_db()
        try:
            owner = c.execute(f'SELECT username FROM {table} WHERE photo_path=?',
                              ('uploads/' + filename,)).fetchone()
        finally:
            c.close()
        if not owner or (owner['username'] != username and username not in allowed):
            abort(404)
    return send_from_directory(app.config['UPLOAD_FOLDER'], filename)

# 表格样表下载（as_attachment：微信弹出下载条，页面不跳转，避免空白页）
@app.route('/download_form/<int:ft_id>')
def download_form(ft_id):
    if not session.get('user_id'):
        return redirect(url_for('login'))
    conn = get_db()
    row = conn.execute('SELECT * FROM form_templates WHERE id=?', (ft_id,)).fetchone()
    if not row or not row['file_path']:
        return '文件不存在', 404
    fname = os.path.basename(row['file_path'])
    path = os.path.join(app.config['UPLOAD_FOLDER'], fname)
    if not os.path.exists(path):
        return '文件不存在', 404
    from flask import send_file
    return send_file(path, as_attachment=True, download_name=fname)

# 表格样表站内预览（xlsx/docx 直接渲染；老版 .doc 先转档再解析）
@app.route('/form_view/<int:ft_id>')
def form_view(ft_id):
    if not session.get('user_id'):
        return redirect(url_for('login'))
    conn = get_db()
    row = conn.execute('SELECT * FROM form_templates WHERE id=?', (ft_id,)).fetchone()
    if not row or not row['file_path']:
        return '文件不存在', 404
    fname = os.path.basename(row['file_path'])
    path = os.path.join(app.config['UPLOAD_FOLDER'], fname)
    if not os.path.exists(path):
        return '文件不存在', 404
    ext = os.path.splitext(fname)[1].lower()
    preview_type = 'none'
    preview_html = None
    try:
        if ext == '.xlsx':
            import openpyxl
            wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
            # 2026.8.11修复：原来只读第一个sheet（wb.active），多sheet样表预览漏内容；现在遍历全部sheet
            sheets = []
            for _ws in wb.worksheets:
                rows = []
                for i, r in enumerate(_ws.iter_rows(max_row=30, values_only=True)):
                    if i >= 30: break
                    rows.append(['' if c is None else str(c) for c in r])
                sheets.append({'name': _ws.title, 'rows': rows})
            wb.close()
            preview_type = 'table'
            preview_html = sheets
        elif ext in ('.docx', '.doc'):
            import docx
            if ext == '.doc':
                import io
                from routes_online import _doc_to_docx
                raw, why = _doc_to_docx(open(path, 'rb').read())
                if not raw:
                    raise RuntimeError(why)
                d = docx.Document(io.BytesIO(raw))
            else:
                d = docx.Document(path)
            paras = [p.text for p in d.paragraphs if p.text.strip()][:80]
            preview_type = 'text'
            preview_html = paras
        else:
            preview_type = 'none'
    except Exception:
        preview_type = 'error'
    return render_template('form_view.html', t=row, fname=fname, preview_type=preview_type, preview_html=preview_html)

# ---- 物料查询 ----
@app.route('/materials')
def materials():
    if not session.get('user_id'):
        return redirect(url_for('login'))
    q = request.args.get('q', '').strip()
    page = request.args.get('page', 1, type=int)
    per_page = 50
    conn = get_db()
    if q:
        like = f'%{q}%'
        rows = conn.execute(
            'SELECT * FROM materials WHERE code LIKE ? OR name LIKE ? OR category LIKE ? ORDER BY category, code LIMIT ? OFFSET ?',
            (like, like, like, per_page, (page-1)*per_page)
        ).fetchall()
        total = conn.execute(
            'SELECT COUNT(*) FROM materials WHERE code LIKE ? OR name LIKE ? OR category LIKE ?',
            (like, like, like)
        ).fetchone()[0]
    else:
        rows = conn.execute('SELECT * FROM materials ORDER BY category, code LIMIT ? OFFSET ?',
                            (per_page, (page-1)*per_page)).fetchall()
        total = conn.execute('SELECT COUNT(*) FROM materials').fetchone()[0]
    conn.close()
    total_pages = max(1, (total + per_page - 1) // per_page)
    return render_template('materials.html', materials=rows, q=q, page=page,
                           total_pages=total_pages, total=total)

# ---- 职工相册 ----
ALBUM_V = '20261204'
@app.route('/album')
def album():
    if not session.get('user_id'):
        return redirect(url_for('login'))
    albums = []
    base = ALBUM_DIR
    if not os.path.exists(base):
        return render_template('album.html', years=[], total=0, total_albums=0, night=is_night_now(), v=ALBUM_V)
    import re
    folders = sorted([f for f in os.listdir(base) if os.path.isdir(os.path.join(base, f))])
    for folder in folders:
        if folder in ('thumbs', 'viewer'):
            continue
        folder_path = os.path.join(base, folder)
        photos = sorted([f for f in os.listdir(folder_path) if f.lower().endswith(('.jpg', '.jpeg', '.png', '.gif', '.webp')) and not f.startswith('._')])
        if not photos:
            continue
        year = re.match(r'(\d{4})', folder)
        year_str = year.group(1) if year else '其他'
        albums.append({
            'folder': folder,
            'year': year_str,
            'title': folder,
            'count': len(photos),
            'cover_thumb': photos[0],
            'cover_src': '/static/album/thumbs/' + folder + '/' + photos[0],
            'cover_fb': '/static/album_compressed/' + folder + '/' + photos[0],
        })
    # 修正封面缩略图文件名大小写（thumbs目录文件名是大写.JPG）
    import glob
    for a in albums:
        thumb_glob = os.path.join(ALBUM_THUMB_DIR, a['folder'], '*')
        # 用实际存在的缩略图文件名替换
        thumb_dir = os.path.join(ALBUM_THUMB_DIR, a['folder'])
        if os.path.isdir(thumb_dir):
            for f in os.listdir(thumb_dir):
                if f.lower() == a['cover_thumb'].lower():
                    a['cover_src'] = '/static/album/thumbs/' + a['folder'] + '/' + f
                    break
    years_dict = {}
    for a in albums:
        years_dict.setdefault(a['year'], []).append(a)
    years_sorted = sorted(years_dict.items(), key=lambda x: x[0], reverse=True)
    total_photos = sum(a['count'] for a in albums)
    return render_template('album.html', years=years_sorted, total=total_photos, total_albums=len(albums), night=is_night_now(), v=ALBUM_V)

@app.route('/album_original/<path:folder>/<filename>')
def album_original(folder, filename):
    """serve原图供下载"""
    if not session.get('user_id'):
        return redirect(url_for('login'))
    _root = os.path.realpath(ALBUM_ORIGINAL_DIR)
    orig_dir = os.path.realpath(os.path.join(_root, folder))
    if not (orig_dir == _root or orig_dir.startswith(_root + os.sep)):
        abort(404)          # 挡 ../ 穿越：只允许读相册目录以内的文件
    return send_from_directory(orig_dir, filename)

@app.route('/album/<path:folder>')
def album_detail(folder):
    if not session.get('user_id'):
        return redirect(url_for('login'))
    folder_path = os.path.join(ALBUM_DIR, folder)
    if not os.path.isdir(folder_path):
        return render_template('album_detail.html', folder=folder, title=folder, photos=[], count=0, night=is_night_now(), v=ALBUM_V)
    import re
    photos = sorted([f for f in os.listdir(folder_path) if f.lower().endswith(('.jpg', '.jpeg', '.png', '.gif', '.webp')) and not f.startswith('._')])
    photo_list = []
    ALBUM_VIEWER_DIR = os.path.join(ALBUM_DIR, 'viewer')
    for p in photos:
        thumb_path = os.path.join(ALBUM_THUMB_DIR, folder, p)
        # 缩略图修正大小写
        thumb_url = ''
        if os.path.isdir(os.path.join(ALBUM_THUMB_DIR, folder)):
            for tf in os.listdir(os.path.join(ALBUM_THUMB_DIR, folder)):
                if tf.lower() == p.lower():
                    thumb_url = '/static/album/thumbs/' + folder + '/' + tf
                    break
        if not thumb_url:
            thumb_url = '/static/album_compressed/' + folder + '/' + p if os.path.exists(os.path.join(ALBUM_DIR, folder, p)) else ''
        # 原图（点开直接显示原图，没有原图时用压缩图兜底）
        orig_path = os.path.join(ALBUM_ORIGINAL_DIR, folder, p)
        orig_url = '/album_original/' + folder + '/' + p if os.path.exists(orig_path) else ''
        # 查看大图：优先压缩图（快），原图仅"保存原图"时使用
        full_url = '/static/album_compressed/' + folder + '/' + p if os.path.exists(os.path.join(ALBUM_DIR, folder, p)) else orig_url
        photo_list.append({
            'url': full_url,
            'thumb': thumb_url,
            'original': orig_url if orig_url else full_url,
        })
    title = folder
    return render_template('album_detail.html', folder=folder, title=title, photos=photo_list, count=len(photo_list), night=is_night_now(), v=ALBUM_V)

# ---- 通讯录 ----
# 2026.11.20 一级单位固定顺序（业务方指定，按组织架构从上到下）
GROUP_ORDER = [
    "示例单位", "公司综合部", "党建工作部", "人力资源部", "财务部",
    "工程管理部", "安全监管部", "采购供应部", "后勤保障部", "工会",
    "第一分公司", "第二分公司", "第三分公司", "综合服务部", "内退人员",
]
_GROUP_POS = {n: i for i, n in enumerate(GROUP_ORDER)}

# 2026.11.20 组内置顶顺序（业务方指定）：名单内的人按此顺序排在最前，其余保持原顺序
PIN_ORDER = {
    '示例单位': ['张总', '李总'],
    '示例单位': ['王经理'],
}

@app.route('/group_contacts')
def group_contacts():
    if not session.get('user_id'):
        return redirect(url_for('login'))
    # 通讯录已开放给所有用户（v2.0）
    # v3.2 懒加载优化：页面只输出一级单位分组，点开才加载该单位全部人员（恢复两层展示，贴近原体验）
    conn = get_db()
    rows = conn.execute("SELECT dept, COUNT(*) AS cnt FROM group_contacts GROUP BY dept ORDER BY dept").fetchall()
    conn.close()
    # 按一级单位分组（取dept的第一段作为主分组）
    groups = {}
    for r in rows:
        main = r['dept'].split('/')[0] if r['dept'] else '其他'
        if main not in groups:
            groups[main] = {'cnt': 0}
        groups[main]['cnt'] += r['cnt']
    # 2026.11.20 按指定顺序输出（列表外的单位排在最后，按名称）
    ordered = sorted(groups.items(), key=lambda kv: (_GROUP_POS.get(kv[0], 10**6), kv[0]))
    return render_template('group_contacts.html', groups=ordered)

@app.route('/api/group_contacts/<path:main_dept>')
def api_group_contacts(main_dept):
    """按一级单位返回全部人员（懒加载，恢复两层展示）"""
    if not session.get('user_id'):
        return jsonify({'ok': False, 'error': '未登录'}), 401
    conn = get_db()
    rows = conn.execute("SELECT * FROM group_contacts WHERE dept=? OR dept LIKE ? ORDER BY dept, id", (main_dept, main_dept + '/%')).fetchall()
    conn.close()
    # 2026.11.20 组内置顶（稳定排序：只调整名单内人员的相对位置，其余保持 dept,id 原序）
    _pin = PIN_ORDER.get(main_dept, [])
    if _pin:
        _pos = {n: i for i, n in enumerate(_pin)}
        rows = sorted(rows, key=lambda r: _pos.get(r['name'], len(_pin)))
    data = []
    for r in rows:
        data.append({
            'name': r['name'],
            'position': r['position'],
            'dept': r['dept'],
            'mobile': r['mobile'],
            'office_phone': r['office_phone'],
        })
    return jsonify({'ok': True, 'people': data})

@app.route('/api/group_contacts_search')
def api_group_contacts_search():
    """全通讯录搜索（2026.8.31 新增）
    - 一次 SQL 查询代替前端 37 次分组拉取（1242 人全表 <10ms）
    - 名字命中优先，部门/职位/手机号命中排后面并标注来源，避免"某站点"污染人名搜索
    - 纯新增接口，不影响 /api/group_contacts/<dept> 懒加载
    """
    if not session.get('user_id'):
        return jsonify({'ok': False, 'error': '未登录'}), 401
    q = (request.args.get('q') or '').strip()
    if not q:
        return jsonify({'ok': True, 'name_hits': [], 'other_hits': [], 'total': 0})
    like = '%' + q + '%'
    conn = get_db()
    rows = conn.execute(
        "SELECT name, position, dept, mobile, office_phone FROM group_contacts "
        "WHERE name LIKE ? OR position LIKE ? OR dept LIKE ? OR mobile LIKE ? OR office_phone LIKE ? "
        "ORDER BY dept, id",
        (like, like, like, like, like)
    ).fetchall()
    conn.close()

    def row2dict(r, hit):
        return {
            'name': r['name'] or '',
            'position': r['position'] or '',
            'dept': r['dept'] or '',
            'mobile': r['mobile'] or '',
            'office_phone': r['office_phone'] or '',
            'hit': hit,  # name | position | dept | phone
        }

    ql = q.lower()
    name_hits, other_hits = [], []
    for r in rows:
        name = (r['name'] or '')
        dept = (r['dept'] or '')
        pos = (r['position'] or '')
        mobile = (r['mobile'] or '')
        office = (r['office_phone'] or '')
        # 命中优先级：姓名 > 职位 > 手机号 > 部门
        if ql in name.lower():
            name_hits.append(row2dict(r, 'name'))
        elif ql in pos.lower():
            other_hits.append(row2dict(r, 'position'))
        elif ql in mobile.lower() or ql in office.lower():
            other_hits.append(row2dict(r, 'phone'))
        elif ql in dept.lower():
            other_hits.append(row2dict(r, 'dept'))
    return jsonify({
        'ok': True,
        'name_hits': name_hits,
        'other_hits': other_hits,
        'total': len(name_hits) + len(other_hits),
    })

# ---- 合同查询 ----
