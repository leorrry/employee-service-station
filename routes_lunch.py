# -*- coding: utf-8 -*-
"""lunch模块路由 —— 由 app.py 蓝图化拆分生成（2026.8.14），勿手工编辑头部"""
import os, sys, json, time, re, threading, sqlite3, base64, io, glob, shutil
from datetime import datetime, date, timedelta
from flask import request, session, redirect, url_for, jsonify, send_from_directory, abort, render_template
from werkzeug.utils import secure_filename
from PIL import Image, ImageDraw, ImageFont
from core import _clean_dept, _daily_sign, _dish_period_range, _menu_dish_list, _menu_react_map, app, conn, count, get_db, is_night_now, login, perm_lunch, push_notify, push_notify_to, ADMINS

@app.route('/lunch', methods=['GET', 'POST'])
def lunch():
    if not session.get('user_id'):
        return redirect(url_for('login'))
    username = session.get('username', '')
    is_admin = username in perm_lunch()
    today = date.today().isoformat()
    conn = get_db()
    if request.method == 'POST':
        try:
            count = int(request.form.get('count', 1) or 1)
        except Exception:
            count = 1
        count = max(1, min(count, 30))
        remark = (request.form.get('remark', '') or '').strip()[:50]
        u = conn.execute("SELECT dept FROM users WHERE username=?", (username,)).fetchone()
        dept = _clean_dept(u['dept'] if u else '')
        existing = conn.execute("SELECT id FROM lunch_orders WHERE username=? AND date(created_at)=?", (username, today)).fetchone()
        if existing:
            _old = conn.execute("SELECT people_count FROM lunch_orders WHERE id=?", (existing['id'],)).fetchone()
            _cnt_changed = (not _old) or (_old['people_count'] != count)
            if _cnt_changed:
                # 2026.11.30：份数变了→原「已确认」作废、回到待确认；不再刷 created_at（否则列表按时间重排）
                conn.execute("UPDATE lunch_orders SET people_count=?, dept=?, remark=?, confirmed=0, confirmed_at=NULL WHERE id=?", (count, dept, remark, existing['id']))
            else:
                conn.execute("UPDATE lunch_orders SET people_count=?, dept=?, remark=? WHERE id=?", (count, dept, remark, existing['id']))
        else:
            conn.execute("INSERT INTO lunch_orders (username, dept, people_count, remark) VALUES (?,?,?,?)", (username, dept, count, remark))
            _dn = conn.execute("SELECT display_name FROM users WHERE username=?", (username,)).fetchone()
            push_notify('lunch', '🍚 订饭提醒', f"{_dn['display_name'] if _dn else username} 订了 {count} 份饭", '/lunch')
        conn.commit()
        my_row = conn.execute("SELECT id, people_count, remark, confirmed FROM lunch_orders WHERE username=? AND date(created_at)=?", (username, today)).fetchone()
        total = 0
        if is_admin:
            total = conn.execute("SELECT COALESCE(SUM(people_count),0) FROM lunch_orders WHERE date(created_at)=?", (today,)).fetchone()[0]
        conn.close()
        return jsonify({'ok': True, 'id': my_row['id'] if my_row else None, 'count': my_row['people_count'] if my_row else count, 'remark': my_row['remark'] if my_row else remark, 'total': total, 'confirmed': bool(my_row['confirmed']) if my_row else False})
    # GET：职工视图/管理员视图
    my_row = conn.execute("SELECT people_count, confirmed, confirmed_at FROM lunch_orders WHERE username=? AND date(created_at)=?", (username, today)).fetchone()
    my_count = my_row['people_count'] if my_row else 0
    my_confirmed = bool(my_row['confirmed']) if my_row else False
    # 2026.8.11修复：confirmed_at是完整时间戳('YYYY-MM-DD HH:MM:SS')，[:5]会截出'2026-'，改为取第12-16位=HH:MM
    my_confirmed_at = (my_row['confirmed_at'] or '')[11:16] if my_row and my_row['confirmed_at'] else ''
    rows = []
    total = 0
    if is_admin:
        rows = conn.execute("SELECT lo.id, lo.username, COALESCE(u.display_name, lo.username) AS display_name, lo.dept, lo.people_count, lo.remark, lo.confirmed, substr(lo.created_at, 12, 5) AS tm FROM lunch_orders lo LEFT JOIN users u ON lo.username=u.username WHERE date(lo.created_at)=? ORDER BY lo.created_at", (today,)).fetchall()
        rows = [dict(r, dept=_clean_dept(r['dept'])) for r in rows]  # 清洗科室名（去电话杂质）
        total = sum(r['people_count'] for r in rows)
    u = conn.execute("SELECT dept FROM users WHERE username=?", (username,)).fetchone()
    dept = _clean_dept(u['dept'] if u else '')
    un = conn.execute("SELECT display_name FROM users WHERE username=?", (username,)).fetchone()
    my_name = un['display_name'] if un else username
    conn.close()
    now_date = date.today().strftime('%m月%d日')
    return render_template('lunch.html', is_admin=is_admin, my_count=my_count, my_confirmed=my_confirmed, my_confirmed_at=my_confirmed_at, dept=dept, rows=rows, total=total, now_date=now_date, my_name=my_name, night=is_night_now())

