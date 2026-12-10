# -*- coding: utf-8 -*-
"""admin模块路由 —— 由 app.py 蓝图化拆分生成（2026.8.14），勿手工编辑头部"""
import os, sys, json, time, re, threading, sqlite3, base64
from datetime import datetime, date, timedelta
from flask import request, session, redirect, url_for, jsonify, send_from_directory, abort, render_template
from werkzeug.utils import secure_filename
from PIL import Image, ImageDraw, ImageFont
from station_actions import confirm_action
from contextlib import closing
from secrets import token_urlsafe
from core import revoke_remember_tokens
from core import HANDOVER_FOLDER, PERM_GROUPS, app, check_bad_words, conn, count, extract_text, get_db, ho_os, is_night_now, login, perm_sug_readonly, push_notify, ADMINS
from core import ROLE_PACKS, ROLE_PERMS, ROLE_LABEL, PERM_GROUP_KEYS, admin_usernames, invalidate_perm_cache, generate_password_hash, DB_PATH, _clean_dept

@app.route('/admin', methods=['GET', 'POST'])
def admin():
    # 仅管理员可进入后台（2026.8.11修复：原admin_login密码验证是死代码——外层已拦截非admin，
    # 内层又要求username==admin永远不成立，密码框形同虚设。直接按账号鉴权更清晰）
    if session.get('username') not in ADMINS:
        return render_template('no_access.html'), 403
    session['is_admin'] = True
    conn = get_db()
    notes = conn.execute('SELECT * FROM study_notes ORDER BY month DESC').fetchall()
    forms = conn.execute('SELECT * FROM form_templates ORDER BY created_at DESC').fetchall()
    conn.close()
    return render_template('admin.html', notes=notes, forms=forms)

@app.route('/admin_logout')
def admin_logout():
    session.pop('is_admin', None)
    return redirect(url_for('admin'))

# ===== 权限管理：只列本单位人员、按科室折叠选人（2026.12.09 业务方）=====
# 白名单 = 本单位 13 个科室 + 4 个领导岗 + 设备部下属车队/汽修班/电焊班 = 全体在册职工
_PERM_DEPT_MAP = {
    '单位负责人': '公司领导', '副经理': '公司领导', '经理助理': '公司领导', '安全总监': '公司领导',
    '综合部': '综合部', '财务部': '财务部',
    '运维一队': '运维一队', '运维二队': '运维二队', '运维三队': '运维三队',
    '运维四队': '运维四队', '运维五队': '运维五队', '运维六队': '运维六队',
    '计划部': '计划部', '维修部': '维修部',
    '设备部': '设备部', '车队': '设备部', '汽修班': '设备部', '电焊班': '设备部',
    '仓储部': '仓储部', '安全部': '安全部',
}
_PERM_DEPT_ORDER = ['公司领导', '综合部', '财务部',
                    '运维一队', '运维二队', '运维三队', '运维四队', '运维五队', '运维六队',
                    '计划部', '维修部', '设备部', '仓储部', '安全部']
# 标签短名（页面上每人 7 个可点的权限标签）
_PERM_SHORT = {
    'contract': '合同', 'supply': '用品', 'lunch': '订饭', 'repair': '报修',
    'vacation_lead': '科室年假', 'vacation_all': '公司年假', 'leader_theme': '黑金',
}


def _perm_scope_users():
    """本单位范围内的账号，按科室归并。外单位（检测中心/厂区/采购供应部/后勤）、
    食堂、访客账号一律不进这个页面。"""
    conn = get_db()
    rows = conn.execute('SELECT username, display_name, dept FROM users').fetchall()
    conn.close()
    buckets = {}
    for r in rows:
        g = _PERM_DEPT_MAP.get(_clean_dept(r['dept']))
        if not g:
            continue
        buckets.setdefault(g, []).append({
            'username': r['username'],
            'name': (r['display_name'] or r['username']).replace(' ', ''),
        })
    out = []
    for k in _PERM_DEPT_ORDER:
        us = buckets.get(k)
        if not us:
            continue
        us.sort(key=lambda x: x['name'])
        out.append({'name': k, 'users': us})
    return out


@app.route('/admin/permissions', methods=['GET', 'POST'])
def admin_permissions():
    if session.get('username') not in ADMINS:
        return redirect(url_for('admin'))
    conn = get_db()
    flash = None
    depts = _perm_scope_users()
    visible = [u['username'] for d in depts for u in d['users']]
    if request.method == 'POST':
        try:
            # 只清页面里看得到的这批人：食堂张三（lunch）、访客 guest 等不在白名单的既有权限原样保留，
            # 否则页面一隐藏、一保存就把人家权限抹了。
            _vset = set(visible)
            _ph = ','.join('?' * len(visible))
            for g, _label, _desc in PERM_GROUPS:
                if _ph:
                    conn.execute('DELETE FROM permissions WHERE perm_group=? AND username IN (%s)' % _ph,
                                 [g] + visible)
                for un in request.form.getlist(g):
                    if un in _vset:
                        conn.execute('INSERT OR IGNORE INTO permissions (perm_group, username) VALUES (?,?)', (g, un))
            conn.commit()
            flash = '权限已保存 ✓'
        except Exception as e:
            conn.rollback()
            flash = '保存失败: %s' % e
    perms = {g: set(r['username'] for r in conn.execute('SELECT username FROM permissions WHERE perm_group=?', (g,)).fetchall()) for g, _l, _d in PERM_GROUPS}
    conn.close()
    for d in depts:
        for u in d['users']:
            u['cnt'] = sum(1 for g, _l, _d in PERM_GROUPS if u['username'] in perms.get(g, ()))
        d['total'] = sum(u['cnt'] for u in d['users'])
    return render_template('admin_permissions.html',
                           groups=PERM_GROUPS, depts=depts, perms=perms,
                           shorts=[(g, _PERM_SHORT.get(g, l)) for g, l, _d in PERM_GROUPS],
                           total_users=sum(len(d['users']) for d in depts),
                           total_grants=sum(d['total'] for d in depts),
                           flash=flash)

