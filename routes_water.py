# -*- coding: utf-8 -*-
"""water模块路由 —— 由 app.py 蓝图化拆分生成（2026.8.14），勿手工编辑头部"""
import os, sys, json, time, re, threading, sqlite3, base64
from datetime import datetime, date, timedelta
from flask import request, session, redirect, url_for, jsonify, send_from_directory, abort, render_template
from werkzeug.utils import secure_filename
from PIL import Image, ImageDraw, ImageFont
from core import DEPT_ORDER, DEPT_RANK, _clean_dept, _water_dept, _water_period_range, app, conn, current_water_week, get_db, is_night_now, login, ADMINS

# ── 法定节假日停订日历 ─────────────────────────────────────────────────
# 大桶水自动订水时，若「当周周三」落在下列假期区间内，则整周跳过不订
# （2026.10.13 业务方定：2026-10-06 周二假期里照跑，给 10-07 假期建了 7 条假单）。
# 数据来源：国务院办公厅《关于2026年部分节假日安排的通知》国办发明电〔2025〕7号。
# ⚠️ 每年 11 月国务院发布次年安排后，把次年区间补进来（见技能 station-water-order）。
# ⚠️ 调休「上班日」（如 2026-09-20 周日、2026-10-10 周六）是工作日，不要写进来。
HOLIDAY_RANGES = [
    ('2026-01-01', '2026-01-03'),   # 元旦
    ('2026-02-15', '2026-02-23'),   # 春节
    ('2026-04-04', '2026-04-06'),   # 清明
    ('2026-05-01', '2026-05-05'),   # 劳动节
    ('2026-06-19', '2026-06-21'),   # 端午
    ('2026-09-25', '2026-09-27'),   # 中秋
    ('2026-10-01', '2026-10-07'),   # 国庆
    # ── 2027 年（国务院办公厅 国办发明电〔2026〕10号，2026-11-05 发布）──
    ('2027-01-01', '2027-01-03'),   # 元旦
    ('2027-02-05', '2027-02-13'),   # 春节（1/31、2/14 上班日不算假期）
    ('2027-04-03', '2027-04-05'),   # 清明
    ('2027-05-01', '2027-05-05'),   # 劳动节（5/8 上班日不算）
    ('2027-06-09', '2027-06-09'),   # 端午
    ('2027-09-15', '2027-09-15'),   # 中秋
    ('2027-10-01', '2027-10-07'),   # 国庆（9/26、10/9 上班日不算）
]


def _build_holidays(ranges):
    out = set()
    for a, b in ranges:
        d, e = date.fromisoformat(a), date.fromisoformat(b)
        while d <= e:
            out.add(d.isoformat())
            d += timedelta(days=1)
    return out


WATER_HOLIDAYS = _build_holidays(HOLIDAY_RANGES)