# ===== 职工娱乐（2026.8.9新增）：游戏大厅+2048+成绩排名 =====
@app.route('/api/lunch_confirm', methods=['POST'])
def lunch_confirm():
    """管理员确认订饭：确认后职工收到回执（页面状态+定向推送；2026.8.4业务方需求）"""
    if not session.get('user_id'):
        return jsonify({'ok': False, 'error': '未登录'}), 401
    username = session.get('username', '')
    if username not in perm_lunch():
        return jsonify({'ok': False, 'error': '无权限'}), 403
    try:
        oid = int(request.form.get('id', 0) or 0)
    except Exception:
        oid = 0
    if oid <= 0:
        return jsonify({'ok': False, 'error': '参数错误'}), 400
    today = date.today().isoformat()
    conn = get_db()
    row = conn.execute("SELECT id, username, people_count FROM lunch_orders WHERE id=? AND date(created_at)=?", (oid, today)).fetchone()
    if not row:
        conn.close()
        return jsonify({'ok': False, 'error': '记录不存在或已过期'}), 400
    conn.execute("UPDATE lunch_orders SET confirmed=1, confirmed_at=datetime('now','localtime') WHERE id=?", (oid,))
    conn.commit()
    un = conn.execute("SELECT display_name FROM users WHERE username=?", (row['username'],)).fetchone()
    conn.close()
    name = un['display_name'] if un else row['username']
    # 定向推送确认回执给订饭职工
    push_notify_to(row['username'], 'lunch_confirm', '🍚 订饭已确认',
                   f'{name}，您的订饭（{row["people_count"]}人份）已确认，请按时就餐', '/lunch')
    return jsonify({'ok': True, 'name': name, 'username': row['username'], 'count': row['people_count']})

@app.route('/api/lunch_adjust', methods=['POST'])
def lunch_adjust():
    """订饭后微调：delta=+1加一份 / -1减一份（当天已订才可调）"""
    if not session.get('user_id'):
        return jsonify({'ok': False, 'error': '未登录'}), 401
    username = session.get('username', '')
    try:
        delta = int(request.form.get('delta', 0) or 0)
    except Exception:
        delta = 0
    if delta not in (1, -1):
        return jsonify({'ok': False, 'error': '参数错误'}), 400
    today = date.today().isoformat()
    conn = get_db()
    row = conn.execute("SELECT id, people_count FROM lunch_orders WHERE username=? AND date(created_at)=?", (username, today)).fetchone()
    if not row:
        conn.close()
        return jsonify({'ok': False, 'error': '今天还没订饭'}), 400
    new_count = max(1, min(30, row['people_count'] + delta))
    if new_count != row['people_count']:
        # 2026.11.30：份数变了→原「已确认」作废、回到待确认；不再刷 created_at（否则列表按时间重排）
        conn.execute("UPDATE lunch_orders SET people_count=?, confirmed=0, confirmed_at=NULL WHERE id=?", (new_count, row['id']))
        conn.commit()
    total = 0
    if username in perm_lunch():
        total = conn.execute("SELECT COALESCE(SUM(people_count),0) FROM lunch_orders WHERE date(created_at)=?", (today,)).fetchone()[0]
    _cf = conn.execute("SELECT confirmed FROM lunch_orders WHERE id=?", (row['id'],)).fetchone()
    conn.close()
    return jsonify({'ok': True, 'count': new_count, 'total': total, 'id': row['id'], 'confirmed': bool(_cf['confirmed']) if _cf else False})

@app.route('/api/lunch_cancel', methods=['POST'])
def lunch_cancel():
    """取消订饭：删除当天记录（当天已订才可取消）"""
    if not session.get('user_id'):
        return jsonify({'ok': False, 'error': '未登录'}), 401
    username = session.get('username', '')
    today = date.today().isoformat()
    conn = get_db()
    row = conn.execute("SELECT id FROM lunch_orders WHERE username=? AND date(created_at)=?", (username, today)).fetchone()
    if not row:
        conn.close()
        return jsonify({'ok': False, 'error': '今天还没订饭'}), 400
    conn.execute("DELETE FROM lunch_orders WHERE id=?", (row['id'],))
    conn.commit()
    total = 0
    if username in perm_lunch():
        total = conn.execute("SELECT COALESCE(SUM(people_count),0) FROM lunch_orders WHERE date(created_at)=?", (today,)).fetchone()[0]
    conn.close()
    return jsonify({'ok': True, 'total': total})

