# -*- coding: utf-8 -*-
"""施工日志模块（2026.11.16 框架版）

业务来源：安监科（安全部负责人）提出——上传工程台账（工程编号 / 工程名称 / 科室 / 施工员），
系统按工程拆到每个施工员，施工员点进去上传施工日志（Word / PDF），
本科室全体 + 安全部 + 管理员实时查看、打包下载。

权限（2026.11.16 业务方拍板）：
  - 上传：该工程对应的施工员本人（管理员可代传）
  - 查看：工程归属科室全体、安全部全体、管理员
  - 打包下载：与查看同权

文件落 uploads/sitelog/files/<工程编号>/，本期不接工作文件夹归档。
"""
import io
import os
import re
import secrets
import sqlite3
import tempfile
import zipfile
from datetime import datetime, timedelta

from flask import (request, session, jsonify, render_template, send_file,
                   redirect, url_for, abort)

from core import app, get_db, _clean_dept, ADMINS
from station_uploads import save_batch, upload_message

BASE = os.path.dirname(os.path.abspath(__file__))
LOG_FILES = os.path.join(BASE, 'uploads', 'sitelog', 'files')

ALLOWED_EXT = {'.doc', '.docx', '.pdf'}
MAX_SIZE = 40 * 1024 * 1024

WATCH_DEPT = '安全部'
PROJ_DEPTS = ['运维一队', '运维二队', '运维三队', '运维四队', '运维五队', '运维六队']
DEPT_ORDER = {d: i for i, d in enumerate(PROJ_DEPTS + [WATCH_DEPT])}


def _ensure_tables():
    c = get_db()
    c.executescript('''
    CREATE TABLE IF NOT EXISTS sitelog_projects (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      project_no TEXT NOT NULL UNIQUE,
      project_name TEXT DEFAULT '',
      dept TEXT DEFAULT '',
      owner_username TEXT DEFAULT '',
      owner_name TEXT DEFAULT '',
      status TEXT DEFAULT 'active',
      remark TEXT DEFAULT '',
      imported_by TEXT DEFAULT '',
      created_at TEXT,
      updated_at TEXT
    );
    CREATE TABLE IF NOT EXISTS sitelog_uploads (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      project_no TEXT NOT NULL,
      log_date TEXT DEFAULT '',
      username TEXT NOT NULL,
      display_name TEXT DEFAULT '',
      dept TEXT DEFAULT '',
      orig_name TEXT DEFAULT '',
      stored_name TEXT DEFAULT '',
      stored_path TEXT DEFAULT '',
      size INTEGER DEFAULT 0,
      note TEXT DEFAULT '',
      created_at TEXT
    );
    CREATE INDEX IF NOT EXISTS idx_sl_proj ON sitelog_uploads(project_no);
    CREATE INDEX IF NOT EXISTS idx_sl_time ON sitelog_uploads(created_at);
    ''')
    c.commit()
    c.close()


try:
    _ensure_tables()
except Exception:
    pass


# ---------------------------------------------------------------- 工具
def _me():
    u = session.get('username')
    if not u:
        return None
    c = get_db()
    row = c.execute('SELECT username, display_name, dept FROM users WHERE username=?', (u,)).fetchone()
    c.close()
    if not row:
        return None
    return {'username': row['username'],
            'name': (row['display_name'] or row['username']).strip(),
            'dept': _clean_dept(row['dept'])}


def _is_admin():
    return session.get('username') in ADMINS


def _is_watch(me):
    return bool(me) and me['dept'] == WATCH_DEPT


def _safe_name(name):
    n = os.path.basename(str(name or '')).strip()
    n = re.sub(r'[\\/:*?"<>|\r\n\t]', '_', n)
    n = n.lstrip('.')
    return n[:120] or 'file'


def _safe_dir(no):
    return re.sub(r'[\\/:*?"<>|\r\n\t]', '_', str(no or '')).strip() or 'unknown'


def _norm_person(s):
    """姓名归一：去所有空白（库里'孙七'和表里'孙七'要能对上）"""
    return re.sub(r'\s+', '', str(s or ''))