@app.route('/water')
def water():
    if not session.get('user_id'):
        return redirect(url_for('login'))
    username = session.get('username', '')
    is_admin = username in ADMINS
    # 支持 ?date=YYYY-MM-DD 查看历史周（周四起归档）
    ref = request.args.get('date', '')
    try:
        ref_date = date.fromisoformat(ref) if ref else None
    except Exception:
        ref_date = None
    wd = ref_date or current_water_week()
    is_current = (wd == current_water_week())
    conn = get_db()
    if is_current:
        # 当前周已归档则视为历史周（current_water_week已跳过归档周，这里兜底）
        r0 = conn.execute("SELECT COALESCE(MAX(archived),0) FROM water_orders WHERE water_date=?", (wd.isoformat(),)).fetchone()
        if r0 and r0[0]:
            is_current = False
    u = conn.execute("SELECT display_name, dept FROM users WHERE username=?", (username,)).fetchone()
    my_row = conn.execute("SELECT qty FROM water_orders WHERE username=? AND water_date=? "
                          "AND display_name NOT LIKE '%（代录）' ORDER BY id",
                          (username, wd.isoformat())).fetchone()
    auto_row = conn.execute("SELECT qty, enabled FROM water_auto WHERE username=?", (username,)).fetchone()
    my_name = u['display_name'] if u else username
    my_dept = _water_dept(_clean_dept(u['dept'] if u else ''))
    # 2026.9.23 业务方：职工也要能看见本科室本周合计（各科只看各科自己的）
    dept_total = 0
    if my_dept:
        _dt = conn.execute("SELECT COALESCE(SUM(qty),0) FROM water_orders WHERE water_date=? AND dept=?",
                           (wd.isoformat(), my_dept)).fetchone()
        dept_total = _dt[0] if _dt else 0
    my_enabled = (auto_row['enabled'] if auto_row else 0)
    # 科室一人制（2026.8.25业务方定：同科仅一人可开启定时，避免重复订水）
    auto_blocker = ''
    if not my_enabled and my_dept:
        other = conn.execute("SELECT display_name FROM water_auto WHERE dept=? AND enabled=1 AND username!=?",
                             (my_dept, username)).fetchone()
        if other:
            auto_blocker = other['display_name'] or '该科室同事'
    conn.close()
    return render_template('water.html', is_admin=is_admin, my_name=my_name, my_dept=my_dept,
                           my_qty=my_row['qty'] if my_row else 0,
                           auto_enabled=my_enabled,
                           auto_qty=(auto_row['qty'] if auto_row else 1),
                           auto_blocker=auto_blocker,
                           dept_total=dept_total,
                           week_date=wd.isoformat(), week_label=f"{wd.month}月{wd.day}日 周三",
                           current_week_date=current_water_week().isoformat(),
                           is_current=is_current, night=is_night_now())

@app.route('/api/water/order', methods=['POST'])
def water_order():
    """职工申领/修改本周大桶水数量（0=取消）"""
    if not session.get('user_id'):
        return jsonify({'ok': False, 'error': '未登录'}), 401
    username = session.get('username', '')
    try:
        qty = int(request.form.get('qty', 1) or 1)
    except Exception:
        qty = 1
    qty = max(0, min(qty, 50))  # 上限50桶（2026.8.4业务方定15桶；2026.9.10业务方改为50桶）
    wd = current_water_week().isoformat()
    conn = get_db()
    conn.execute('BEGIN IMMEDIATE')
    # 已归档周拒绝申领（2026.8.4）
    r0 = conn.execute("SELECT COALESCE(MAX(archived),0) FROM water_orders WHERE water_date=?", (wd,)).fetchone()
    if r0 and r0[0]:
        conn.close()
        return jsonify({'ok': False, 'error': '本周已归档，无法申领'}), 400
    u = conn.execute("SELECT display_name, dept FROM users WHERE username=?", (username,)).fetchone()
    my_name = u['display_name'] if u else username
    my_dept = _water_dept(_clean_dept(u['dept'] if u else ''))
    existing = conn.execute(
        "SELECT id FROM water_orders WHERE username=? AND water_date=? "
        "AND display_name NOT LIKE '%（代录）' ORDER BY id",
        (username, wd),
    ).fetchone()
    if qty == 0:
        conn.execute("INSERT OR IGNORE INTO water_cancellations (username, water_date) VALUES (?,?)",
                     (username, wd))
        if existing:
            conn.execute("DELETE FROM water_orders WHERE id=?", (existing['id'],))
    elif existing:
        conn.execute("UPDATE water_orders SET qty=?, display_name=?, dept=? WHERE id=?", (qty, my_name, my_dept, existing['id']))
    else:
        conn.execute("INSERT INTO water_orders (username, display_name, dept, qty, water_date) VALUES (?,?,?,?,?)",
                     (username, my_name, my_dept, qty, wd))
    if qty:
        conn.execute("DELETE FROM water_cancellations WHERE username=? AND water_date=?", (username, wd))
    # 2026.10.27：提交后前端要刷「本科室本周合计」。管理员调 summary 拿到的是全站 total，
    # 会显示成「本科室 25 桶」。这里直接回本科室真值。
    dept_total = 0
    if my_dept:
        _dt = conn.execute("SELECT COALESCE(SUM(qty),0) FROM water_orders WHERE water_date=? AND dept=?",
                           (wd, my_dept)).fetchone()
        dept_total = _dt[0] if _dt else 0
    conn.commit()
    conn.close()
    return jsonify({'ok': True, 'qty': qty, 'dept_total': dept_total})