@app.route('/api/lunch_delete', methods=['POST'])
def lunch_delete():
    """管理员删除订饭记录（订错/重复订由管理员代删，仅当天记录可删）"""
    if not session.get('user_id'):
        return jsonify({'ok': False, 'error': '未登录'}), 401
    username = session.get('username', '')
    if username not in perm_lunch():
        return jsonify({'ok': False, 'error': '无权限'}), 403
    try:
        oid = int(request.form.get('id', 0) or 0)
    except Exception:
        oid = 0
    if oid <= 0:
        return jsonify({'ok': False, 'error': '参数错误'}), 400
    today = date.today().isoformat()
    conn = get_db()
    row = conn.execute("SELECT id FROM lunch_orders WHERE id=? AND date(created_at)=?", (oid, today)).fetchone()
    if not row:
        conn.close()
        return jsonify({'ok': False, 'error': '记录不存在或已过期'}), 400
    conn.execute("DELETE FROM lunch_orders WHERE id=?", (oid,))
    conn.commit()
    total = conn.execute("SELECT COALESCE(SUM(people_count),0) FROM lunch_orders WHERE date(created_at)=?", (today,)).fetchone()[0]
    conn.close()
    return jsonify({'ok': True, 'total': total})

@app.route('/api/lunch_data', methods=['GET'])
def lunch_data():
    """管理员无感刷新：今日订饭最新数据（JSON）"""
    if not session.get('user_id') or session.get('username') not in perm_lunch():
        return jsonify({'ok': False, 'error': '无权限'}), 403
    today = date.today().isoformat()
    conn = get_db()
    rows = conn.execute("SELECT lo.id, lo.username, COALESCE(u.display_name, lo.username) AS display_name, lo.dept, lo.people_count, lo.remark, lo.confirmed, substr(lo.created_at, 12, 5) AS tm FROM lunch_orders lo LEFT JOIN users u ON lo.username=u.username WHERE date(lo.created_at)=? ORDER BY lo.created_at", (today,)).fetchall()
    rows = [dict(r, dept=_clean_dept(r['dept'])) for r in rows]
    total = sum(r['people_count'] for r in rows)
    conn.close()
    return jsonify({'ok': True, 'total': total, 'rows': rows})

# ===== 订饭统计·饭点日历（2026.9.15业务方定：内嵌订饭页下方，一目了然；仅 admin 可见）=====
def _lunch_stats_data(ym):
    """按月聚合订饭：逐天明细 + 科室汇总；顺带返回有数据的月份列表（供左右切换）"""
    conn = get_db()
    months = [r[0] for r in conn.execute(
        "SELECT DISTINCT substr(created_at,1,7) AS ym FROM lunch_orders WHERE created_at IS NOT NULL ORDER BY ym").fetchall() if r[0]]
    rows = conn.execute(
        "SELECT lo.id, lo.username, COALESCE(u.display_name, lo.username) AS display_name, lo.dept, "
        "lo.people_count, lo.remark, lo.confirmed, date(lo.created_at) AS d, substr(lo.created_at,12,5) AS tm "
        "FROM lunch_orders lo LEFT JOIN users u ON lo.username=u.username "
        "WHERE substr(lo.created_at,1,7)=? ORDER BY lo.created_at", (ym,)).fetchall()
    conn.close()
    days, depts = {}, {}
    for r in rows:
        day = days.setdefault(r['d'], {'date': r['d'], 'total': 0, 'people': 0, 'orders': []})
        day['total'] += r['people_count']
        day['people'] += 1
        dept = _clean_dept(r['dept'])
        dt = depts.setdefault(dept, {'portions': 0, 'orders': 0})
        dt['portions'] += r['people_count']
        dt['orders'] += 1
        day['orders'].append({'u': r['username'], 'n': r['display_name'], 'dept': dept,
                              'c': r['people_count'], 't': r['tm'],
                              'r': r['remark'] or '', 'cf': r['confirmed'] or 0})
    if ym not in months:
        months = sorted(set(months + [ym]))
    return {
        'ym': ym,
        'mode': 'month',
        'months': months,
        'days': [days[k] for k in sorted(days)],
        'depts': [{'dept': k, 'portions': v['portions'], 'orders': v['orders']}
                  for k, v in sorted(depts.items(), key=lambda x: -x[1]['portions'])],
        'total': sum(v['total'] for v in days.values()),
        'orders': len(rows),
        'people': len(set(r['username'] for r in rows)),
        'days_count': len(days),
    }


