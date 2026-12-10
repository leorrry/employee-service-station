# -*- coding: utf-8 -*-
"""科室报表上报模块（2026.11.3）

业务方定的范式：科室上传成品文件 → 综合部汇总。
  - 不做在线填表
  - 每张表：样表下载 / 样表预览 / 本科室往期已交 / 上传入口
  - 上传后自动归档进「2026工作文件」，目录结构复刻业务方手搓的命名，新建层一律加 H

归档由 root 的 report-archiver.timer 每分钟执行，本模块只把文件存进
uploads/reports/inbox/ 并往 report_uploads 表写一条 pending 记录。
"""
import json
import os
import re
import secrets
import sqlite3
from datetime import datetime

from flask import (make_response, request, session, jsonify, render_template, send_file,
                   redirect, url_for, abort)

from core import app, get_db, _clean_dept, ADMINS
from station_uploads import save_batch, upload_message
from report_defs import (REPORTS, ORDER, period_key, period_dirname,
                         period_label, dept_short, due_at, timeline_nodes,
                         is_open, open_hint, TOGGLEABLE, H,
                         pick_display_files)
from routes_online import (can_manage_reports, can_write_reports,
                          is_readonly_leader, online_cards)

BASE = os.path.dirname(os.path.abspath(__file__))
INBOX = os.path.join(BASE, 'uploads', 'reports', 'inbox')
INDEX_PATH = os.path.join(BASE, 'uploads', 'reports', '_index.json')
ARCHIVER_PY = '/srv/bin/report_archiver.py'

# 2026.11.5 业务方定：报表只收 Word / Excel，不收图片、PDF、压缩包
ALLOWED_EXT = {'.doc', '.docx', '.xls', '.xlsx'}
MAX_SIZE = 40 * 1024 * 1024


def _ensure_tables():
    c = get_db()
    c.executescript('''
    CREATE TABLE IF NOT EXISTS report_uploads (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      report_code TEXT NOT NULL,
      period_key TEXT NOT NULL,
      username TEXT NOT NULL,
      display_name TEXT DEFAULT '',
      dept TEXT DEFAULT '',
      orig_name TEXT DEFAULT '',
      stored_name TEXT DEFAULT '',
      stored_path TEXT DEFAULT '',
      size INTEGER DEFAULT 0,
      status TEXT DEFAULT 'pending',
      archived_path TEXT DEFAULT '',
      err_msg TEXT DEFAULT '',
      created_at TEXT,
      archived_at TEXT DEFAULT ''
    );
    CREATE INDEX IF NOT EXISTS idx_ru_status ON report_uploads(status);
    CREATE INDEX IF NOT EXISTS idx_ru_code ON report_uploads(report_code, period_key);
    CREATE TABLE IF NOT EXISTS report_none (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      report_code TEXT NOT NULL,
      period_key TEXT NOT NULL,
      dept TEXT NOT NULL,
      username TEXT DEFAULT '',
      created_at TEXT,
      UNIQUE(report_code, period_key, dept)
    );
    CREATE TABLE IF NOT EXISTS report_open (
      report_code TEXT PRIMARY KEY,
      is_open INTEGER DEFAULT 1,
      updated_by TEXT DEFAULT '',
      updated_at TEXT DEFAULT ''
    );
    ''')
    c.commit()
    c.close()


try:
    _ensure_tables()
except Exception:
    pass


# ---------------------------------------------------------------- 工具
def _me():
    """当前登录账号 + 科室"""
    u = session.get('username')
    if not u:
        return None
    c = get_db()
    row = c.execute('SELECT username, display_name, dept FROM users WHERE username=?', (u,)).fetchone()
    c.close()
    if not row:
        return None
    dept = _clean_dept(row['dept'])
    return {'username': row['username'], 'name': row['display_name'] or row['username'], 'dept': dept}


def _can_open_reports():
    """开关上报、上传、删改：只有站长。报表中心的只读领导不在此列。"""
    return can_write_reports()


def _open_map(c):
    """管理员手动开关：report_code -> True/False；没设过的走默认规则"""
    try:
        return {r['report_code']: bool(r['is_open'])
                for r in c.execute("SELECT report_code, is_open FROM report_open").fetchall()}
    except Exception:
        app.logger.exception('Report availability settings could not be read')
        return {}