@app.route('/api/water/summary', methods=['GET'])
def water_summary():
    """周期汇总：管理员看各科室桶数+领水人；支持?date=看历史周；职工只返回自己科室"""
    if not session.get('user_id'):
        return jsonify({'ok': False}), 401
    period = request.args.get('period', 'week')
    ref = request.args.get('date', '')
    try:
        ref_date = date.fromisoformat(ref) if ref else None
    except Exception:
        ref_date = None
    start, end, label = _water_period_range(period, ref_date)
    s, e = start.isoformat(), end.isoformat()
    is_admin = session.get('username') in ADMINS
    # 当前活动周期：未指定日期或日期=当前活动周期；归档周自动跳过
    is_current_week = period == 'week' and (not ref_date or ref_date == current_water_week())
    conn = get_db()
    # 当前周是否已归档
    archived = 0
    if is_current_week:
        r0 = conn.execute("SELECT COALESCE(MAX(archived),0) FROM water_orders WHERE water_date=?", (s,)).fetchone()
        archived = r0[0] if r0 else 0
        if archived:
            is_current_week = False
    where = ''
    if not is_admin:
        # 普通职工只显示自己科室（用于页面自检）
        u = conn.execute("SELECT dept FROM users WHERE username=?", (session.get('username'),)).fetchone()
        my_dept = _water_dept(_clean_dept(u['dept'] if u else ''))
        where = f" AND dept='{my_dept}'" if my_dept else ''
    if period != 'week':
        # 季度/半年/全年：矩阵结构（2026.8.12业务方需求：跟Excel一样，行=科室、列=领水日、横向滑动，每列合计、右下总计）
        det = conn.execute(f'''SELECT water_date, dept, SUM(qty) AS qty
            FROM water_orders WHERE water_date BETWEEN ? AND ?{where}
            GROUP BY water_date, dept ORDER BY water_date''', (s, e)).fetchall()
        conn.close()
        days = {}
        for r in det:
            days.setdefault(r['water_date'], {})[r['dept']] = r['qty']
        dates = sorted(days)
        all_depts = set()
        for d in dates:
            all_depts.update(days[d].keys())
        depts = [d for d in DEPT_ORDER if d in all_depts] + sorted(all_depts - set(DEPT_ORDER))
        grid = [[days[d].get(dp, '') for d in dates] for dp in depts]
        day_totals = [sum(days[d].values()) for d in dates]
        return jsonify({'ok': True, 'period': period, 'label': label,
                        'dates': dates, 'depts': depts, 'grid': grid,
                        'day_totals': day_totals, 'grand_total': sum(day_totals),
                        'is_admin': is_admin})
    rows = conn.execute(f'''SELECT dept, SUM(qty) AS qty,
        GROUP_CONCAT(display_name || '×' || qty, '、') AS users
        FROM water_orders WHERE water_date BETWEEN ? AND ?{where}
        GROUP BY dept''', (s, e)).fetchall()
    # 固定科室顺序（2026.8.11业务方定）：DEPT_ORDER为准；不在列表的排最后按桶数降序
    rows = sorted(rows, key=lambda r: (DEPT_RANK.get(r['dept'], 99), -r['qty']))
    pickers = {}
    if period == 'week':
        for r in conn.execute("SELECT dept, picker FROM water_orders WHERE water_date=? AND picker!=''", (s,)).fetchall():
            pickers[r['dept']] = r['picker']
    staff_map = {}
    if is_admin:
        for r in conn.execute("SELECT display_name, dept FROM users").fetchall():
            d = _water_dept(_clean_dept(r['dept']))
            if d:
                staff_map.setdefault(d, []).append(r['display_name'])
    # 2026.10.27：本科室合计（管理员也要——「本科室 X 桶」不能拿全站 total）
    my_dept_total = 0
    _u_me = conn.execute("SELECT dept FROM users WHERE username=?", (session.get('username'),)).fetchone()
    _md_me = _water_dept(_clean_dept(_u_me['dept'] if _u_me else ''))
    if _md_me:
        _r_me = conn.execute("SELECT COALESCE(SUM(qty),0) FROM water_orders WHERE water_date BETWEEN ? AND ? AND dept=?",
                             (s, e, _md_me)).fetchone()
        my_dept_total = _r_me[0] if _r_me else 0
    # 2026.12.01业务方：点了「不要」的科室，汇总表里也要出现并显示「不要」
    # （原先只进 missing_depts，管理员分不清"明确不要"和"还没报"）
    cancel_depts = set()
    if period == 'week':
        try:
            _cq = conn.execute(
                "SELECT DISTINCT u.dept AS dept FROM water_cancellations c "
                "JOIN users u ON u.username=c.username WHERE c.water_date=?", (s,)).fetchall()
        except Exception:
            _cq = []
        _sc = None if is_admin else _md_me
        for _r in _cq:
            _d = _water_dept(_clean_dept(_r['dept'] or ''))
            if _d and (_sc is None or _d == _sc):
                cancel_depts.add(_d)
    conn.close()
    # 2026.12.01业务方定（覆盖当日早先版本）：点了「不要」的科室，汇总表整行不显示，
    # 同时从未申领名单里剔除（见下方 missing_depts 的 `d not in cancel_depts`）——
    # 「不要」只留在职工自己申领卡片上，汇总表只管真实申领量。
    out = [{'dept': r['dept'], 'qty': r['qty'], 'users': r['users'] or '',
            'picker': pickers.get(r['dept'], ''), 'staff': staff_map.get(r['dept'], [])} for r in rows]
    # 未申领科室（2026.8.11业务方需求：管理员一眼看出哪个科室没领水，好针对性打电话催）
    missing_depts = []
    if is_admin:
        claimed = {r['dept'] for r in rows}
        missing_depts = [{'dept': d, 'staff_count': len(staff_map.get(d, []))}
                         for d in staff_map if d not in claimed and d in DEPT_ORDER
                         and d not in cancel_depts]
        # 2026.8.11业务方：按固定科室顺序排（原按人数降序）
        missing_depts.sort(key=lambda x: DEPT_RANK.get(x['dept'], 99))
    # 2026.12.01业务方：未申领框下方单列「不订水的科室」（本周点了不要的，跟没报的分开）
    cancel_list = []
    if is_admin:
        cancel_list = [{'dept': d, 'staff_count': len(staff_map.get(d, []))}
                       for d in cancel_depts if d in DEPT_ORDER]
        cancel_list.sort(key=lambda x: DEPT_RANK.get(x['dept'], 99))
    return jsonify({'ok': True, 'period': period, 'label': label,
                    'total': sum(r['qty'] for r in rows), 'my_dept_total': my_dept_total, 'rows': out,
                    'missing_depts': missing_depts, 'cancel_depts': cancel_list,
                    'is_current_week': is_current_week, 'archived': archived,
                    'is_admin': is_admin})