def _lunch_stats_year(year):
    # 按年聚合订饭：12 个月汇总 + 全年逐天明细 + 科室汇总（年度视图/年度导出用）
    conn = get_db()
    years = [r[0] for r in conn.execute(
        'SELECT DISTINCT substr(created_at,1,4) AS y FROM lunch_orders WHERE created_at IS NOT NULL ORDER BY y').fetchall() if r[0]]
    rows = conn.execute(
        'SELECT lo.id, lo.username, COALESCE(u.display_name, lo.username) AS display_name, lo.dept, '
        'lo.people_count, lo.remark, lo.confirmed, date(lo.created_at) AS d, substr(lo.created_at,1,7) AS ym, substr(lo.created_at,12,5) AS tm '
        'FROM lunch_orders lo LEFT JOIN users u ON lo.username=u.username '
        'WHERE substr(lo.created_at,1,4)=? ORDER BY lo.created_at', (year,)).fetchall()
    conn.close()
    days, depts, mstat, users_set = {}, {}, {}, set()
    for r in rows:
        day = days.setdefault(r['d'], {'date': r['d'], 'total': 0, 'people': 0, 'orders': []})
        day['total'] += r['people_count']
        day['people'] += 1
        dept = _clean_dept(r['dept'])
        dt = depts.setdefault(dept, {'portions': 0, 'orders': 0})
        dt['portions'] += r['people_count']
        dt['orders'] += 1
        users_set.add(r['username'])
        m = mstat.setdefault(r['ym'], {'total': 0, 'orders': 0, 'days': set()})
        m['total'] += r['people_count']
        m['orders'] += 1
        m['days'].add(r['d'])
        day['orders'].append({'u': r['username'], 'n': r['display_name'], 'dept': dept,
                              'c': r['people_count'], 't': r['tm'],
                              'r': r['remark'] or '', 'cf': r['confirmed'] or 0})
    months_data = []
    for i in range(1, 13):
        k = '%s-%02d' % (year, i)
        v = mstat.get(k)
        months_data.append({'ym': k, 'mm': i, 'label': '%d月' % i,
                            'total': v['total'] if v else 0,
                            'orders': v['orders'] if v else 0,
                            'days': len(v['days']) if v else 0})
    daylist = [days[k] for k in sorted(days)]
    return {
        'ym': year,
        'mode': 'year',
        'years': years,
        'months': sorted(mstat.keys()),
        'months_data': months_data,
        'days': daylist,
        'depts': [{'dept': k, 'portions': v['portions'], 'orders': v['orders']}
                  for k, v in sorted(depts.items(), key=lambda x: -x[1]['portions'])],
        'total': sum(x['total'] for x in daylist),
        'orders': len(rows),
        'people': len(users_set),
        'days_count': len(daylist),
    }

@app.route('/api/lunch_stats')
def lunch_stats():
    """订饭统计（饭点日历数据源）：仅 admin"""
    if not session.get('user_id'):
        return jsonify({'ok': False, 'error': '未登录'}), 401
    if session.get('username') not in ADMINS:
        return jsonify({'ok': False, 'error': '无权限'}), 403
    ym = (request.args.get('ym') or '').strip()
    if re.match(r'^\d{4}$', ym):
        return jsonify(dict(ok=True, **_lunch_stats_year(ym)))
    if not re.match(r'^\d{4}-\d{2}$', ym):
        return jsonify({'ok': False, 'error': 'ym 参数须为 YYYY 或 YYYY-MM'}), 400
    return jsonify(dict(ok=True, **_lunch_stats_data(ym)))