def _norm_dept(s):
    """科室归一：'一科' / '运维一队8人' / '运维一队' 都收敛到 '运维一队'"""
    t = _clean_dept(s)
    t = re.sub(r'^\d+\.', '', t)
    if not t:
        return ''
    if t in PROJ_DEPTS:
        return t
    m = re.match(r'^(?:工程)?([一二三四五六])科', t)
    if m:
        return '工程%s科' % m.group(1)
    if WATCH_DEPT in t or t in ('安监科', '安全部'):
        return WATCH_DEPT
    return t


def _can_view(me, proj):
    if not me or not proj:
        return False
    if _is_admin() or _is_watch(me):
        return True
    if proj['dept'] and proj['dept'] == me['dept']:
        return True
    return proj['owner_username'] == me['username']


def _can_upload(me, proj):
    if not me or not proj:
        return False
    if _is_admin():
        return True
    return bool(proj['owner_username']) and proj['owner_username'] == me['username']


def _week_monday(now=None):
    now = now or datetime.now()
    return (now - timedelta(days=now.weekday())).strftime('%Y-%m-%d')


def _get_proj(no):
    c = get_db()
    row = c.execute('SELECT * FROM sitelog_projects WHERE project_no=?', (no,)).fetchone()
    c.close()
    return row


def _load_projects():
    """全部工程 + 每项的日志统计（份数、最后上传、本周份数）"""
    c = get_db()
    stat = {}
    monday = _week_monday()
    for r in c.execute('''SELECT project_no, COUNT(*) AS n, MAX(created_at) AS last,
                                 SUM(CASE WHEN created_at >= ? THEN 1 ELSE 0 END) AS wn
                          FROM sitelog_uploads GROUP BY project_no''', (monday,)):
        stat[r['project_no']] = {'n': r['n'], 'last': r['last'] or '', 'week': r['wn'] or 0}
    rows = c.execute('SELECT * FROM sitelog_projects').fetchall()
    c.close()
    out = []
    for r in rows:
        d = dict(r)
        s = stat.get(r['project_no'], {'n': 0, 'last': '', 'week': 0})
        d.update({'logs': s['n'], 'last_at': s['last'], 'week_logs': s['week']})
        out.append(d)
    out.sort(key=lambda x: (DEPT_ORDER.get(x['dept'], 99), x['project_no']))
    return out


def _visible(me, projects):
    return [p for p in projects if _can_view(me, p)]


# ---------------------------------------------------------------- 列表页
@app.route('/sitelog')
def sitelog_home():
    me = _me()
    if not me:
        return redirect(url_for('login'))
    allp = _load_projects()
    view = _visible(me, allp)
    mine = [p for p in view if p['owner_username'] == me['username']]
    watch = _is_admin() or _is_watch(me)

    dept = (request.args.get('dept') or '').strip()
    if dept and dept != '全部':
        view = [p for p in view if p['dept'] == dept]

    depts = []
    for p in allp:
        if p['dept'] and p['dept'] not in depts:
            depts.append(p['dept'])
    depts.sort(key=lambda d: DEPT_ORDER.get(d, 99))

    total_logs = sum(p['logs'] for p in view)
    week_logs = sum(p['week_logs'] for p in view)
    no_log = [p for p in view if not p['logs']]

    return render_template('sitelog_home.html', me=me, projects=view, all_count=len(allp),
                           mine=mine, watch=watch, depts=depts, dept_sel=dept,
                           total_logs=total_logs, week_logs=week_logs,
                           no_log_count=len(no_log), my_count=len(mine))