@app.route('/api/water/archive', methods=['POST'])
def water_archive():
    """管理员归档当前周期：业务方认为领水结束点归档，锁定职工申领、页面切到新周期（2026.8.4）"""
    if not session.get('user_id') or session.get('username') not in ADMINS:
        return jsonify({'ok': False, 'error': '无权限'}), 403
    wd = current_water_week().isoformat()
    conn = get_db()
    n = conn.execute("UPDATE water_orders SET archived=1 WHERE water_date=? AND archived=0", (wd,)).rowcount
    conn.commit()
    conn.close()
    return jsonify({'ok': True, 'updated': n, 'msg': '本周已归档，数据锁定只读' if n else '本周无记录或已归档'})

@app.route('/api/water/adjust', methods=['POST'])
def water_adjust():
    """管理员修改某科室申领总量：按比例分摊；支持?date指定周（归档后仍可改，2026.8.4业务方：防意外）"""
    if not session.get('user_id') or session.get('username') not in ADMINS:
        return jsonify({'ok': False, 'error': '无权限'}), 403
    data = request.get_json(silent=True) or {}
    dept = (data.get('dept') or '').strip()
    try:
        new_qty = int(data.get('qty', 0) or 0)
    except Exception:
        new_qty = 0
    if not dept or new_qty < 0 or new_qty > 50:
        return jsonify({'ok': False, 'error': '参数错误（上限50桶）'}), 400
    ref = (data.get('date') or '').strip()
    try:
        wd = date.fromisoformat(ref).isoformat() if ref else current_water_week().isoformat()
    except Exception:
        wd = current_water_week().isoformat()
    conn = get_db()
    conn.execute('BEGIN IMMEDIATE')
    rows = conn.execute("SELECT id, qty FROM water_orders WHERE water_date=? AND dept=?", (wd, dept)).fetchall()
    if not rows:
        if new_qty == 0:
            conn.close()
            return jsonify({'ok': False, 'error': '该科室本周无申领记录'}), 400
        # 管理员代录（2026.8.11业务方需求：打电话确认已领但没提交的科室，直接录上页面立即变已领）
        archived = conn.execute("SELECT COALESCE(MAX(archived),0) FROM water_orders WHERE water_date=?", (wd,)).fetchone()[0]
        conn.execute("INSERT INTO water_orders (username, display_name, dept, qty, water_date, archived) VALUES (?,?,?,?,?,?)",
                     (session.get('username'), dept + '（代录）', dept, new_qty, wd, archived))
        conn.commit()
        conn.close()
        return jsonify({'ok': True, 'msg': f'已代录：{dept} 申领 {new_qty} 桶'})
    old_total = sum(r['qty'] for r in rows)
    if new_qty == 0:
        # 清零=删除该科室本周记录
        conn.execute("INSERT OR IGNORE INTO water_cancellations (username, water_date) "
                     "SELECT username, water_date FROM water_orders WHERE water_date=? AND dept=? "
                     "AND display_name NOT LIKE '%（代录）'", (wd, dept))
        conn.execute("DELETE FROM water_orders WHERE water_date=? AND dept=?", (wd, dept))
        conn.commit()
        conn.close()
        return jsonify({'ok': True, 'msg': '已清零'})
    # 按比例分配（最大余数法保证总数精确）
    alloc = ([max(0, int(r['qty'] * new_qty / old_total)) for r in rows]
             if old_total > 0 else [new_qty] + [0] * (len(rows) - 1))
    diff = new_qty - sum(alloc)
    if diff != 0:
        fracs = sorted(range(len(rows)), key=lambda i: -(rows[i]['qty'] * new_qty / old_total - alloc[i]))
        for i in range(abs(diff)):
            alloc[fracs[i % len(fracs)]] += (1 if diff > 0 else -1)
    for r, q in zip(rows, alloc):
        conn.execute("UPDATE water_orders SET qty=? WHERE id=?", (max(0, q), r['id']))
    conn.commit()
    conn.close()
    return jsonify({'ok': True, 'msg': f'已修改：{dept} 由 {old_total} 桶改为 {new_qty} 桶'})