@app.route('/api/lunch_stats_export')
def lunch_stats_export():
    """导出订饭统计 Excel（每日汇总 + 订饭明细 + 科室汇总），仅 admin"""
    if not session.get('user_id'):
        return redirect(url_for('login'))
    if session.get('username') not in ADMINS:
        return render_template('no_access.html'), 403
    ym = (request.args.get('ym') or '').strip()
    if re.match(r'^\d{4}$', ym):
        d = _lunch_stats_year(ym)
    elif re.match(r'^\d{4}-\d{2}$', ym):
        d = _lunch_stats_data(ym)
    else:
        return jsonify({'ok': False, 'error': 'ym 参数须为 YYYY 或 YYYY-MM'}), 400
    is_year = d.get('mode') == 'year'
    LABEL = ('%s 年' % ym) if is_year else ('%s年%s月' % (ym[:4], ym[5:7]))
    total = sum(x['total'] for x in d['days'])
    import io as _io
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter
    GREEN, LIGHT = '34C759', 'E8F9EE'
    thin = Border(*[Side(style='thin', color='D9D9D9')] * 4)
    wb = Workbook()
    WD = ['周一', '周二', '周三', '周四', '周五', '周六', '周日']

    def _head(ws, title, heads):
        ws.merge_cells('A1:%s1' % get_column_letter(len(heads)))
        ws['A1'] = title
        ws['A1'].font = Font(size=14, bold=True)
        ws['A1'].alignment = Alignment(horizontal='center', vertical='center')
        ws.row_dimensions[1].height = 26
        for ci, h in enumerate(heads, 1):
            c = ws.cell(row=2, column=ci, value=h)
            c.font = Font(bold=True, color='FFFFFF')
            c.fill = PatternFill('solid', fgColor=GREEN)
            c.alignment = Alignment(horizontal='center', vertical='center')
            c.border = thin
        return 3

    # --- 每月汇总（仅年度导出）---
    if is_year:
        wsm = wb.active
        wsm.title = '每月汇总'
        headsm = ['月份', '用饭日数', '订饭次数', '份数']
        rim = _head(wsm, '%s 订饭统计 — %d 个用饭日 / %d 单 / 合计 %d 份' % (LABEL, d['days_count'], d['orders'], total), headsm)
        for m in d['months_data']:
            for ci, v in enumerate([m['label'], m['days'], m['orders'], m['total']], 1):
                c = wsm.cell(row=rim, column=ci, value=v)
                c.border = thin
                c.alignment = Alignment(horizontal='center')
            rim += 1
        for ci, v in enumerate(['合计', d['days_count'], d['orders'], total], 1):
            c = wsm.cell(row=rim, column=ci, value=v)
            c.font = Font(bold=True)
            c.fill = PatternFill('solid', fgColor=LIGHT)
            c.alignment = Alignment(horizontal='center')
            c.border = thin
        for ci, w in enumerate([12, 12, 12, 10], 1):
            wsm.column_dimensions[get_column_letter(ci)].width = w
        ws = wb.create_sheet('每日汇总')
    else:
        ws = wb.active
    # --- 每日汇总 ---
    ws.title = '每日汇总'
    heads = ['日期', '星期', '订饭人数', '份数', '当天订饭（姓名/份数/备注）']
    ri = _head(ws, '%s 订饭统计 — %d 个用饭日 / 合计 %d 份' % (LABEL, len(d['days']), total), heads)
    for day in d['days']:
        wd = WD[date.fromisoformat(day['date']).weekday()]
        detail = '  '.join(['%s %d份%s' % (o['n'], o['c'], ('（%s）' % o['r']) if o['r'] else '') for o in day['orders']])
        for ci, v in enumerate([day['date'], wd, day['people'], day['total'], detail], 1):
            c = ws.cell(row=ri, column=ci, value=v)
            c.border = thin
            c.alignment = Alignment(horizontal='left' if ci == 5 else 'center', vertical='center', wrap_text=(ci == 5))
        ri += 1
    for ci, v in enumerate(['合计', '', sum(x['people'] for x in d['days']), total, ''], 1):
        c = ws.cell(row=ri, column=ci, value=v)
        c.font = Font(bold=True)
        c.fill = PatternFill('solid', fgColor=LIGHT)
        c.alignment = Alignment(horizontal='center')
        c.border = thin
    for ci, w in enumerate([13, 8, 11, 9, 62], 1):
        ws.column_dimensions[get_column_letter(ci)].width = w

    # --- 订饭明细 ---
    ws2 = wb.create_sheet('订饭明细')
    heads2 = ['日期', '星期', '时间', '姓名', '科室', '份数', '备注', '是否已确认']
    ri2 = _head(ws2, '%s 订饭明细（共 %d 单 / %d 份）' % (LABEL, sum(len(x['orders']) for x in d['days']), total), heads2)
    for day in d['days']:
        wd = WD[date.fromisoformat(day['date']).weekday()]
        for o in day['orders']:
            vals = [day['date'], wd, o['t'], o['n'], o['dept'], o['c'], o['r'], '已确认' if o['cf'] else '未确认']
            for ci, v in enumerate(vals, 1):
                c = ws2.cell(row=ri2, column=ci, value=v)
                c.border = thin
                c.alignment = Alignment(horizontal='left' if ci == 7 else 'center')
            ri2 += 1
    for ci, w in enumerate([13, 8, 8, 12, 12, 8, 26], 1):
        ws2.column_dimensions[get_column_letter(ci)].width = w

    # --- 科室汇总 ---
    ws3 = wb.create_sheet('科室汇总')
    heads3 = ['科室', '订饭次数', '份数', '份数占比(%)']
    ri3 = _head(ws3, '%s 科室订饭汇总' % LABEL, heads3)
    for e in d['depts']:
        vals = [e['dept'], e['orders'], e['portions'], round(e['portions'] * 100.0 / total, 1) if total else 0]
        for ci, v in enumerate(vals, 1):
            c = ws3.cell(row=ri3, column=ci, value=v)
            c.border = thin
            c.alignment = Alignment(horizontal='left' if ci == 1 else 'center')
        ri3 += 1
    for ci, v in enumerate(['合计', sum(e['orders'] for e in d['depts']), total, 100 if total else 0], 1):
        c = ws3.cell(row=ri3, column=ci, value=v)
        c.font = Font(bold=True)
        c.fill = PatternFill('solid', fgColor=LIGHT)
        c.alignment = Alignment(horizontal='center')
        c.border = thin
    for ci, w in enumerate([16, 12, 10, 14], 1):
        ws3.column_dimensions[get_column_letter(ci)].width = w

    buf = _io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    from flask import Response
    return Response(buf.getvalue(),
                    mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                    headers={'Content-Disposition': 'attachment; filename=lunch_stats_%s.xlsx' % ym})