@app.route('/admin/add_note', methods=['POST'])
def add_note():
    # 2026-11-04 安全修复：原仅校验登录，任何职工可调接口新增笔记
    if session.get('username') not in ADMINS:
        return render_template('no_access.html'), 403
    title = request.form['title']
    month = request.form['month']
    file = request.files.get('file')
    file_path = ''
    file_type = ''
    content = ''
    if file and file.filename:
        fn = secure_filename(file.filename)
        ext = fn.rsplit('.', 1)[-1].lower() if '.' in fn else ''
        file_type = ext
        save_name = f'note_{datetime.now().strftime("%Y%m%d%H%M%S")}_{fn}'
        save_path = os.path.join(app.config['UPLOAD_FOLDER'], save_name)
        file.save(save_path)
        file_path = os.path.join('uploads', save_name)
        content = extract_text(save_path, file_type)
    conn = get_db()
    conn.execute('INSERT INTO study_notes (title, month, content, file_path, file_type, created_at) VALUES (?,?,?,?,?,?)',
                 (title, month, content, file_path, file_type, datetime.now().isoformat()))
    conn.commit()
    conn.close()
    return redirect(url_for('admin'))

@app.route('/admin/add_form', methods=['POST'])
def add_form():
    # 2026-11-04 安全修复：原仅校验登录，任何职工可调接口新增样表
    if session.get('username') not in ADMINS:
        return render_template('no_access.html'), 403
    title = request.form['title']
    description = request.form['description']
    file = request.files.get('file')
    file_path = ''
    if file and file.filename:
        # 2026.8.11修复：原直接存原始文件名，同名文件会互相覆盖；加时间戳前缀（同add_note）
        fn = secure_filename(file.filename)
        save_name = f'form_{datetime.now().strftime("%Y%m%d%H%M%S")}_{fn}'
        file_path = os.path.join('uploads', save_name)
        file.save(os.path.join(app.config['UPLOAD_FOLDER'], save_name))
    conn = get_db()
    conn.execute('INSERT INTO form_templates (title, description, file_path, created_at) VALUES (?,?,?,?)',
                 (title, description, file_path, datetime.now().isoformat()))
    conn.commit()
    conn.close()
    return redirect(url_for('admin'))

@app.route('/admin/delete/<table>/<int:id>', methods=['GET', 'POST'])
def delete_item(table, id):
    # 2026-11-04 安全修复：原仅校验登录且为 GET，任何职工可直接删库记录
    if session.get('username') not in ADMINS:
        return render_template('no_access.html'), 403
    confirmation = confirm_action('删除这条资料？', url_for('admin'))
    if confirmation is not None:
        return confirmation
    allowed = {'notes': 'study_notes', 'forms': 'form_templates'}
    tb = allowed.get(table)
    if tb:
        conn = get_db()
        conn.execute(f'DELETE FROM {tb} WHERE id=?', (id,))
        conn.commit()
        conn.close()
    return redirect(url_for('admin'))

# ---- 合同交接 ----
@app.route('/handover', methods=['GET', 'POST'])
def handover():
    if not session.get('user_id'):
        return redirect(url_for('login'))
    # 查当前用户的科室
    user_dept = ''
    if session.get('display_name'):
        conn = get_db()
        row = conn.execute("SELECT dept FROM phonebook WHERE name LIKE ?", ('%' + session['display_name'].replace(' ', '%') + '%',)).fetchone()
        if row:
            user_dept = row['dept']
        conn.close()
    if request.method == 'POST':
        import re as _re_safe
        person = request.form.get('person', '').strip()
        dept = request.form.get('dept', '').strip()
        contract_name = request.form.get('contract_name', '').strip()
        note = request.form.get('note', '').strip()
        photo = request.files.get('photo')
        photo_name = ''
        if photo and photo.filename:
            from PIL import Image as ho_Img
            import io as ho_io
            # 2026.8.11修复：person是用户输入，直接拼文件名有路径穿越风险（可含/、\、..），过滤为安全字符
            _safe_person = _re_safe.sub(r'[\\/:*?"<>|\s]+', '_', person)[:20] or 'unknown'
            # 统一转JPEG（兼容HEIC等微信不支持的格式）
            photo_name = f'ho_{datetime.now().strftime("%Y%m%d%H%M%S")}_{_safe_person}.jpg'
            try:
                img = ho_Img.open(photo)
                # 转RGB（去掉透明通道）
                if img.mode in ('RGBA', 'P'):
                    img = img.convert('RGB')
                # 缩小到1200px（手机原图太大，上传加载都慢）
                w, h = img.size
                if w > 1200 or h > 1200:
                    ratio = 1200 / max(w, h)
                    img = img.resize((int(w*ratio), int(h*ratio)), ho_Img.LANCZOS)
                img.save(ho_os.path.join(HANDOVER_FOLDER, photo_name), 'JPEG', quality=75)
                # 同时生成缩略图（用于列表预览）
                thumb_name = f'thumb_{photo_name}'
                thumb = img.copy()
                tw, th = thumb.size
                if tw > 300 or th > 300:
                    ratio = 300 / max(tw, th)
                    thumb = thumb.resize((int(tw*ratio), int(th*ratio)), ho_Img.LANCZOS)
                thumb.save(ho_os.path.join(HANDOVER_FOLDER, thumb_name), 'JPEG', quality=60)
            except Exception:
                # 转码失败则直接保存原文件
                photo.save(ho_os.path.join(HANDOVER_FOLDER, photo_name))
        conn = get_db()
        conn.execute(
            "INSERT INTO handover (person, dept, contract_name, photo_path, note, status, created_at) VALUES (?,?,?,?,?,?,?)",
            (person, dept, contract_name, photo_name, note, '待交接', datetime.now().isoformat())
        )
        conn.commit()
        conn.close()
        push_notify('handover', '🔄 新交接班', f'{person} · {dept}', '/handover')
        return render_template('handover.html', done=True)
    return render_template('handover.html', done=request.args.get('done') == '1', user_dept=user_dept)