@app.route('/api/water/picker', methods=['POST'])
def water_picker():
    """管理员设置某科室领水人（支持date指定周；归档周也可改，2026.8.4业务方：防意外）"""
    if not session.get('user_id') or session.get('username') not in ADMINS:
        return jsonify({'ok': False, 'error': '无权限'}), 403
    data = request.get_json(silent=True) or {}
    dept = (data.get('dept') or '').strip()
    picker = (data.get('picker') or '').strip()
    if not dept:
        return jsonify({'ok': False, 'error': '参数错误'}), 400
    ref = (data.get('date') or '').strip()
    try:
        wd = date.fromisoformat(ref).isoformat() if ref else current_water_week().isoformat()
    except Exception:
        wd = current_water_week().isoformat()
    conn = get_db()
    conn.execute("UPDATE water_orders SET picker=? WHERE water_date=? AND dept=?", (picker, wd, dept))
    conn.commit()
    conn.close()
    return jsonify({'ok': True})

@app.route('/api/water/export')
def water_export():
    """导出Excel(.xlsx)：本周=科室/申领桶数/申领人/领水人；周期=科室×周矩阵+单科合计
    ?date= 指定历史周/历史周期，?period= week/quarter/half/year
    版式（2026.10.20 业务方定稿）：宋体、细边框、行高18.75、矩阵末尾加单科合计列"""
    if not session.get('user_id') or session.get('username') not in ADMINS:
        return redirect(url_for('login'))
    period = request.args.get('period', 'week')
    ref = request.args.get('date', '')
    try:
        ref_date = date.fromisoformat(ref) if ref else None
    except Exception:
        ref_date = None
    start, end, label = _water_period_range(period, ref_date)
    s, e = start.isoformat(), end.isoformat()
    conn = get_db()
    import io as _io
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter

    FONT_NAME = '宋体'
    _thin = Side(style='thin')
    BORDER = Border(left=_thin, right=_thin, top=_thin, bottom=_thin)
    CENTER = Alignment(horizontal='center', vertical='center')
    HEAD_FILL = 'FF0284C7'

    def put(cell, value, size=14, bold=False, white=False, fill=None):
        cell.value = value
        cell.font = Font(name=FONT_NAME, size=size, bold=bold,
                         color='FFFFFFFF' if white else None)
        cell.alignment = CENTER
        cell.border = BORDER
        if fill:
            cell.fill = PatternFill('solid', fgColor=fill)

    wb = Workbook()
    ws = wb.active
    ws.title = '大桶水'

    if period == 'week':
        # 所见即所得：科室|申领桶数|申领人|领水人 + 合计行（领水/未领）
        headers = ['科室', '申领桶数', '申领人', '领水人']
        rows = conn.execute('''SELECT dept, SUM(qty) AS qty,
            GROUP_CONCAT(display_name || '×' || qty, '、') AS users,
            MAX(picker) AS picker FROM water_orders WHERE water_date=? GROUP BY dept''', (s,)).fetchall()
        rows = sorted(rows, key=lambda r: (DEPT_RANK.get(r['dept'], 99), -r['qty']))
        total_qty = sum(r['qty'] for r in rows)
        picked = sum(r['qty'] for r in rows if r['picker'])
        body = [[r['dept'], r['qty'], r['users'] or '', r['picker'] or ''] for r in rows]
        body.append(['合计', total_qty, f'领水{picked}桶', f'未领{total_qty - picked}桶'])
        ncol = len(headers)
        for ci, h in enumerate(headers, 1):
            put(ws.cell(row=2, column=ci), h, bold=True, white=True, fill=HEAD_FILL)
        for ri, row in enumerate(body, 3):
            is_total = (ri == 2 + len(body))
            for ci, v in enumerate(row, 1):
                put(ws.cell(row=ri, column=ci), v, bold=is_total)
        last_row = 2 + len(body)
        ws.column_dimensions['A'].width = 13.875
        ws.column_dimensions['B'].width = 9.5
        ws.column_dimensions['C'].width = 34
        ws.column_dimensions['D'].width = 16.5
    else:
        # 矩阵：行=科室、列=领水日、末列=单科合计、每列合计、右下总计
        det = conn.execute('''SELECT water_date, dept, SUM(qty) AS qty FROM water_orders
            WHERE water_date BETWEEN ? AND ? GROUP BY water_date, dept ORDER BY water_date''', (s, e)).fetchall()
        days = {}
        for r in det:
            days.setdefault(r['water_date'], {})[r['dept']] = r['qty']
        dates = sorted(days)
        all_depts = set()
        for d in dates:
            all_depts.update(days[d].keys())
        depts = [d for d in DEPT_ORDER if d in all_depts] + sorted(all_depts - set(DEPT_ORDER))
        sum_title = {'quarter': '季度单科合计', 'half': '半年单科合计', 'year': '全年单科合计'}.get(period, '单科合计')
        headers = ['科室'] + [f'{int(d[5:7])}.{int(d[8:10])}' for d in dates] + [sum_title]
        ncol = len(headers)
        last_col = get_column_letter(ncol - 1)
        for ci, h in enumerate(headers, 1):
            # 表头：末列「单科合计」按定稿留白底、不加粗（业务方原表如此）
            if ci == ncol:
                cell = ws.cell(row=2, column=ci)
                cell.value = h
                cell.font = Font(name=FONT_NAME, size=14, bold=False)
                cell.alignment = CENTER
                cell.border = BORDER
            else:
                put(ws.cell(row=2, column=ci), h, bold=True, white=True, fill=HEAD_FILL)
        ri = 3
        for dp in depts:
            put(ws.cell(row=ri, column=1), dp)
            for ci, d in enumerate(dates, 2):
                put(ws.cell(row=ri, column=ci), days[d].get(dp))
            put(ws.cell(row=ri, column=ncol), f'=SUM(B{ri}:{last_col}{ri})')
            ri += 1
        # 合计行（末列留空，与定稿一致）
        put(ws.cell(row=ri, column=1), '合计', bold=True)
        for ci, d in enumerate(dates, 2):
            put(ws.cell(row=ri, column=ci), sum(days[d].values()), bold=True)
        put(ws.cell(row=ri, column=ncol), None)
        ri += 1
        # 总计行：A=总计、B=总桶数，B:P 合并
        grand = sum(sum(days[d].values()) for d in dates)
        put(ws.cell(row=ri, column=1), '总计', bold=True)
        put(ws.cell(row=ri, column=2), grand, bold=True)
        for ci in range(3, ncol + 1):
            ws.cell(row=ri, column=ci).border = BORDER
        ws.merge_cells(start_row=ri, start_column=2, end_row=ri, end_column=ncol)
        last_row = ri
        ws.column_dimensions['A'].width = 13.875
        for ci in range(2, ncol):
            ws.column_dimensions[get_column_letter(ci)].width = 7.125
        ws.column_dimensions[get_column_letter(ncol)].width = 16.5

    # 标题（合并到末列）
    ws.merge_cells(f'A1:{get_column_letter(ncol)}1')
    tcell = ws['A1']
    tcell.value = f'大桶水申领 - {label}'
    tcell.font = Font(name=FONT_NAME, size=18, bold=True)
    tcell.alignment = CENTER
    # 行高：标题26、其余18.75
    for r in range(1, last_row + 1):
        ws.row_dimensions[r].height = 26 if r == 1 else 18.75
    # 横版打印、内容铺满页宽
    ws.page_setup.orientation = 'landscape'
    ws.sheet_properties.pageSetUpPr.fitToPage = True

    buf = _io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    conn.close()
    from flask import Response
    return Response(buf.getvalue(),
                    mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                    headers={'Content-Disposition': f'attachment; filename=water_{period}_{start}.xlsx'})