@app.route('/sitelog/template.xlsx')
def sitelog_template():
    me = _me()
    if not me:
        return redirect(url_for('login'))
    if not (_is_admin() or _is_watch(me)):
        abort(403)
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = '工程台账'
    ws.append(['工程编号', '工程名称', '所属科室', '施工员'])
    ws.append(['GC-2026-0001', '示例：示范路DN600管道工程', '运维一队', '赵六'])
    for col, w in zip('ABCD', (20, 40, 14, 12)):
        ws.column_dimensions[col].width = w
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return send_file(buf, as_attachment=True, download_name='施工日志工程台账模板.xlsx',
                     mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')


# ---------------------------------------------------------------- 台账导入
_HEAD_ALIAS = {
    'project_no': ('工程编号', '工程号', '编号', '项目编号'),
    'project_name': ('工程名称', '项目名称', '名称'),
    'dept': ('所属科室', '科室', '单位', '施工单位'),
    'owner_name': ('施工员', '负责人', '责任人', '施工人员', '姓名'),
}


def _pick_col(headers, key):
    """按别名优先级找列号；先精确后包含"""
    names = [_norm_person(h) for h in headers]
    for alias in _HEAD_ALIAS[key]:
        for i, h in enumerate(names):
            if h == alias:
                return i
    for alias in _HEAD_ALIAS[key]:
        for i, h in enumerate(names):
            if alias in h:
                return i
    return -1


@app.route('/api/sitelog/import', methods=['POST'])
def sitelog_import():
    me = _me()
    if not me:
        return jsonify({'ok': False, 'msg': '未登录'}), 401
    if not (_is_admin() or _is_watch(me)):
        return jsonify({'ok': False, 'msg': '只有安监科和管理员能导入台账'}), 403
    f = request.files.get('file')
    if not f:
        return jsonify({'ok': False, 'msg': '没收到表格'}), 400
    ext = os.path.splitext(f.filename or '')[1].lower()
    if ext not in ('.xlsx', '.xlsm'):
        return jsonify({'ok': False, 'msg': '台账请用 .xlsx（Excel 另存一下）'}), 400

    try:
        from openpyxl import load_workbook
        wb = load_workbook(f, data_only=True, read_only=True)
    except Exception as e:
        return jsonify({'ok': False, 'msg': '表格打不开：%s' % e}), 400

    ws = wb[wb.sheetnames[0]]
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        return jsonify({'ok': False, 'msg': '表格是空的'}), 400

    # 表头最多在前 5 行里找
    hi = -1
    idx = {}
    for i, row in enumerate(rows[:5]):
        cand = {k: _pick_col(row, k) for k in _HEAD_ALIAS}
        if cand['project_no'] >= 0 and (cand['dept'] >= 0 or cand['owner_name'] >= 0):
            hi, idx = i, cand
            break
    if hi < 0:
        return jsonify({'ok': False,
                        'msg': '没认出表头，需要包含「工程编号 / 所属科室 / 施工员」这几列'}), 400

    c = get_db()
    # 姓名 → 账号（全院索引，同科室优先）
    people = {}
    for r in c.execute('SELECT username, display_name, dept FROM users'):
        nm = _norm_person(r['display_name'] or '')
        if not nm:
            continue
        people.setdefault(nm, []).append({'username': r['username'], 'dept': _clean_dept(r['dept'])})

    added, updated, skipped = 0, 0, []
    now = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    for row in rows[hi + 1:]:
        if not row:
            continue

        def cell(k):
            i = idx.get(k, -1)
            if i < 0 or i >= len(row):
                return ''
            v = row[i]
            return '' if v is None else str(v).strip()

        no = cell('project_no')
        if not no or no in ('None', '-'):
            continue
        name = cell('project_name')
        dept = _norm_dept(cell('dept'))
        pname = _norm_person(cell('owner_name'))

        owner_u, owner_n = '', pname
        if pname:
            cands = people.get(pname, [])
            same = [x for x in cands if x['dept'] == dept]
            pick = (same or cands or [None])[0]
            if pick:
                owner_u = pick['username']
            else:
                skipped.append(no)

        old = c.execute('SELECT id FROM sitelog_projects WHERE project_no=?', (no,)).fetchone()
        if old:
            c.execute('''UPDATE sitelog_projects
                         SET project_name=COALESCE(NULLIF(?,''),project_name),
                             dept=COALESCE(NULLIF(?,''),dept),
                             owner_username=?, owner_name=COALESCE(NULLIF(?,''),owner_name),
                             updated_at=? WHERE project_no=?''',
                      (name, dept, owner_u, owner_n, now, no))
            updated += 1
        else:
            c.execute('''INSERT INTO sitelog_projects
                         (project_no, project_name, dept, owner_username, owner_name,
                          status, imported_by, created_at, updated_at)
                         VALUES (?,?,?,?,?,'active',?,?,?)''',
                      (no, name, dept, owner_u, owner_n, me['username'], now, now))
            added += 1
    c.commit()
    c.close()

    msg = '导入完成：新增 %d 个工程，更新 %d 个' % (added, updated)
    if skipped:
        msg += '；%d 个施工员姓名在账号里没找到（%s）' % (len(skipped), '、'.join(skipped[:5]))
    return jsonify({'ok': True, 'msg': msg, 'added': added, 'updated': updated,
                    'unmatched': skipped})


# ---------------------------------------------------------------- 工程详情
@app.route('/sitelog/<path:project_no>')
def sitelog_detail(project_no):
    me = _me()
    if not me:
        return redirect(url_for('login'))
    proj = _get_proj(project_no)
    if not proj:
        abort(404)
    if not _can_view(me, proj):
        abort(403)
    c = get_db()
    files = c.execute('''SELECT * FROM sitelog_uploads WHERE project_no=?
                         ORDER BY COALESCE(NULLIF(log_date,''), created_at) DESC, id DESC''',
                      (project_no,)).fetchall()
    c.close()
    files = [dict(f) for f in files]
    return render_template('sitelog_detail.html', me=me, p=dict(proj), files=files,
                           can_upload=_can_upload(me, proj),
                           watch=(_is_admin() or _is_watch(me)),
                           total=len(files))


# ---------------------------------------------------------------- 上传
@app.route('/api/sitelog/upload', methods=['POST'])
def sitelog_upload():
    me = _me()
    if not me:
        return jsonify({'ok': False, 'msg': '未登录'}), 401
    no = (request.form.get('project_no') or '').strip()
    proj = _get_proj(no)
    if not proj:
        return jsonify({'ok': False, 'msg': '工程不存在'}), 404
    if not _can_upload(me, proj):
        return jsonify({'ok': False,
                        'msg': '这个工程不是你负责的，只有对应施工员能上传'}), 403

    fs = request.files.getlist('files')
    if not fs:
        return jsonify({'ok': False, 'msg': '没收到文件'}), 400
    log_date = (request.form.get('log_date') or '').strip()[:10]
    note = (request.form.get('note') or '').strip()[:200]

    folder = os.path.join(LOG_FILES, _safe_dir(no))
    c = get_db()

    def stored_name(ext):
        return '%s_%s_%s_%s%s' % (_safe_dir(no)[:24], me['username'],
                                  datetime.now().strftime('%Y%m%d%H%M%S'), secrets.token_hex(3), ext)

    def record(orig, stored, path, size):
        c.execute("""INSERT INTO sitelog_uploads
                     (project_no, log_date, username, display_name, dept, orig_name,
                      stored_name, stored_path, size, note, created_at)
                     VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                  (no, log_date, me['username'], me['name'], me['dept'], orig, stored, path,
                   size, note, datetime.now().strftime('%Y-%m-%d %H:%M:%S')))

    try:
        os.makedirs(folder, exist_ok=True)
        saved, failed = save_batch(fs, folder, ALLOWED_EXT, MAX_SIZE, _safe_name, stored_name,
                                   record, c, app.logger)
    except (OSError, sqlite3.Error):
        app.logger.exception('Site log upload could not be stored')
        return jsonify(ok=False, msg='文件暂未保存，请稍后重试'), 500
    finally:
        c.close()
    return jsonify(ok=bool(saved), msg=upload_message('已上传 ', saved, failed),
                   files=saved, failed=failed), 200 if saved else 400


# ---------------------------------------------------------------- 下载 / 查看
def _file_row(uid, me):
    c = get_db()
    row = c.execute('SELECT * FROM sitelog_uploads WHERE id=?', (uid,)).fetchone()
    c.close()
    if not row:
        abort(404)
    proj = _get_proj(row['project_no'])
    if not _can_view(me, proj):
        abort(403)
    p = row['stored_path']
    if not p or not os.path.isfile(p):
        abort(404)
    return row, p


@app.route('/sitelog/dl/<int:uid>')
def sitelog_download(uid):
    me = _me()
    if not me:
        return redirect(url_for('login'))
    row, p = _file_row(uid, me)
    return send_file(p, as_attachment=True, download_name=row['orig_name'] or os.path.basename(p))


@app.route('/sitelog/view/<int:uid>')
def sitelog_view(uid):
    """在线看：PDF 直接内嵌，Word 交给浏览器（手机上多数会下载）"""
    me = _me()
    if not me:
        return redirect(url_for('login'))
    row, p = _file_row(uid, me)
    return send_file(p, as_attachment=False, download_name=row['orig_name'] or os.path.basename(p))



# ---------------------------------------------------------------- Word 转 HTML（在线看）
def _docx_to_html(path):
    """把 .docx 按正文顺序转成简单 HTML：段落 + 表格。
    前端 mammoth 在部分环境里会卡死，改服务端转，稳且快。"""
    import html as _h
    from docx import Document
    from docx.table import Table
    from docx.text.paragraph import Paragraph
    from docx.oxml.ns import qn

    doc = Document(path)
    out = []
    body = doc.element.body
    for child in body.iterchildren():
        if child.tag == qn('w:p'):
            para = Paragraph(child, doc)
            txt = (para.text or '').strip()
            if not txt:
                continue
            style = ((para.style.name if para.style is not None else '') or '').lower()
            tag = 'p'
            if 'heading' in style or 'title' in style:
                num = ''.join(ch for ch in style if ch.isdigit())
                tag = 'h' + (num if num in ('1', '2', '3', '4') else '2')
            out.append('<%s>%s</%s>' % (tag, _h.escape(txt), tag))
        elif child.tag == qn('w:tbl'):
            tbl = Table(child, doc)
            parts = ['<table>']
            for row in tbl.rows:
                parts.append('<tr>')
                for cell in row.cells:
                    parts.append('<td>%s</td>' % _h.escape((cell.text or '').strip()))
                parts.append('</tr>')
            parts.append('</table>')
            out.append(''.join(parts))
    return ''.join(out)


@app.route('/sitelog/html/<int:uid>')
def sitelog_html(uid):
    """给预览弹层取 docx 的 HTML 片段"""
    me = _me()
    if not me:
        return jsonify(ok=False, msg='未登录'), 401
    row, p = _file_row(uid, me)
    name = (row['orig_name'] or '').lower()
    if not (name.endswith('.docx') or name.endswith('.doc')):
        return jsonify(ok=False, msg='这个格式不支持在线看')
    try:
        src = p
        if name.endswith('.doc'):
            from routes_online import _doc_to_docx
            raw, why = _doc_to_docx(open(p, 'rb').read())
            if not raw:
                return jsonify(ok=False, msg='老版 .doc 转档失败（%s），先下载用 Word 打开' % why)
            src = io.BytesIO(raw)
        return jsonify(ok=True, html=_docx_to_html(src))
    except Exception as e:
        return jsonify(ok=False, msg='文档解析失败：%s' % e)

# ---------------------------------------------------------------- 打包下载
@app.route('/sitelog/zip')
def sitelog_zip():
    me = _me()
    if not me:
        return redirect(url_for('login'))
    scope = (request.args.get('scope') or 'dept').strip()
    val = (request.args.get('val') or '').strip()

    allp = _visible(me, _load_projects())
    if scope == 'project':
        allp = [p for p in allp if p['project_no'] == val]
    elif scope == 'dept' and val:
        allp = [p for p in allp if p['dept'] == val]
    if not allp:
        abort(404)

    by_no = {p['project_no']: p for p in allp}
    c = get_db()
    q = ','.join('?' * len(by_no))
    rows = c.execute('SELECT * FROM sitelog_uploads WHERE project_no IN (%s) '
                     'ORDER BY project_no, id' % q, tuple(by_no)).fetchall()
    c.close()
    if not rows:
        abort(404, description='这些工程还没有日志')

    buf = tempfile.TemporaryFile()
    try:
        used = set()
        with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
            for r in rows:
                p = r['stored_path']
                if not p or not os.path.isfile(p):
                    continue
                proj = by_no.get(r['project_no']) or {}
                folder = '%s_%s' % (r['project_no'], (proj.get('project_name') or '')[:30])
                arc = '%s/%s' % (_safe_name(folder), r['orig_name'] or os.path.basename(p))
                base, ext = os.path.splitext(arc)
                n = 2
                while arc in used:
                    arc = '%s(%d)%s' % (base, n, ext)
                    n += 1
                used.add(arc)
                z.write(p, arc)
        if not used:
            abort(404, description='这些工程的日志文件暂不可用')
        size = buf.tell()
        buf.seek(0)
    except Exception:
        buf.close()
        raise

    if scope == 'project':
        name = '%s_施工日志.zip' % val
    elif scope == 'dept' and val:
        name = '%s_施工日志.zip' % val
    else:
        name = '施工日志_%s.zip' % datetime.now().strftime('%Y%m%d')
    try:
        response = send_file(buf, mimetype='application/zip', as_attachment=True, download_name=name)
        response.content_length = size
        return response
    except Exception:
        buf.close()
        raise