@app.route('/admin/handover')
def admin_handover():
    if not session.get('user_id') or session.get('username') not in ADMINS:
        return redirect(url_for('login'))
    status = request.args.get('status', '')
    page = request.args.get('page', 1, type=int)
    per_page = 20
    offset = (page - 1) * per_page
    conn = get_db()
    if status == '待交接':
        items = conn.execute("SELECT * FROM handover WHERE status='待交接' ORDER BY created_at DESC LIMIT ? OFFSET ?", (per_page, offset)).fetchall()
        total = conn.execute("SELECT COUNT(*) FROM handover WHERE status='待交接'").fetchone()[0]
    elif status == '已交接':
        items = conn.execute("SELECT * FROM handover WHERE status='已交接' ORDER BY created_at DESC LIMIT ? OFFSET ?", (per_page, offset)).fetchall()
        total = conn.execute("SELECT COUNT(*) FROM handover WHERE status='已交接'").fetchone()[0]
    else:
        items = conn.execute("SELECT * FROM handover ORDER BY created_at DESC LIMIT ? OFFSET ?", (per_page, offset)).fetchall()
        total = conn.execute("SELECT COUNT(*) FROM handover").fetchone()[0]
    pending = conn.execute("SELECT COUNT(*) FROM handover WHERE status='待交接'").fetchone()[0]
    done_count = conn.execute("SELECT COUNT(*) FROM handover WHERE status='已交接'").fetchone()[0]
    conn.close()
    total_pages = max(1, (total + per_page - 1) // per_page)
    return render_template('admin_handover.html', items=items, pending=pending, done_count=done_count, total=total, page=page, total_pages=total_pages, cur_status=status)

@app.route('/admin/handover/done/<int:id>', methods=['GET', 'POST'])
def handover_done(id):
    if not session.get('user_id') or session.get('username') not in ADMINS:
        return redirect(url_for('login'))
    confirmation = confirm_action('将这条记录标记为已交接？', url_for('admin_handover'))
    if confirmation is not None:
        return confirmation
    conn = get_db()
    conn.execute("UPDATE handover SET status='已交接', done_at=? WHERE id=?", (datetime.now().isoformat(), id))
    conn.commit()
    conn.close()
    return redirect(url_for('admin_handover'))

@app.route('/admin/handover/export')
def handover_export():
    if not session.get('user_id') or session.get('username') not in ADMINS:
        return redirect(url_for('login'))
    from openpyxl import Workbook
    from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
    conn = get_db()
    rows = conn.execute("SELECT person, dept, contract_name, status, created_at, done_at, note, photo_path FROM handover ORDER BY created_at DESC").fetchall()
    conn.close()

    wb = Workbook()
    ws = wb.active
    ws.title = '合同交接记录'

    header_font = Font(name='微软雅黑', bold=True, size=11, color='FFFFFF')
    header_fill = PatternFill(start_color='2563EB', end_color='2563EB', fill_type='solid')
    header_align = Alignment(horizontal='center', vertical='center')
    thin_border = Border(
        left=Side(style='thin'), right=Side(style='thin'),
        top=Side(style='thin'), bottom=Side(style='thin')
    )

    headers = ['交合同人', '科室', '合同名称', '状态', '提交时间', '交接时间', '备注', '照片']
    for col, h in enumerate(headers, 1):
        cell = ws.cell(row=1, column=col, value=h)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = header_align
        cell.border = thin_border

    data_font = Font(name='微软雅黑', size=10)
    data_align = Alignment(vertical='center')
    for i, r in enumerate(rows, 2):
        vals = [r[0], r[1], r[2], r[3], r[4], r[5] or '', r[6] or '', r[7] or '']
        for col, v in enumerate(vals, 1):
            cell = ws.cell(row=i, column=col, value=v)
            cell.font = data_font
            cell.alignment = data_align
            cell.border = thin_border

    widths = [14, 12, 28, 10, 22, 22, 20, 30]
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[chr(64 + i)].width = w

    # 保存到服务端固定位置
    export_dir = os.path.join(os.path.dirname(__file__), 'static', 'exports')
    os.makedirs(export_dir, exist_ok=True)
    from datetime import datetime
    ts = datetime.now().strftime('%Y%m%d_%H%M%S')
    filepath = os.path.join(export_dir, f'合同交接记录_{ts}.xlsx')
    wb.save(filepath)
    filename = os.path.basename(filepath)

    return render_template('handover_download.html', filename=filename, ts=ts)

@app.route('/handover/confirm')
def handover_confirm():
    if not session.get('user_id') or session.get('username') not in ADMINS:
        return redirect(url_for('login'))
    tab = request.args.get('tab', 'pending')
    page = request.args.get('page', 1, type=int)
    per_page = 20
    offset = (page - 1) * per_page
    conn = get_db()
    if tab == 'done':
        items = conn.execute("SELECT * FROM handover WHERE status='已交接' ORDER BY created_at DESC LIMIT ? OFFSET ?", (per_page, offset)).fetchall()
        count = conn.execute("SELECT COUNT(*) FROM handover WHERE status='已交接'").fetchone()[0]
    else:
        items = conn.execute("SELECT * FROM handover WHERE status='待交接' ORDER BY created_at DESC LIMIT ? OFFSET ?", (per_page, offset)).fetchall()
        count = conn.execute("SELECT COUNT(*) FROM handover WHERE status='待交接'").fetchone()[0]
    pending = conn.execute("SELECT COUNT(*) FROM handover WHERE status='待交接'").fetchone()[0]
    done_count = conn.execute("SELECT COUNT(*) FROM handover WHERE status='已交接'").fetchone()[0]
    total = conn.execute("SELECT COUNT(*) FROM handover").fetchone()[0]
    conn.close()
    total_pages = max(1, (count + per_page - 1) // per_page)
    return render_template('handover_confirm.html', items=items, tab=tab, pending=pending, done_count=done_count, total=total, count=count, page=page, total_pages=total_pages)

@app.route('/handover/confirm/<int:id>', methods=['GET', 'POST'])
def handover_confirm_done(id):
    if not session.get('user_id') or session.get('username') not in ADMINS:
        return redirect(url_for('login'))
    confirmation = confirm_action('将这条记录标记为已交接？', url_for('handover_confirm'))
    if confirmation is not None:
        return confirmation
    conn = get_db()
    conn.execute("UPDATE handover SET status='已交接', done_at=? WHERE id=?", (datetime.now().isoformat(), id))
    conn.commit()
    conn.close()
    return redirect(url_for('handover_confirm'))

@app.route('/handover/delete/<int:id>', methods=['GET', 'POST'])
def handover_delete(id):
    if not session.get('user_id') or session.get('username') not in ADMINS:
        return redirect(url_for('login'))
    confirmation = confirm_action('删除这条交接记录？', url_for('handover_confirm'))
    if confirmation is not None:
        return confirmation
    conn = get_db()
    conn.execute("DELETE FROM handover WHERE id=?", (id,))
    conn.commit()
    conn.close()
    return redirect(url_for('handover_confirm'))

@app.route('/admin/handover/delete/<int:id>', methods=['GET', 'POST'])
def admin_handover_delete(id):
    if not session.get('user_id') or session.get('username') not in ADMINS:
        return redirect(url_for('login'))
    confirmation = confirm_action('删除这条交接记录？', url_for('admin_handover'))
    if confirmation is not None:
        return confirmation
    conn = get_db()
    conn.execute("DELETE FROM handover WHERE id=?", (id,))
    conn.commit()
    conn.close()
    return redirect(url_for('admin_handover'))

# ===== 脏话词库 =====
@app.route('/suggestions')
def suggestions():
    if not session.get('user_id'):
        return redirect(url_for('login'))
    # 记录本次查看时间，下次首页用它判断是否有新建议
    from datetime import datetime
    now = datetime.now()
    session['sug_last_view'] = now.isoformat()
    conn = get_db()
    # 显示全部历史建议（一条不丢），按月份分组，最新月份在前
    # 2026.9.20 业务方定：点赞改纯匿名计数 —— 只读一个数字，不查「我赞过没」
    rows = conn.execute("""
        SELECT s.id, s.content, s.created_at, COALESCE(s.like_count, 0) AS like_count
        FROM suggestions s WHERE s.is_deleted = 0 ORDER BY s.id DESC
    """).fetchall()
    total_all = len(rows)
    conn.close()
    # 按 created_at 的前7位(YYYY-MM)分组
    import re
    groups = {}
    for r in rows:
        key = (r['created_at'] or '')[:7]
        if not re.match(r'^\d{4}-\d{2}$', key):
            key = '未知'
        groups.setdefault(key, []).append(r)
    group_list = []
    for key in sorted(groups.keys(), reverse=True):
        m = re.match(r'^(\d{4})-(\d{2})$', key)
        label = f"{int(m.group(1))}年{int(m.group(2))}月" if m else key
        group_list.append({'key': key, 'label': label, 'sugs': groups[key], 'count': len(groups[key])})
    is_admin = session.get('username') in ADMINS
    # 只读账号（分管领导/张三/李四，2026.9.18 业务方定）：能看大家的建议，不能发
    can_post = session.get('username') not in perm_sug_readonly()
    return render_template('suggestions.html', groups=group_list, total_all=total_all,
                           is_admin=is_admin, can_post=can_post, night=is_night_now())

@app.route('/api/suggestions', methods=['POST'])
def api_suggestions():
    if not session.get('user_id'):
        return jsonify({'ok': False, 'error': '未登录'}), 401
    # ⚠️ 服务端强制：只读账号禁止发建议（不是靠前端把输入框藏起来那种假限制）
    if session.get('username') in perm_sug_readonly():
        return jsonify({'ok': False, 'error': '本账号仅可查看建议，不能发布'}), 403
    data = request.get_json(silent=True)
    content = (data.get('content') if data else '').strip()
    if not content:
        return jsonify({'ok': False, 'error': '请输入内容'})
    if len(content) > 500:
        return jsonify({'ok': False, 'error': '内容不能超过500字'})
    # 脏话检测
    has_bad, word = check_bad_words(content)
    if has_bad:
        return jsonify({'ok': False, 'error': f'内容包含不文明用语，请文明发言（检测到：{word}）'})
    conn = get_db()
    from datetime import datetime
    conn.execute("INSERT INTO suggestions (content, created_at) VALUES (?, ?)",
                 (content, datetime.now().strftime('%Y-%m-%d %H:%M')))
    conn.commit()
    conn.close()
    # 匿名建议推送：只提醒有新的，绝不带内容（保密铁律）
    push_notify('suggestion', '💬 新匿名建议', '收到一条新的匿名建议，点击查看', '/suggestions')
    return jsonify({'ok': True})

@app.route('/api/suggestions/<int:sid>/like', methods=['POST'])
def api_suggestion_like(sid):
    """点赞（2026.9.20 业务方定：纯匿名计数 —— 点一次加一个，可以反复点，不记是谁点的）。

    ⚠️ 匿名边界：这里只做 `like_count = like_count + 1`，
       绝不写 user_id / 时间 / IP / 设备 —— 点赞的全部内容就是那个整数。
       返回体也只有 ok 和 count，不暴露任何身份信息；后台不给「谁赞的」查询入口。
    """
    if not session.get('user_id'):
        return jsonify({'ok': False, 'error': '未登录'}), 401
    conn = get_db()
    # 已删除/不存在的建议不能赞
    row = conn.execute("SELECT id FROM suggestions WHERE id=? AND is_deleted=0", (sid,)).fetchone()
    if not row:
        conn.close()
        return jsonify({'ok': False, 'error': '建议不存在'}), 404
    conn.execute("UPDATE suggestions SET like_count = COALESCE(like_count, 0) + 1 WHERE id=?", (sid,))
    conn.commit()
    n = conn.execute("SELECT like_count FROM suggestions WHERE id=?", (sid,)).fetchone()[0]
    conn.close()
    return jsonify({'ok': True, 'count': n})

@app.route('/admin/suggestions/delete/<int:id>', methods=['GET', 'POST'])
def admin_suggestions_delete(id):
    if not session.get('user_id') or session.get('username') not in ADMINS:
        return redirect(url_for('login'))
    confirmation = confirm_action('删除这条建议？', url_for('suggestions'))
    if confirmation is not None:
        return confirmation
    conn = get_db()
    conn.execute("UPDATE suggestions SET is_deleted=1 WHERE id=?", (id,))
    conn.commit()
    conn.close()
    return redirect(url_for('suggestions'))

@app.route('/admin/suggestions/export')
def admin_suggestions_export():
    if not session.get('user_id') or session.get('username') not in ADMINS:
        return redirect(url_for('login'))
    conn = get_db()
    rows = conn.execute("SELECT id, content, created_at FROM suggestions WHERE is_deleted=0 ORDER BY id DESC").fetchall()
    conn.close()
    import csv, io
    out = io.StringIO()
    out.write('\ufeff')  # BOM for Excel UTF-8
    w = csv.writer(out)
    w.writerow(['序号', '内容', '提交时间'])
    for r in rows:
        w.writerow([r['id'], r['content'], r['created_at']])
    from flask import Response
    return Response(out.getvalue(), mimetype='text/csv; charset=utf-8-sig',
                    headers={'Content-Disposition': 'attachment; filename=suggestions.csv'})

# ---- 图片加水印 ----
@app.route('/admin/changelog', methods=['GET', 'POST'])
def admin_changelog():
    if not session.get('user_id') or session.get('username') not in ADMINS:
        return redirect(url_for('login'))
    if request.method == 'POST':
        date = request.form.get('date', '').strip()
        content = request.form.get('content', '').strip()
        if date and content:
            conn = get_db()
            conn.execute("INSERT INTO changelog (date, content, created_at) VALUES (?, ?, datetime('now'))", (date, content))
            conn.commit()
            conn.close()
    conn = get_db()
    rows = conn.execute("SELECT * FROM changelog ORDER BY date DESC, id DESC").fetchall()
    conn.close()
    return render_template('admin_changelog.html', logs=rows, today=datetime.now().strftime('%Y-%m-%d'))

@app.route('/admin/changelog/delete/<int:id>', methods=['GET', 'POST'])
def admin_changelog_del(id):
    if not session.get('user_id') or session.get('username') not in ADMINS:
        return redirect(url_for('login'))
    confirmation = confirm_action('删除这条更新日志？', url_for('admin_changelog'))
    if confirmation is not None:
        return confirmation
    conn = get_db()
    conn.execute("DELETE FROM changelog WHERE id=?", (id,))
    conn.commit()
    conn.close()
    return redirect(url_for('admin_changelog'))

@app.route('/api/unread')
def api_unread():
    if not session.get('user_id'):
        return jsonify({'sug': 0, 'supply': 0})
    conn = get_db()
    sug_last = session.get('sug_last_view')
    if sug_last:
        sug = conn.execute("SELECT COUNT(*) FROM suggestions WHERE is_deleted=0 AND created_at > ?", (sug_last,)).fetchone()[0]
    else:
        sug = conn.execute("SELECT COUNT(*) FROM suggestions WHERE is_deleted=0").fetchone()[0]
    supply = conn.execute("SELECT COUNT(*) FROM office_supply_orders WHERE status='pending'").fetchone()[0]
    conn.close()
    return jsonify({'sug': sug, 'supply': supply})

# ---- 假期管理（2026.8.19 业务方需求：管理员自助增减假期，不找老黑）----

def _leave_norm_name(s):
    import re as _re
    return _re.sub(r'\s+', '', (s or '')).strip()


# ---- 连休计假规则（2026.9.15 业务方定）----
# 工程科室（运维一队~运维六队）：周六是上班日，照常计假；周日不计假、不登记
# 其他科室：周六、周日都不计假、不登记
ENG_DEPT_PREFIX = '工程'
WEEKDAY_CN = ['周一', '周二', '周三', '周四', '周五', '周六', '周日']


def leave_workdays(d1, d2, dept):
    """返回 (需要登记并计假的天列表, 被跳过的休息日列表)。d1/d2 为 datetime.date。"""
    from datetime import timedelta as _td
    is_eng = (dept or '').strip().startswith(ENG_DEPT_PREFIX)
    keep, skip = [], []
    cur = d1
    while cur <= d2:
        wd = cur.weekday()          # 5=周六, 6=周日
        off = (wd == 6) if is_eng else (wd >= 5)
        (skip if off else keep).append(cur)
        cur = cur + _td(days=1)
    return keep, skip

@app.route('/admin/vacations', methods=['GET', 'POST'])
def admin_vacations():
    if session.get('username') not in ADMINS:
        return render_template('no_access.html'), 403
    conn = get_db()
    flash_msg = None
    flash_err = None
    if request.method == 'POST':
        action = request.form.get('action', '')
        try:
            # edit=修改年假面板里的补登（2026.8.31）：走与 add 完全相同的单天登记逻辑
            if action in ('add', 'edit'):
                username = request.form.get('username', '').strip()
                mode = request.form.get('mode', 'single')  # single=单天 / multi=连休多天
                leave_type = request.form.get('leave_type', 'year')  # year=年假 / birthday=生日假
                if not username:
                    flash_err = '请选择人员'
                else:
                    row = conn.execute("SELECT * FROM leave_info WHERE username=?", (username,)).fetchone()
                    if row is None:
                        flash_err = '该人员没有年假记录，无法登记'
                    elif leave_type == 'birthday':
                        # 生日假：单独一天，不扣年假（只允许单天）
                        date_val = request.form.get('date', '').strip()
                        if not date_val:
                            flash_err = '请选择生日假日期'
                        else:
                            parts = date_val.split('-')
                            md = f"{int(parts[1])}.{int(parts[2])}" if len(parts) == 3 else date_val
                            bl_cur = (row['birthday_leave'] or '').strip()
                            if bl_cur and bl_cur != '未休':
                                flash_err = f"该人员生日假已休（{bl_cur}），无需重复登记"
                            else:
                                conn.execute("UPDATE leave_info SET birthday_leave=? WHERE username=?",
                                             (md, username))
                                conn.commit()
                                flash_msg = f"生日假登记成功：{row['display_name']} {md}（不占年假）"
                    elif mode == 'multi':
                        # 连休多天：起止日期，逐天登记、一次性扣减
                        date_start = request.form.get('date_start', '').strip()
                        date_end = request.form.get('date_end', '').strip()
                        if not date_start or not date_end:
                            flash_err = '请选择连休起止日期'
                        else:
                            from datetime import date as _date, timedelta as _td
                            try:
                                ys, ms, ds_ = map(int, date_start.split('-'))
                                ye, me, de = map(int, date_end.split('-'))
                                d1 = _date(ys, ms, ds_); d2 = _date(ye, me, de)
                            except Exception:
                                d1 = d2 = None
                            if d1 is None or d2 is None:
                                flash_err = '日期格式不正确'
                            elif d2 < d1:
                                flash_err = '结束日期不能早于开始日期'
                            else:
                                # 2026.9.15 业务方规则：按科室跳过休息日
                                #   工程科室（运维一队~六科）→ 只跳周日（周六是上班日）
                                #   其他科室 → 周六、周日都跳
                                keep, skip = leave_workdays(d1, d2, row['dept'])
                                if not keep:
                                    flash_err = '所选区间全是休息日（%s），无需登记' % '、'.join(
                                        '%d.%d' % (x.month, x.day) for x in skip)
                                else:
                                    days = len(keep)
                                    detail = (row['used_detail'] or '').strip()
                                    items = [x.strip() for x in detail.split('/') if x.strip()]
                                    remain = row['remain_days'] if row['remain_days'] is not None else 0
                                    # 检查要登记的每一天是否已登记
                                    new_mds = []
                                    conflict = None
                                    for cur in keep:
                                        md = f"{cur.month}.{cur.day}"
                                        if md in items or f"{md}（半天）" in items:
                                            conflict = md
                                            break
                                        new_mds.append(md)
                                    if conflict:
                                        flash_err = f"{conflict} 已登记过，无法连休（请撤销后再登记）"
                                    elif remain < days:
                                        flash_err = f"剩余年假不足：需 {days} 天，只剩 {remain} 天"
                                    else:
                                        items.extend(new_mds)
                                        remain = remain - days
                                        conn.execute("UPDATE leave_info SET used_detail=?, remain_days=? WHERE username=?",
                                                     ('/'.join(items), round(remain, 1), username))
                                        conn.commit()
                                        flash_msg = f"连休登记成功：{row['display_name']} {days} 天（{date_start} 至 {date_end}）"
                                        if skip:
                                            flash_msg += '，已自动跳过 %d 天休息日（%s）' % (
                                                len(skip), '、'.join('%d.%d' % (x.month, x.day) for x in skip))
                    else:
                        # 单天年假（原逻辑）
                        date_val = request.form.get('date', '').strip()  # 2026-08-19
                        half = request.form.get('half', '0') == '1'
                        if not date_val:
                            flash_err = '请选择休假日期'
                        else:
                            parts = date_val.split('-')
                            md = f"{int(parts[1])}.{int(parts[2])}" if len(parts) == 3 else date_val
                            detail = (row['used_detail'] or '').strip()
                            remain = row['remain_days'] if row['remain_days'] is not None else 0
                            items = [x.strip() for x in detail.split('/') if x.strip()]
                            same_half = f"{md}（半天）"
                            if md in items and same_half not in items:
                                flash_err = f"{md} 已登记为全天，无需重复登记"
                            elif same_half in items and not half:
                                items[items.index(same_half)] = md
                                remain = remain - 0.5
                                flash_msg = f"登记成功：{row['display_name']} {md} 全天（原半天已升级）"
                            elif md in items or same_half in items:
                                flash_err = f"{md} 已登记过，无需重复"
                            else:
                                need = 0.5 if half else 1.0
                                if remain < need:
                                    flash_err = f"剩余年假不足（剩余 {remain} 天），无法登记"
                                else:
                                    if half:
                                        items.append(same_half)
                                        remain = remain - 0.5
                                    else:
                                        items.append(md)
                                        remain = remain - 1.0
                                    flash_msg = f"登记成功：{row['display_name']} {md}" + ("（半天）" if half else "（全天）")
                            if flash_msg or (flash_err is None):
                                conn.execute("UPDATE leave_info SET used_detail=?, remain_days=? WHERE username=?",
                                             ('/'.join(items), round(remain, 1), username))
                                conn.commit()
            elif action == 'undo':
                # 撤销最近一条休假记录
                username = request.form.get('username', '').strip()
                row = conn.execute("SELECT * FROM leave_info WHERE username=?", (username,)).fetchone()
                if row is None or not (row['used_detail'] or '').strip():
                    flash_err = '没有可撤销的记录'
                else:
                    items = [x.strip() for x in row['used_detail'].split('/') if x.strip()]
                    last = items.pop()
                    remain = (row['remain_days'] if row['remain_days'] is not None else 0) + (0.5 if '（半天）' in last else 1.0)
                    conn.execute("UPDATE leave_info SET used_detail=?, remain_days=? WHERE username=?",
                                 ('/'.join(items), round(remain, 1), username))
                    conn.commit()
                    flash_msg = f"已撤销 {_leave_norm_name(row['display_name'])} 的 {last}，剩余天数已加回"
            elif action == 'del':
                # 修改年假（2026.8.31 业务方需求）：删除已休明细中的任意一条，天数自动加回
                username = request.form.get('username', '').strip()
                date_val = (request.form.get('date', '') or '').strip()
                row = conn.execute("SELECT * FROM leave_info WHERE username=?", (username,)).fetchone()
                if row is None:
                    flash_err = '没有该人员记录'
                elif not date_val:
                    flash_err = '缺少要删除的记录'
                else:
                    items = [x.strip() for x in (row['used_detail'] or '').split('/') if x.strip()]
                    if date_val not in items:
                        flash_err = f'未找到记录「{date_val}」，可能已被删除'
                    else:
                        items.remove(date_val)
                        remain = (row['remain_days'] if row['remain_days'] is not None else 0) + (0.5 if '（半天）' in date_val else 1.0)
                        conn.execute("UPDATE leave_info SET used_detail=?, remain_days=? WHERE username=?",
                                     ('/'.join(items), round(remain, 1), username))
                        conn.commit()
                        flash_msg = f"已删除 {_leave_norm_name(row['display_name'])} 的 {date_val}，剩余天数已加回"
            elif action == 'fix':
                # 手动修正剩余天数
                username = request.form.get('username', '').strip()
                new_remain = request.form.get('remain', '').strip()
                try:
                    new_remain = float(new_remain)
                except ValueError:
                    flash_err = '剩余天数必须是数字'
                    new_remain = None
                if new_remain is not None:
                    conn.execute("UPDATE leave_info SET remain_days=? WHERE username=?", (new_remain, username))
                    conn.commit()
                    flash_msg = f"已将剩余天数修正为 {new_remain} 天"
        except Exception as e:
            conn.rollback()
            flash_err = f'操作失败: {e}'
    rows = conn.execute("SELECT * FROM leave_info ORDER BY dept, display_name").fetchall()
    conn.close()
    return render_template('admin_vacations.html', rows=rows, flash=flash_msg, err=flash_err,
                           norm=_leave_norm_name)

# ---- 办公用品申领 ----

# ==================== 账号管理（2026.11.16 业务方定）====================
# 需求：在后台里随时新增/删除账号，新增时选「权限包」（管理员/领导/职工），
# 权限自动配好；细致的再去 /admin/permissions 单独调。


def _accounts_ctx(flash_msg=None, flash_err=None, form=None):
    _c = get_db()
    users = _c.execute("""
        SELECT id, username, display_name, dept, COALESCE(role,'staff') AS role
        FROM users
        ORDER BY CASE COALESCE(role,'staff')
                   WHEN 'admin' THEN 0 WHEN 'leader' THEN 1 ELSE 2 END,
                 dept, display_name
    """).fetchall()
    perms = {}
    for _r in _c.execute('SELECT username, perm_group FROM permissions'):
        perms.setdefault(_r['username'], set()).add(_r['perm_group'])
    _c.close()
    # 2026-12-10 业务方要求：全部账号下面按科室分类。科室按人数从多到少，未设科室排最后。
    _groups, _idx = [], {}
    for _u in users:
        _dn = (_u['dept'] or '').strip() or '未设科室'
        if _dn not in _idx:
            _idx[_dn] = {'name': _dn, 'users': []}
            _groups.append(_idx[_dn])
        _idx[_dn]['users'].append(_u)
    _groups.sort(key=lambda g: (g['name'] == '未设科室', -len(g['users']), g['name']))
    return dict(users=users, dept_groups=_groups, perms=perms, packs=ROLE_PACKS, role_label=ROLE_LABEL,
                perm_keys=PERM_GROUP_KEYS, me=session.get('username'),
                admins=admin_usernames(), flash=flash_msg, err=flash_err, form=form or {})


def _accounts_render(flash_msg=None, flash_err=None, form=None, code=200):
    return render_template('admin_accounts.html',
                           **_accounts_ctx(flash_msg, flash_err, form)), code


@app.route('/admin/accounts')
def admin_accounts():
    if session.get('username') not in ADMINS:
        return render_template('no_access.html'), 403
    return _accounts_render()


@app.route('/admin/accounts/add', methods=['POST'])
def admin_accounts_add():
    if session.get('username') not in ADMINS:
        return render_template('no_access.html'), 403
    name = (request.form.get('display_name') or '').strip()
    username = (request.form.get('username') or '').strip().lower()
    dept = (request.form.get('dept') or '').strip()
    role = (request.form.get('role') or 'staff').strip()
    form = dict(display_name=name, username=username, dept=dept, role=role)

    err = None
    if not name:
        err = '姓名不能为空'
    elif not re.match(r'^[a-z][a-z0-9]{1,19}$', username):
        err = '登录名只能用字母开头的小写字母和数字，2-20 位'
    elif role not in ROLE_PERMS:
        err = '权限包参数不对'
    if err:
        return _accounts_render(flash_err=err, form=form)

    initial_password = token_urlsafe(12)
    _c = get_db()
    try:
        if _c.execute('SELECT 1 FROM users WHERE username=?', (username,)).fetchone():
            err = '登录名「%s」已经被占用了' % username
        else:
            _c.execute('INSERT INTO users (username, password_hash, display_name, dept, role) VALUES (?,?,?,?,?)',
                       (username, generate_password_hash(initial_password), name, _clean_dept(dept or '') or (dept or ''), role))  # 2026.12.01 防脏：粘通讯录整段会带人数电话
            for _g in ROLE_PERMS[role]:
                _c.execute('INSERT OR IGNORE INTO permissions (perm_group, username) VALUES (?,?)', (_g, username))
            _c.commit()
            invalidate_perm_cache()
    except Exception as _e:
        _c.rollback()
        err = '新增失败：%s' % _e
    finally:
        _c.close()
    if err:
        return _accounts_render(flash_err=err, form=form)
    page, code = _accounts_render(flash_msg='已添加 %s（登录名 %s），权限包：%s，初始密码 %s'
                                  % (name, username, ROLE_LABEL.get(role, role), initial_password))
    return page, code, {'Cache-Control': 'no-store'}


@app.route('/admin/accounts/role', methods=['POST'])
def admin_accounts_role():
    if session.get('username') not in ADMINS:
        return render_template('no_access.html'), 403
    target = (request.form.get('username') or '').strip()
    role = (request.form.get('role') or '').strip()

    if not target:
        return _accounts_render(flash_err='没选中账号')
    if target == 'admin':
        return _accounts_render(flash_err='站长账号（admin）的权限包不能改')
    if role not in ROLE_PERMS:
        return _accounts_render(flash_err='权限包参数不对')

    _c = get_db()
    try:
        if not _c.execute('SELECT 1 FROM users WHERE username=?', (target,)).fetchone():
            _c.close()
            return _accounts_render(flash_err='账号「%s」不存在' % target)
        _c.execute('UPDATE users SET role=? WHERE username=?', (role, target))
        # 换包 = 按新包重置这四项，手工加的也在其中（页面上已提示）
        _ph = ','.join('?' * len(PERM_GROUP_KEYS))
        _c.execute('DELETE FROM permissions WHERE username=? AND perm_group IN (%s)' % _ph,
                   tuple([target] + PERM_GROUP_KEYS))
        for _g in ROLE_PERMS[role]:
            _c.execute('INSERT OR IGNORE INTO permissions (perm_group, username) VALUES (?,?)', (_g, target))
        _c.commit()
        invalidate_perm_cache()
    except Exception as _e:
        _c.rollback()
        _c.close()
        return _accounts_render(flash_err='修改失败：%s' % _e)
    _c.close()
    return _accounts_render(flash_msg='%s 的权限包已改成「%s」' % (target, ROLE_LABEL.get(role, role)))


@app.route('/admin/accounts/delete', methods=['POST'])
def admin_accounts_delete():
    if session.get('username') not in ADMINS:
        return render_template('no_access.html'), 403
    target = (request.form.get('username') or '').strip()
    confirm = (request.form.get('confirm') or '').strip()

    if not target:
        return _accounts_render(flash_err='没选中账号')
    if target == 'admin':
        return _accounts_render(flash_err='站长账号（admin）不能删')
    if target == session.get('username'):
        return _accounts_render(flash_err='不能删除自己正在用的账号')
    if confirm != target:
        return _accounts_render(flash_err='请把要删的登录名「%s」原样敲进确认框' % target)

    _c = get_db()
    try:
        row = _c.execute('SELECT display_name FROM users WHERE username=?', (target,)).fetchone()
        if not row:
            _c.close()
            return _accounts_render(flash_err='账号「%s」不存在' % target)
        _c.close()
        # 删之前先备一份库，误删可回滚
        _bdir = os.path.join(os.path.dirname(DB_PATH), 'backups')
        os.makedirs(_bdir, exist_ok=True)
        _stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        _bak = os.path.join(_bdir, 'data.db.bak_deluser_%s_%s' % (target, _stamp))
        with closing(get_db()) as source, closing(sqlite3.connect(_bak)) as backup:
            source.backup(backup)

        _c = get_db()
        _c.execute('DELETE FROM users WHERE username=?', (target,))
        _c.execute('DELETE FROM permissions WHERE username=?', (target,))
        _c.execute('DELETE FROM device_bindings WHERE username=?', (target,))
        _c.commit()
        _c.close()
        invalidate_perm_cache()
        revoke_remember_tokens(target)
        return _accounts_render(flash_msg='已删除 %s（%s）。删除前的库备份在 backups/%s'
                                % (row['display_name'], target, os.path.basename(_bak)))
    except Exception as _e:
        try:
            _c.rollback()
            _c.close()
        except Exception:
            pass
        return _accounts_render(flash_err='删除失败：%s' % _e)