@app.route('/api/water/auto', methods=['POST'])
def water_auto_set():
    """职工设置定时订大桶水：enabled=0/1关闭/开启，qty为数量。开启后每周二早8点自动订当周水。"""
    if not session.get('user_id'):
        return jsonify({'ok': False, 'error': '未登录'}), 401
    username = session.get('username', '')
    data = request.get_json(silent=True) or {}
    enabled = 1 if data.get('enabled') else 0
    try:
        qty = int(data.get('qty', 1) or 1)
    except Exception:
        qty = 1
    qty = max(1, min(qty, 50))
    conn = get_db()
    u = conn.execute("SELECT display_name, dept FROM users WHERE username=?", (username,)).fetchone()
    my_name = u['display_name'] if u else username
    my_dept = _water_dept(_clean_dept(u['dept'] if u else ''))
    # 科室一人制（2026.8.25业务方定：同科仅一人可开启定时，避免重复订水）
    if enabled:
        other = conn.execute("SELECT display_name FROM water_auto WHERE dept=? AND enabled=1 AND username!=?",
                             (my_dept, username)).fetchone()
        if other:
            blocker = other['display_name'] or '该科室同事'
            conn.close()
            return jsonify({'ok': False, 'error': f'本科室已有同事「{blocker}」开启定时订水，为避免重复订水，每个科室仅限一人开启。'}), 400
    conn.execute('''INSERT INTO water_auto (username, display_name, dept, qty, enabled, updated_at)
        VALUES (?,?,?,?,?,datetime('now','localtime'))
        ON CONFLICT(username) DO UPDATE SET qty=excluded.qty, enabled=excluded.enabled,
        display_name=excluded.display_name, dept=excluded.dept,
        updated_at=datetime('now','localtime')''',
        (username, my_name, my_dept, qty, enabled))
    conn.commit()
    conn.close()
    return jsonify({'ok': True, 'enabled': enabled, 'qty': qty})