@app.route('/api/dish/react', methods=['POST'])
def dish_react():
    """职工对某道菜投❤/👎（同菜可切换、再点取消）。2026.9.21业务方定：打分入口挪到「菜品点评」；
    口径同日再次放开——**往月/往日的菜都能评，只有还没吃到的菜不能评**（业务方原话「往日的菜最好也能点评 全部开放点评吧」）"""
    if not session.get('user_id'):
        return jsonify({'ok': False, 'error': '未登录'}), 401
    data = request.get_json(silent=True) or {}
    try:
        menu_id = int(data.get('menu_id') or 0)
    except Exception:
        menu_id = 0
    dish_field = (data.get('dish_field') or '').strip()
    dish_name = (data.get('dish_name') or '').strip()
    reaction = (data.get('reaction') or '').strip()
    if not menu_id or not dish_field or not dish_name:
        return jsonify({'ok': False, 'error': '参数错误'}), 400
    if reaction not in ('like', 'dislike', ''):
        return jsonify({'ok': False, 'error': '参数错误'}), 400
    conn = get_db()
    mrow = conn.execute("SELECT * FROM weekly_menu WHERE id=?", (menu_id,)).fetchone()
    if not mrow:
        conn.close()
        return jsonify({'ok': False, 'error': '菜谱不存在'}), 404
    # 2026.9.21业务方「往日的菜最好也能点评 全部开放点评吧」：只拦还没吃到的菜，往月/往日一律可评
    from datetime import timedelta as _td
    day = date.fromisoformat(mrow['week_start']) + _td(days=mrow['day_index'])
    _today = date.today()
    if day > _today:
        conn.close()
        return jsonify({'ok': False, 'error': '还没吃到的菜不能评'}), 400
    username = session.get('username', '')
    if reaction == '':
        conn.execute("DELETE FROM dish_reactions WHERE menu_id=? AND dish_field=? AND dish_name=? AND username=?",
                     (menu_id, dish_field, dish_name, username))
    else:
        conn.execute('''INSERT INTO dish_reactions (menu_id, dish_field, dish_name, username, reaction)
            VALUES (?,?,?,?,?)
            ON CONFLICT(menu_id, dish_field, dish_name, username)
            DO UPDATE SET reaction=excluded.reaction''',
            (menu_id, dish_field, dish_name, username, reaction))
    conn.commit()
    stat = conn.execute('''SELECT reaction, COUNT(*) AS n FROM dish_reactions
        WHERE menu_id=? AND dish_field=? AND dish_name=? GROUP BY reaction''', (menu_id, dish_field, dish_name)).fetchall()
    conn.close()
    likes = dislikes = 0
    for s in stat:
        if s['reaction'] == 'like':
            likes = s['n']
        else:
            dislikes = s['n']
    return jsonify({'ok': True, 'like': likes, 'dislike': dislikes, 'mine': reaction})

@app.route('/api/dish/stats')
def dish_stats():
    """菜品喜好排行：按月/季/年（?period=month|quarter|year&date=周期内代表日期），菜名聚合"""
    if not session.get('user_id'):
        return jsonify({'ok': False}), 401
    period = request.args.get('period', 'month')
    ref = request.args.get('date', '')
    try:
        ref_date = date.fromisoformat(ref) if ref else None
    except Exception:
        ref_date = None
    start, end, label = _dish_period_range(period, ref_date)
    s, e = start.isoformat(), end.isoformat()
    conn = get_db()
    menus = conn.execute("SELECT * FROM weekly_menu WHERE date(week_start, '+' || day_index || ' days') BETWEEN ? AND ?", (s, e)).fetchall()
    appears = {}
    for m in menus:
        for d in _menu_dish_list(m):
            appears[d['name']] = appears.get(d['name'], 0) + 1
    rows = conn.execute('''SELECT r.dish_name,
            SUM(CASE WHEN r.reaction='like' THEN 1 ELSE 0 END) AS likes,
            SUM(CASE WHEN r.reaction='dislike' THEN 1 ELSE 0 END) AS dislikes
        FROM dish_reactions r JOIN weekly_menu m ON m.id=r.menu_id
        WHERE date(m.week_start, '+' || m.day_index || ' days') BETWEEN ? AND ?
        GROUP BY r.dish_name''', (s, e)).fetchall()
    conn.close()
    out = []
    for r in rows:
        likes = r['likes'] or 0
        dislikes = r['dislikes'] or 0
        total = likes + dislikes
        out.append({'name': r['dish_name'], 'appears': appears.get(r['dish_name'], 0),
                    'likes': likes, 'dislikes': dislikes,
                    'rate': round(likes * 100.0 / total, 1) if total else 0})
    out.sort(key=lambda x: (-x['likes'], x['dislikes'], x['name']))
    return jsonify({'ok': True, 'period': period, 'label': label, 'rows': out})