def _open_now(code, c=None):
    """该报表本期实际是否开放（手动开关优先，其次默认规则）"""
    own = c is None
    if own:
        c = get_db()
    try:
        om = _open_map(c)
    finally:
        if own:
            c.close()
    return om.get(code, is_open(code))


def _safe_name(name):
    """保留中文，只去掉路径分隔符与危险字符"""
    n = os.path.basename(str(name or '')).strip()
    n = re.sub(r'[\\/:*?"<>|\r\n\t]', '_', n)
    n = n.lstrip('.')
    return n[:120] or 'file'


def _load_index():
    try:
        with open(INDEX_PATH, encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        return {'generated_at': None, 'reports': {}}
    except (OSError, ValueError):
        app.logger.exception('Report archive index could not be read')
        return {'generated_at': None, 'reports': {}}


def _my_reports(dept):
    """本科室要交的报表"""
    out = []
    for code in ORDER:
        cfg = REPORTS[code]
        if cfg['depts'] is None or dept in cfg['depts']:
            out.append(code)
    return out


_DEPT_PAT = re.compile(r'(工程[一二三四五六]科|维修部|安全部|计划部|设备部|仓储部|材料科)')


def _guess_dept(name):
    """从文件名猜科室（业务方手工放进来的件没有 dept 字段）"""
    m = _DEPT_PAT.search(name or '')
    return m.group(1) if m else ''


def _norm_name(n):
    """文件名归一：去 H 前缀、去科室前缀、去 (1)/副本 后缀。
    用途：同一份文件在 report_uploads 和磁盘索引里名字不同，去重时按归一后的名字比。"""
    n = (n or '').strip()
    if n.startswith(H):
        n = n[len(H):]
    n = re.sub(r'^(?:工程)?[一二三四五六]科', '', n)
    n = re.sub(r'\s*\(\d{1,2}\)(\s*-\s*副本)?$', '', n)
    n = re.sub(r'\s*-\s*副本$', '', n)
    return n.strip()


def _period_state(dept, codes, admin=False, idx=None):
    """各报表当前周期的上报状态。admin=True 时统计全站各科室"""
    c = get_db()
    _om = _open_map(c)
    state = {}
    for code in codes:
        cfg = REPORTS[code]
        pk = period_key(cfg)
        if admin:
            rows = c.execute(
                "SELECT dept, orig_name, status, created_at FROM report_uploads "
                "WHERE report_code=? AND period_key=? AND status!='deleted' "
                "ORDER BY id DESC", (code, pk)).fetchall()
            nones = c.execute(
                "SELECT dept FROM report_none WHERE report_code=? AND period_key=?",
                (code, pk)).fetchall()
            depts_done = set()
            files = []
            _seen = {}

            def _add(fname, deptname, status, at, rel=''):
                """同一份文件可能同时躺在 DB 和磁盘索引里，按「科室 + 归一化文件名」去重。
                注意：不同科室交的同名表（比如六科都叫《在建、未验收…统计表》）不能互相吃。"""
                key = _norm_name(fname) or (fname or '').strip()
                _d = (deptname or '').strip()
                if key:
                    got = _seen.get(key)
                    if got is not None:
                        if _d and _d in got:
                            return          # 同科室、同文件：DB 与磁盘重复
                        if not _d and got:
                            return          # 没科室信息的，当作已有那份的副本
                        got.add(_d)
                    else:
                        _seen[key] = {_d}
                files.append({'name': fname, 'dept': _d,
                              'status': status, 'at': at, 'rel': rel})

            for r in rows:
                _d = r['dept'] or ''
                if _d:
                    depts_done.add(_d)
                _add(r['orig_name'], _d, r['status'], r['created_at'])
            for r in nones:
                if r['dept']:
                    depts_done.add(r['dept'])
            # 业务方在 NAS 上手工整理好的目录同样算「已报」
            # 2026.11.5 业务方：索引里的 depts 不可信（索引器曾把应交科室全塞进去），
            # 一律按每个文件自己的 dept / 文件名重新推
            disk = (idx or {}).get(code + '_disk') or {}
            disk_depts = set()
            if disk.get('period_key') == pk:
                # 2026.11.6 业务方定：先按科室分组套展示规则，再截断。
                # 否则一堆图片会把真正的文档挤出前 40 条。
                _gd = {}
                for f in (disk.get('files') or []):
                    _fd = f.get('dept') or _guess_dept(f.get('name'))
                    _gd.setdefault(_fd, []).append(f)
                _rows = []
                _pn = period_dirname(cfg, pk)
                for _fd, _fl in _gd.items():
                    for f in pick_display_files(code, _fd, _fl, _pn):
                        _rows.append((f, _fd))
                for f, _fd in _rows[:40]:
                    if _fd:
                        disk_depts.add(_fd)
                        depts_done.add(_fd)
                    _add(f.get('name', ''), _fd, 'filed', '', f.get('relf', ''))
            # 进度口径：有 summary_depts 就按它算（只统计要整合的那几个科），否则按 depts
            _scope = set(cfg.get('summary_depts') or cfg['depts'] or [])
            total = len(_scope)
            _done_in_scope = len(depts_done & _scope) if _scope else len(depts_done)
            state[code] = {
                'period_key': pk,
                'period_name': period_dirname(cfg, pk),
                'files': files,
                'count': len(files),
                'depts_done': _done_in_scope,
                'depts_total': total,
                'none': len(nones) > 0 and not rows,
                'disk_depts': sorted(disk_depts),
                # 2026.11.5 业务方：应交科室全部交齐才算「已填报」，任一科交了不算
                'done': (total > 0 and _done_in_scope >= total)
                        or (total == 0 and len(depts_done) > 0),
                'open': _om.get(code, is_open(code)),
            }
            continue
        # 2026.11.4 业务方：各科交上来的件，本院内大家都能看（模板本来就带 {{ f.dept }} 前缀）
        rows = c.execute(
            "SELECT dept, orig_name, status, created_at FROM report_uploads "
            "WHERE report_code=? AND period_key=? AND status!='deleted' "
            "ORDER BY id DESC", (code, pk)).fetchall()
        none_row = c.execute(
            "SELECT created_at FROM report_none WHERE report_code=? AND period_key=? AND dept=?",
            (code, pk, dept)).fetchone()
        _up = [{'name': r['orig_name'], 'dept': r['dept'] or '',
                'status': r['status'], 'at': r['created_at']} for r in rows]
        _disk = (idx or {}).get(code + '_disk') or {}
        _disk_files = []
        if _disk.get('period_key') == pk:
            _gd = {}
            for f in (_disk.get('files') or []):
                _dd = f.get('dept') or _guess_dept(f.get('name'))
                _gd.setdefault(_dd, []).append(f)
            _pn = period_dirname(cfg, pk)
            for _dd, _fl in _gd.items():
                for f in pick_display_files(code, _dd, _fl, _pn):
                    _disk_files.append({'name': f.get('name', ''),
                                        'dept': _dd,
                                        'status': 'filed', 'at': '', 'rel': f.get('relf', '')})
        _all = _up + _disk_files
        # 2026.11.4 业务方定：本科室只看本科室交的件，看不见别的科；科室之间靠 depts 卡片权限隔离
        _mine = [f for f in _all if dept and f.get('dept') == dept]
        state[code] = {
            'period_key': pk,
            'period_name': period_dirname(cfg, pk),
            'files': _mine,
            'count': len(_mine),
            'none': bool(none_row),
            'done': len(_mine) > 0 or bool(none_row),
            'open': _om.get(code, is_open(code)),
        }
    c.close()
    return state


# ---------------------------------------------------------------- 页面
@app.route('/reports')
def reports_home():
    me = _me()
    if not me:
        return redirect(url_for('login'))
    admin = can_manage_reports()
    can_write = _can_open_reports()
    codes = ORDER if admin else _my_reports(me['dept'])
    _idx_all = _load_index()
    idx = _idx_all.get('reports', {})
    state = _period_state(me['dept'], codes, admin=admin, idx=idx)

    cards = []
    for code in codes:
        cfg = REPORTS[code]
        st = state[code]
        opened = st.get('open', True)
        cards.append({
            'code': code,
            'name': cfg['name'],
            'short': cfg['short'],
            'deadline': cfg['deadline'],
            'period_name': st['period_name'],
            'count': st['count'],
            'done': st['done'],
            'none': st['none'],
            'files': st['files'],
            'depts_done': st.get('depts_done', 0),
            'depts_total': st.get('depts_total', 0),
            'archived': sum(len(pp.get('files') or []) for pp in (idx.get(code + '_periods') or [])),
            'allow_none': cfg.get('allow_none', False),
            'open': opened,
            'open_hint': open_hint(code),
            'toggle': code in TOGGLEABLE and can_write,
        })
    now = datetime.now()
    _today = now.date()
    for c in cards:
        d = due_at(c['code'], now)
        c['due'] = d.strftime('%m.%d') if d else ''
        c['_d'] = d
        if d:
            _dl = (d.date() - _today).days
            c['days_left'] = _dl
            if _dl < 0:
                c['urgency'] = 'over'
            elif _dl == 0:
                c['urgency'] = 'today'
            elif _dl <= 3:
                c['urgency'] = 'soon'
            elif _dl <= 7:
                c['urgency'] = 'near'
            else:
                c['urgency'] = 'normal'
        else:
            c['days_left'] = None
            c['urgency'] = 'normal'
    far = datetime(2099, 1, 1)
    todo = [c for c in cards if not c['done'] and c.get('open', True)]
    todo.sort(key=lambda c: (c['_d'] is None, c['_d'] or far))
    locked = [c for c in cards if not c['done'] and not c.get('open', True)]
    locked.sort(key=lambda c: (c['_d'] is None, c['_d'] or far))
    done = [c for c in cards if c['done']]
    done.sort(key=lambda c: (c['_d'] is None, c['_d'] or far))
    tl = timeline_nodes([c['code'] for c in cards], now)
    months = '%d月' % now.month
    _office = admin or me['dept'] == '综合部'
    _online = online_cards(me, admin, _office, now.strftime('%Y-%m'))
    _resp = make_response(render_template('reports_home.html', me=me, todo=todo, done=done,
                           locked=locked, is_admin=admin, is_office=_office, tl=tl, tl_month=months,
                           today_d=now.day, online=_online,
                           today_key=now.strftime('%Y-%m-%d')))
    _resp.headers['Cache-Control'] = 'private, max-age=90'
    return _resp


@app.route('/reports/<code>')
def report_detail(code):
    me = _me()
    if not me:
        return redirect(url_for('login'))
    cfg = REPORTS.get(code)
    if not cfg:
        abort(404)
    admin = can_manage_reports()
    if not admin and cfg['depts'] is not None and me['dept'] not in cfg['depts']:
        abort(403)

    st = _period_state(me['dept'], [code])[code]
    idx = _load_index().get('reports', {})
    short = dept_short(me['dept'])

    def _mine(f):
        """这条文件是不是本人（本科室）的；管理员一律放行"""
        if admin:
            return True
        d = f.get('dept') or ''
        if d:
            return d == me['dept']
        nm = f.get('name') or ''
        keys = [me['dept'], (me['dept'] or '').replace('工程', '')]
        if short and short != me['dept']:
            keys.append(short + '科')
        return any(k and k in nm for k in keys)

    # 往期：全部周期，按时间倒序分组
    # 2026.11.6 业务方定：每期先按科室分组过一遍展示规则（只认文档、改写版优先、
    # 一科一期一份；计划部/安监全留），再拼成一期。
    groups = []
    for p in (idx.get(code + '_periods') or []):
        _mine_fs = [f for f in (p.get('files') or []) if _mine(f)]
        _gd = {}
        for f in _mine_fs:
            _gd.setdefault(f.get('dept') or '', []).append(f)
        fs = []
        for _d, _fl in _gd.items():
            fs.extend(pick_display_files(code, _d, _fl, p.get('name') or ''))
        if fs:
            groups.append({'name': p.get('name') or p.get('dir') or '',
                           'n': len(fs), 'files': fs})

    disk = idx.get(code + '_disk') or {}

    # 管理员：本期各科室交上来的东西，能点开下载
    # 科室：本期本科室交的东西 —— 2026.11.5 业务方定，本科室也要能看见自己刚传的
    current = []
    cur_names = set()
    if admin:
        c = get_db()
        rows = c.execute(
            "SELECT id, dept, orig_name, status, created_at FROM report_uploads "
            "WHERE report_code=? AND period_key=? AND status!='deleted' "
            "ORDER BY dept, id DESC", (code, st['period_key'])).fetchall()
        c.close()
        for r in rows:
            if r['status'] == 'archived':
                continue        # 已归档的都归到下面按月分组的列表里，不在这儿重复
            current.append({'id': r['id'], 'dept': r['dept'] or '', 'name': r['orig_name'] or '',
                            'status': r['status'], 'at': (r['created_at'] or '')[5:16],
                            'rel': ''})
        dept_order = {d: i for i, d in enumerate(cfg['depts'] or [])}
        current.sort(key=lambda x: (dept_order.get(x['dept'], 999), x['name']))
        cur_names = set(_norm_name(x['name']) for x in current)
    else:
        # 科室视图：只取本科室的，已归档的也留着（不然传完归档完就看不见了）
        c = get_db()
        rows = c.execute(
            "SELECT id, dept, orig_name, status, created_at FROM report_uploads "
            "WHERE report_code=? AND period_key=? AND status!='deleted' AND dept=? "
            "ORDER BY id DESC", (code, st['period_key'], me['dept'])).fetchall()
        c.close()
        for r in rows:
            current.append({'id': r['id'], 'dept': r['dept'] or '', 'name': r['orig_name'] or '',
                            'status': r['status'], 'at': (r['created_at'] or '')[5:16],
                            'rel': ''})
        cur_names = set(_norm_name(x['name']) for x in current)

    # 本期已经列过的，往期里不再重复
    if cur_names:
        for g in groups:
            g['files'] = [f for f in g['files'] if _norm_name(f.get('name')) not in cur_names]
            g['n'] = len(g['files'])
        groups = [g for g in groups if g['files']]

    samples = idx.get(code + '_samples', [])
    _resp = make_response(render_template('report_detail.html', me=me, cfg=cfg, code=code,
                           st=st, groups=groups, samples=samples,
                           current=current, is_admin=admin,
                           can_upload=(not is_readonly_leader()),
                           open_hint=open_hint(code),
                           now_m='%d月' % datetime.now().month))
    _resp.headers['Cache-Control'] = 'private, max-age=90'
    return _resp


# ---------------------------------------------------------------- 接口
@app.route('/api/reports/open', methods=['POST'])
def reports_set_open():
    """管理员手动开关某张表本期的上报入口（2026.11.5 业务方定）"""
    me = _me()
    if not me:
        return jsonify({'ok': False, 'msg': '未登录'}), 401
    if not can_write_reports():
        return jsonify({'ok': False, 'msg': '无权限'}), 403
    j = request.get_json(silent=True) or {}
    code = (j.get('code') or request.form.get('code') or '').strip()
    if code not in REPORTS:
        return jsonify({'ok': False, 'msg': '未知报表'}), 400
    if code not in TOGGLEABLE:
        return jsonify({'ok': False, 'msg': '这张表不支持手动开关'}), 400
    v = j.get('open', request.form.get('open'))
    if isinstance(v, str):
        v = v.lower() in ('1', 'true', 'yes', 'on')
    v = bool(v)
    if not _can_open_reports():
        return jsonify({'ok': False, 'msg': '无权开关上报'}), 403
    c = get_db()
    c.execute("INSERT OR REPLACE INTO report_open (report_code, is_open, updated_by, updated_at) "
              "VALUES (?,?,?,?)",
              (code, 1 if v else 0, me['username'],
               datetime.now().strftime('%Y-%m-%d %H:%M:%S')))
    c.commit()
    c.close()
    return jsonify({'ok': True, 'code': code, 'open': v,
                    'msg': ('已开放上报' if v else '已关闭上报')})


@app.route('/api/reports/upload', methods=['POST'])
def reports_upload():
    me = _me()
    if not me:
        return jsonify({'ok': False, 'msg': '未登录'}), 401
    code = (request.form.get('code') or '').strip()
    cfg = REPORTS.get(code)
    if not cfg:
        return jsonify({'ok': False, 'msg': '未知报表'}), 400
    if not me['dept']:
        return jsonify({'ok': False, 'msg': '账号未设科室，无法上报'}), 400
    if not _can_open_reports() and cfg['depts'] is not None and me['dept'] not in cfg['depts']:
        return jsonify({'ok': False, 'msg': '该表不由本科室上报'}), 403
    # 2026.11.5 业务方定：关掉就是真关，职工传不进来；管理员（他自己）仍可手动传
    if not _can_open_reports() and not _open_now(code):
        return jsonify({'ok': False, 'msg': '本期暂未开放上报，等综合部通知'}), 403

    fs = request.files.getlist('files')
    if not fs:
        return jsonify({'ok': False, 'msg': '没收到文件'}), 400

    pk = period_key(cfg)
    folder = os.path.join(INBOX, code, pk)
    c = get_db()

    def stored_name(ext):
        return '%s_%s_%s%s' % (me['username'], datetime.now().strftime('%H%M%S'),
                               secrets.token_hex(3), ext)

    def record(orig, stored, path, size):
        c.execute(
            "INSERT INTO report_uploads (report_code, period_key, username, display_name, dept, "
            "orig_name, stored_name, stored_path, size, status, created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?, 'pending', ?)",
            (code, pk, me['username'], me['name'], me['dept'], orig, stored, path, size,
             datetime.now().strftime('%Y-%m-%d %H:%M:%S')))

    def clear_none():
        c.execute("DELETE FROM report_none WHERE report_code=? AND period_key=? AND dept=?",
                  (code, pk, me['dept']))

    try:
        os.makedirs(folder, exist_ok=True)
        saved, failed = save_batch(fs, folder, ALLOWED_EXT, MAX_SIZE, _safe_name, stored_name,
                                   record, c, app.logger, after_success=clear_none)
    except (OSError, sqlite3.Error):
        app.logger.exception('Report upload could not be stored')
        return jsonify(ok=False, msg='文件暂未保存，请稍后重试'), 500
    finally:
        c.close()

    msg = upload_message('已收件 ', saved, failed)
    if not saved:
        return jsonify(ok=False, msg=msg, files=saved, failed=failed), 400

    _kick()
    return jsonify(ok=True, msg=msg, files=saved, failed=failed, period=pk, status='pending')


@app.route('/api/reports/none', methods=['POST'])
def reports_none():
    """本月无此项（如某科没有建筑垃圾）"""
    me = _me()
    if not me:
        return jsonify({'ok': False, 'msg': '未登录'}), 401
    j = request.get_json(silent=True) or {}
    code = (request.form.get('code') or j.get('code') or '').strip()
    cfg = REPORTS.get(code)
    if not cfg:
        return jsonify({'ok': False, 'msg': '未知报表'}), 400
    # 2026.11.5 业务方定：只有建筑垃圾运输统计可以标「本月无此项」，其余为必交表
    if not cfg.get('allow_none'):
        return jsonify({'ok': False, 'msg': '该表为必交表，没有"本月无此项"'}), 400
    if not me['dept']:
        return jsonify({'ok': False, 'msg': '账号未设科室'}), 400
    if not _can_open_reports() and cfg['depts'] is not None and me['dept'] not in cfg['depts']:
        return jsonify({'ok': False, 'msg': '该表不由本科室上报'}), 403
    if not _can_open_reports() and not _open_now(code):
        return jsonify({'ok': False, 'msg': '本期暂未开放，等综合部通知'}), 403
    pk = period_key(cfg)
    c = get_db()
    c.execute("INSERT OR REPLACE INTO report_none (report_code, period_key, dept, username, created_at) "
              "VALUES (?,?,?,?,?)",
              (code, pk, me['dept'], me['username'],
               datetime.now().strftime('%Y-%m-%d %H:%M:%S')))
    c.commit()
    c.close()
    return jsonify({'ok': True, 'msg': '已标记本科室本月无此项'})


@app.route('/api/reports/list')
def reports_list():
    me = _me()
    if not me:
        return jsonify({'ok': False, 'msg': '未登录'}), 401
    codes = _my_reports(me['dept'])
    state = _period_state(me['dept'], codes)
    if can_manage_reports():
        c = get_db()
        state['_all'] = [
            dict(code=k, period_key=v['period_key'], done=v['done'], count=v['count'],
                 none=v['none'])
            for k, v in state.items() if not k.startswith('_')
        ]
        c.close()
    return jsonify({'ok': True, 'dept': me['dept'], 'state': state})


@app.route('/api/reports/status')
def reports_status():
    """综合部看板：各科室各表现行周期交没交"""
    me = _me()
    if not me or not can_manage_reports():
        return jsonify({'ok': False, 'msg': '无权限'}), 403
    c = get_db()
    rows = c.execute(
        "SELECT report_code, period_key, dept, COUNT(*) n FROM report_uploads "
        "WHERE status!='deleted' GROUP BY report_code, period_key, dept").fetchall()
    nones = c.execute(
        "SELECT report_code, period_key, dept FROM report_none").fetchall()
    c.close()
    data = {}
    for r in rows:
        data.setdefault(r['report_code'], {}).setdefault(r['period_key'], {})[r['dept']] = {
            'n': r['n'], 'none': False}
    for r in nones:
        d = data.setdefault(r['report_code'], {}).setdefault(r['period_key'], {}).setdefault(
            r['dept'], {'n': 0, 'none': False})
        d['none'] = True
    return jsonify({'ok': True, 'data': data, 'order': ORDER})


@app.route('/api/reports/index')
def reports_index():
    me = _me()
    if not me:
        return jsonify({'ok': False, 'msg': '未登录'}), 401
    if not can_manage_reports():
        return jsonify({'ok': False, 'msg': '无权查看完整归档索引'}), 403
    return jsonify(_load_index())


@app.route('/reports/sample/<code>/<path:fname>')
def reports_sample(code, fname):
    me = _me()
    if not me:
        return redirect(url_for('login'))
    if code not in REPORTS:
        abort(404)
    d = os.path.join(BASE, 'uploads', 'reports', '_samples', code)
    p = os.path.join(d, _safe_name(fname))
    if not os.path.isfile(p):
        abort(404)
    return send_file(p, as_attachment=True, download_name=fname)


@app.route('/reports/dl/<code>')
def reports_download(code):
    """下载本科室往期归档文件（读镜像副本，小站无权访问工作文件夹）"""
    me = _me()
    if not me:
        return redirect(url_for('login'))
    if code not in REPORTS:
        abort(404)
    rel = request.args.get('rel', '')
    root = os.path.realpath(os.path.join(BASE, 'uploads', 'reports', '_archive', code))
    p = os.path.realpath(os.path.join(root, rel))
    if not p.startswith(root + os.sep) or not os.path.isfile(p):
        abort(404)
    # 非管理员只能下本科室的文件
    if not can_manage_reports():
        if not me['dept']:
            abort(403)
        name = os.path.basename(p)
        short = dept_short(me['dept'])
        head = os.path.relpath(p, root).split(os.sep)[0].replace('H', '')
        owner = _guess_dept(name)
        if owner and owner != me['dept']:
            abort(403)
        if not (owner == me['dept'] or me['dept'] in name or
                (short and short in name) or head in (short, short + '科', '各科')):
            abort(403)
    return send_file(p, as_attachment=True, download_name=os.path.basename(p))


@app.route('/reports/dlup/<int:uid>')
def reports_download_upload(uid):
    """按上报记录下载（综合部看各科室交上来的原件）"""
    me = _me()
    if not me:
        return redirect(url_for('login'))
    c = get_db()
    row = c.execute("SELECT * FROM report_uploads WHERE id=?", (uid,)).fetchone()
    c.close()
    if not row:
        abort(404)
    if not can_manage_reports() and row['username'] != me['username'] and row['dept'] != me['dept']:
        abort(403)
    for p in (row['stored_path'], row['archived_path']):
        if p and os.path.isfile(p):
            return send_file(p, as_attachment=True,
                             download_name=row['orig_name'] or os.path.basename(p))
    abort(404)


def _kick():
    """立刻触发一次归档（root 权限，由 sudoers 放行这一个脚本）"""
    try:
        import subprocess
        subprocess.Popen(['sudo', '-n', '/usr/bin/python3', ARCHIVER_PY],
                         stdout=subprocess.DEVNULL,
                         close_fds=True, start_new_session=True)
    except OSError:
        app.logger.exception('Could not start the report archiver')