def _water_auto_order_once():
    """周二08:00自动订当周水：为每个开启定时且当周还没手动订过的人，按设定数量建当周水单。
    last_auto 记录本次自动执行日期（YYYY-MM-DD），防止一天内重复触发。
    当周周三若落在法定节假日（WATER_HOLIDAYS）内则整周跳过——放假没人喝水，别白订。"""
    wd = current_water_week().isoformat()
    if wd in WATER_HOLIDAYS:
        return 0
    conn = get_db()
    try:
        conn.execute('BEGIN IMMEDIATE')
        if conn.execute("SELECT 1 FROM water_orders WHERE water_date=? AND archived=1", (wd,)).fetchone():
            return 0
        today = datetime.now().strftime('%Y-%m-%d')
        rows = conn.execute("""
            SELECT a.username, a.display_name, a.dept, a.qty FROM water_auto a
            JOIN users u ON u.username=a.username
            WHERE a.enabled=1 AND a.username<>'' AND COALESCE(a.last_auto,'')<>?
            AND NOT EXISTS (SELECT 1 FROM water_cancellations c WHERE c.username=a.username AND c.water_date=?)
            AND NOT EXISTS (
                SELECT 1 FROM water_orders o WHERE o.username=a.username AND o.water_date=?
                AND o.display_name NOT LIKE '%（代录）'
            )
        """, (today, wd, wd)).fetchall()
        for r in rows:
            conn.execute('''INSERT INTO water_orders (username, display_name, dept, qty, water_date, archived)
                VALUES (?,?,?,?,?,0)''',
                (r['username'], r['display_name'] or '', r['dept'] or '', r['qty'], wd))
            conn.execute("UPDATE water_auto SET last_auto=?, updated_at=datetime('now','localtime') WHERE username=?",
                         (today, r['username']))
        conn.commit()
        return len(rows)
    finally:
        conn.close()


def water_auto_loop():
    """定时订水守护线程：每分钟检查一次，仅在北京时间周二 08:00-08:59 执行一次自动订水（每次调用幂等，不会重复/覆盖）。"""
    import time as _t
    while True:
        try:
            now = datetime.now()
            # 北京时间=UTC+8；系统 date 可能是UTC，这里用 datetime.now()（取容器本地，容器时区已设Asia/Shanghai业务层）
            weekday = now.weekday()  # 0=周一, 1=周二
            hour = now.hour
            if weekday == 1 and hour == 8:  # 周二早8点
                _water_auto_order_once()
        except Exception:
            pass
        _t.sleep(60)