@app.route('/api/dish/export')
def dish_export():
    """导出菜品喜好Excel(.xlsx)：所见即所得=与/menu_stats页面排行表一致（仅管理员）"""
    if not session.get('user_id') or session.get('username') not in ADMINS:
        return redirect(url_for('login'))
    period = request.args.get('period', 'month')
    ref = request.args.get('date', '')
    try:
        ref_date = date.fromisoformat(ref) if ref else None
    except Exception:
        ref_date = None
    start, end, label = _dish_period_range(period, ref_date)
    s, e = start.isoformat(), end.isoformat()
    conn = get_db()
    menus = conn.execute("SELECT * FROM weekly_menu WHERE date(week_start, '+' || day_index || ' days') BETWEEN ? AND ?", (s, e)).fetchall()
    appears = {}
    for m in menus:
        for d in _menu_dish_list(m):
            appears[d['name']] = appears.get(d['name'], 0) + 1
    rows = conn.execute('''SELECT r.dish_name,
            SUM(CASE WHEN r.reaction='like' THEN 1 ELSE 0 END) AS likes,
            SUM(CASE WHEN r.reaction='dislike' THEN 1 ELSE 0 END) AS dislikes
        FROM dish_reactions r JOIN weekly_menu m ON m.id=r.menu_id
        WHERE date(m.week_start, '+' || m.day_index || ' days') BETWEEN ? AND ?
        GROUP BY r.dish_name''', (s, e)).fetchall()
    conn.close()
    data = []
    for r in rows:
        likes = r['likes'] or 0
        dislikes = r['dislikes'] or 0
        total = likes + dislikes
        data.append([r['dish_name'], appears.get(r['dish_name'], 0), likes, dislikes,
                     round(likes * 100.0 / total, 1) if total else 0])
    data.sort(key=lambda x: (-x[2], x[3], x[0]))
    import io as _io
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils import get_column_letter
    wb = Workbook()
    ws = wb.active
    ws.title = '菜品喜好'
    headers = ['菜名', '出现次数', '喜欢', '讨厌', '好感率(%)']
    ws.merge_cells(f'A1:{get_column_letter(len(headers))}1')
    ws['A1'] = f'菜品喜好统计 - {label}'
    ws['A1'].font = Font(size=14, bold=True)
    ws['A1'].alignment = Alignment(horizontal='center', vertical='center')
    ws.row_dimensions[1].height = 26
    for ci, h in enumerate(headers, 1):
        cell = ws.cell(row=2, column=ci, value=h)
        cell.font = Font(bold=True, color='FFFFFF')
        cell.fill = PatternFill('solid', fgColor='FF6B35')
        cell.alignment = Alignment(horizontal='center', vertical='center')
    for ri, row in enumerate(data, 3):
        for ci, v in enumerate(row, 1):
            cell = ws.cell(row=ri, column=ci, value=v)
            if ci == 1:
                cell.alignment = Alignment(horizontal='left')
            else:
                cell.alignment = Alignment(horizontal='center')
    for ci in range(1, len(headers) + 1):
        ws.column_dimensions[get_column_letter(ci)].width = 24 if ci == 1 else 12
    buf = _io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    from flask import Response
    return Response(buf.getvalue(),
                    mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                    headers={'Content-Disposition': f'attachment; filename=dish_stats_{period}_{start}.xlsx'})

@app.route('/menu_stats')
def menu_stats():
    """菜品喜好统计页（按月/季/年切换+导出）"""
    if not session.get('user_id'):
        return redirect(url_for('login'))
    return render_template('menu_stats.html', is_admin=session.get('username') in ADMINS, night=is_night_now())

# ---- 每日一签（2026.8.12 业务方定：休闲基地电子签卡，宜/忌/签语大池按日期组合当天固定） ----
@app.route('/daily_sign')
def daily_sign():
    """每日一签页（休闲基地）：宜/忌/签语签卡（2026.8.12保存功能已取消，纯展示）"""
    if not session.get('user_id'):
        return redirect(url_for('login'))
    return render_template('daily_sign.html', sign=_daily_sign(), night=is_night_now())

# ---- 每日菜谱横幅：管理员自助上传（2026.11.22 业务方要求「我随时上传 不用你了」）----
BANNER_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static', 'uploads', 'menu')
BANNER_PATH = os.path.join(BANNER_DIR, 'today_banner.jpg')

def _banner_ver():
    """横幅版本号＝文件修改时间。换图后自动变，前端不吃旧缓存，不用再手动改模板。"""
    try:
        return datetime.fromtimestamp(os.path.getmtime(BANNER_PATH)).strftime('%Y%m%d%H%M%S')
    except Exception:
        return '0'

@app.route('/menu/banner/upload', methods=['POST'])
def menu_banner_upload():
    if not session.get('user_id'):
        return jsonify({'ok': False, 'msg': '请先登录'}), 401
    if session.get('username') not in ADMINS:
        return jsonify({'ok': False, 'msg': '只有管理员能换图'}), 403
    f = request.files.get('banner')
    if not f or not f.filename:
        return jsonify({'ok': False, 'msg': '没收到图片'}), 400
    try:
        im = Image.open(f.stream)
        im.load()
        im = im.convert('RGB')
    except Exception:
        return jsonify({'ok': False, 'msg': '这个文件不是图片'}), 400
    w, h = im.size
    if max(w, h) > 1600:
        r = 1600.0 / max(w, h)
        im = im.resize((int(w * r), int(h * r)), Image.LANCZOS)
    buf = io.BytesIO()
    for q in (92, 88, 85, 82, 78, 74, 68, 60):
        buf.seek(0)
        buf.truncate()
        im.save(buf, 'JPEG', quality=q, optimize=True)
        if buf.tell() <= 400 * 1024:
            break
    os.makedirs(BANNER_DIR, exist_ok=True)
    try:
        if os.path.exists(BANNER_PATH):
            ts = datetime.now().strftime('%Y%m%d_%H%M%S')
            shutil.copy2(BANNER_PATH, os.path.join(BANNER_DIR, 'today_banner_bak_' + ts + '.jpg'))
    except Exception:
        pass
    buf.seek(0)
    with open(BANNER_PATH, 'wb') as out:
        out.write(buf.read())
    try:
        baks = sorted(glob.glob(os.path.join(BANNER_DIR, 'today_banner_bak_*.jpg')))
        for old in baks[:-12]:
            os.remove(old)
    except Exception:
        pass
    return jsonify({'ok': True, 'ver': _banner_ver(), 'size': os.path.getsize(BANNER_PATH)})

# ---- 每日菜谱 ----
@app.route('/menu')
def menu():
    if not session.get('user_id'):
        return redirect(url_for('login'))
    from datetime import date, timedelta
    today = date.today()
    weekday = today.weekday()  # 0=周一
    # 调休上班的周日（2026.9.19 业务方定「这次周日上班 所以从周日开始算」）：
    # 库里存了当天菜谱（该周周一, day_index=6）就按正常工作日显示；没有该行仍维持「周日（休息）」
    sunday_workday = False
    if weekday >= 6:
        _c0 = get_db()
        sunday_workday = _c0.execute(
            'SELECT 1 FROM weekly_menu WHERE week_start=? AND day_index=6',
            ((today - timedelta(days=weekday)).strftime('%Y-%m-%d'),)).fetchone() is not None
        _c0.close()
    if weekday >= 6 and not sunday_workday:  # 周日没菜谱，但查明天（周一）的
        tomorrow = today + timedelta(days=1)
        t_wd = tomorrow.weekday()
        t_menu = None
        t_wd_cn = '周一'
        t_date_str = tomorrow.strftime('%Y年%m月%d日')
        t_monday = tomorrow
        t_monday_str = t_monday.strftime('%Y-%m-%d')
        conn = get_db()
        t_menu = conn.execute("SELECT * FROM weekly_menu WHERE week_start=? AND day_index=?", (t_monday_str, 0)).fetchone()
        conn.close()
        t_reacts = _menu_react_map(t_menu['id']) if t_menu else {}
        return render_template('menu.html', menu=None, menu_date=today.strftime('%Y年%m月%d日'), weekday_cn='周日（休息）',
                               t_menu=t_menu, t_wd_cn=t_wd_cn, t_date_str=t_date_str,
                               today_dishes=[], today_reacts={}, can_react_today=False,
                               tomorrow_dishes=_menu_dish_list(t_menu) if t_menu else [], tomorrow_reacts=t_reacts,
                               is_admin=session.get('username') in ADMINS, banner_ver=_banner_ver(),
                               night=is_night_now())
    
    # 计算本周一的日期
    monday = today - timedelta(days=weekday)
    monday_str = monday.strftime('%Y-%m-%d')
    conn = get_db()
    row = conn.execute("SELECT * FROM weekly_menu WHERE week_start=? AND day_index=?", (monday_str, weekday)).fetchone()
    
    # 查明天菜谱
    tomorrow = today + timedelta(days=1)
    t_wd = tomorrow.weekday()
    t_menu = None
    t_wd_cn = ''
    t_date_str = ''
    if t_wd < 6:  # 明天不是周日
        t_monday = tomorrow - timedelta(days=t_wd)
        t_monday_str = t_monday.strftime('%Y-%m-%d')
        t_menu = conn.execute("SELECT * FROM weekly_menu WHERE week_start=? AND day_index=?", (t_monday_str, t_wd)).fetchone()
        t_wd_cn = ['周一', '周二', '周三', '周四', '周五', '周六', '周日'][t_wd]
        t_date_str = tomorrow.strftime('%Y年%m月%d日')
    conn.close()
    
    today_reacts = _menu_react_map(row['id']) if row else {}
    tomorrow_reacts = _menu_react_map(t_menu['id']) if t_menu else {}
    wd_cn = ['周一', '周二', '周三', '周四', '周五', '周六', '周日'][weekday]
    is_admin = session.get('username') in ADMINS
    if row:
        return render_template('menu.html', menu=row, menu_date=today.strftime('%Y年%m月%d日'), weekday_cn=wd_cn,
                               t_menu=t_menu, t_wd_cn=t_wd_cn, t_date_str=t_date_str,
                               today_dishes=_menu_dish_list(row), today_reacts=today_reacts, can_react_today=True,
                               tomorrow_dishes=_menu_dish_list(t_menu) if t_menu else [], tomorrow_reacts=tomorrow_reacts,
                               is_admin=is_admin, banner_ver=_banner_ver(),
                               night=is_night_now())
    else:
        return render_template('menu.html', menu=None, menu_date=today.strftime('%Y年%m月%d日'), weekday_cn=wd_cn,
                               t_menu=t_menu, t_wd_cn=t_wd_cn, t_date_str=t_date_str,
                               today_dishes=[], today_reacts={}, can_react_today=False,
                               tomorrow_dishes=_menu_dish_list(t_menu) if t_menu else [], tomorrow_reacts=tomorrow_reacts,
                               is_admin=is_admin, banner_ver=_banner_ver(),
                               night=is_night_now())

# ---- 学习笔记 ----
