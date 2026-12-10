# -*- coding: utf-8 -*-
"""职工餐饮 · 用餐上报模块（2026.9.17 业务方定）

背景：职工食堂覆盖外协/工程/厂区/物流四个公司部门，过去每天在微信群报人数。
本模块：登录后按账号科室自动认本科室 → 勾选谁吃谁不吃 → 上报 → 底部饭点日历汇总。
权限（2026.9.17 业务方定 A 案）：本科室谁都能报，跟大桶水一个路子，谁最后报的算数；
      管理员可切换任意单位；副经理/安全总监/公司副总经理 并到综合部（见 DEPT_MERGE）。

表：
  meal_units   报数单位清单（reporter 字段保留但已不再使用）
  meal_members 手工补充的人员名单（外协/厂区/物流没有小站账号的职工）
  meal_reports 逐人逐日上报记录（UNIQUE(d, unit, name)）
"""
import re
import json
from datetime import date, datetime, timedelta

from flask import request, session, redirect, url_for, jsonify, render_template

from core import app, get_db, is_night_now, _clean_dept, ADMINS


def _ensure_tables():
    """建表（幂等）。放在本模块 import 时执行，不做进 core.init_db，避免动主文件。"""
    c = get_db()
    c.execute('''CREATE TABLE IF NOT EXISTS meal_units (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        unit TEXT NOT NULL UNIQUE,
        reporter TEXT DEFAULT '',
        note TEXT DEFAULT '',
        sort_order INTEGER DEFAULT 0
    )''')
    c.execute('''CREATE TABLE IF NOT EXISTS meal_members (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        unit TEXT NOT NULL,
        name TEXT NOT NULL,
        username TEXT DEFAULT '',
        sort_order INTEGER DEFAULT 0,
        UNIQUE(unit, name)
    )''')
    c.execute('''CREATE TABLE IF NOT EXISTS meal_reports (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        d TEXT NOT NULL,
        unit TEXT NOT NULL,
        name TEXT NOT NULL,
        username TEXT DEFAULT '',
        eating INTEGER DEFAULT 1,
        reporter TEXT DEFAULT '',
        updated_at TEXT,
        UNIQUE(d, unit, name)
    )''')
    c.commit()
    c.close()


try:
    _ensure_tables()
except Exception:
    # 建表失败绝不影响站点启动（首个请求会再试一次）
    pass


# 厨房账号：只看全站汇总数、不上报（业务方 2026.9.17 定「他不用报，他只看报数日历就行」）
KITCHEN_USERS = {'zhangsan'}
KITCHEN_UNIT = '厨房'


def _is_kitchen(username):
    """厨房（做饭的）账号：只读汇总视图，不给上报入口"""
    return (username or '') in KITCHEN_USERS


def _kitchen_units():
    """厨房账号自己所在的单位（做饭的不算吃饭的，统计汇总时排除）
    从账号科室动态读，避免单位名（厨房/食堂）两处不一致时漏排除。"""
    out = {KITCHEN_UNIT}
    for u in KITCHEN_USERS:
        k = _user_unit(u)
        if k:
            out.add(k)
    return out


# 科室归并（2026.9.17 业务方定）：
#   ①这几位领导的账号科室不是报数单位 → 「并到综合部」
#   ②车队/电焊班/汽修班 归到「设备部」（这三个班组由设备部统管，报数按一个单位算）
DEPT_MERGE = {'副经理': '综合部', '安全总监': '综合部', '公司副总经理': '综合部',
              '车队': '设备部', '电焊班': '设备部', '汽修班': '设备部'}


def _unit_of_dept(dept):
    """账号科室 → 报数单位（先洗掉『综合部3人0000000』这类尾巴，再过归并表）"""
    u = (_clean_dept(dept) or '').strip()
    return DEPT_MERGE.get(u, u)


def _user_unit(username):
    """按账号的科室自动认报数单位（跟大桶水/物料查询一个路子）；认不出返回空串"""
    if not username:
        return ''
    conn = get_db()
    row = conn.execute('SELECT dept FROM users WHERE username=?', (username,)).fetchone()
    conn.close()
    return _unit_of_dept(row['dept']) if row else ''


def all_units():
    conn = get_db()
    rows = conn.execute('SELECT unit, reporter FROM meal_units ORDER BY sort_order, id').fetchall()
    conn.close()
    return [dict(r) for r in rows]


def _members(unit):
    """单位人员名单 = 小站用户（科室名匹配）+ 手工补充名单"""
    conn = get_db()
    out, seen = [], set()
    if unit:
        for r in conn.execute('SELECT username, display_name, dept FROM users ORDER BY id').fetchall():
            if _unit_of_dept(r['dept']) == unit:
                nm = (r['display_name'] or r['username']).strip()
                if nm and nm not in seen:
                    seen.add(nm)
                    out.append({'name': nm, 'username': r['username'], 'src': 'user'})
        for r in conn.execute('SELECT name, username FROM meal_members WHERE unit=? ORDER BY sort_order, id', (unit,)).fetchall():
            nm = (r['name'] or '').strip()
            if nm and nm not in seen:
                seen.add(nm)
                out.append({'name': nm, 'username': r['username'] or '', 'src': 'manual'})
    conn.close()
    return out


def _can_report(username, unit):
    """是否可对该单位上报：单位必须在报数清单里 +（管理员任意单位 / 其余人账号本科室=该单位）"""
    if not username or not unit:
        return False
    conn = get_db()
    row = conn.execute('SELECT id FROM meal_units WHERE unit=?', (unit,)).fetchone()
    conn.close()
    if not row:
        return False          # 不在报数清单里的单位（如已去掉的运维二队），谁都不能报也看不到名册
    if username in ADMINS:
        return True
    if _is_kitchen(username):
        return False          # 厨房只看汇总，不用报数
    return _user_unit(username) == unit


def _today_map(unit, d=None):
    """某单位某天已上报的 姓名 -> 是否用餐"""
    d = d or date.today().isoformat()
    conn = get_db()
    rows = conn.execute('SELECT name, eating FROM meal_reports WHERE unit=? AND d=?', (unit, d)).fetchall()
    conn.close()
    return {r['name']: (r['eating'] or 0) for r in rows}


# ===================== 改哪天（2026.9.21 业务方：「用餐上报上报后没有地方修改」）=====================
# 口径：能报/能改的日期 = 今天 + 往前 6 天（共 7 天，够改周末前那次和本周的）。
# 浏览页没有有效日期时展示今天。写入接口单独校验明确指定的日期。
# 权限没变：本科室的人只能改本科室，admin 能改任意单位（_can_report 原样管着）。
_EDIT_DAYS = 7
_WD = ['周一', '周二', '周三', '周四', '周五', '周六', '周日']


def _edit_window():
    """能编辑的日期清单（今天 → 前 6 天，新在前）"""
    t = date.today()
    return [(t - timedelta(days=i)).isoformat() for i in range(_EDIT_DAYS)]


def _pick_d(raw):
    """把传入的日期收进可编辑窗口；空/格式错/未来/太旧 → 一律今天"""
    d = (raw or '').strip()
    return d if d in _edit_window() else date.today().isoformat()


def _date_label(d):
    """给人看的日期称呼：今天 / 昨天 / 9月18日"""
    win = _edit_window()
    if d == win[0]:
        return '今天'
    if len(win) > 1 and d == win[1]:
        return '昨天'
    dt = datetime.strptime(d, '%Y-%m-%d').date()
    return '%d月%d日' % (dt.month, dt.day)


def _date_bar(unit, cur_d=''):
    """日期条的每一格：今天/昨天/周几 + 日期 + 那天这个单位报没报（绿点）"""
    win = _edit_window()
    today = win[0]
    yday = win[1] if len(win) > 1 else ''
    got = {}
    if unit:
        conn = get_db()
        rows = conn.execute('SELECT d, SUM(eating) AS eat FROM meal_reports '
                            'WHERE unit=? AND d>=? GROUP BY d', (unit, win[-1])).fetchall()
        conn.close()
        got = {r['d']: (r['eat'] or 0) for r in rows}
    out = []
    for d in win:
        dt = datetime.strptime(d, '%Y-%m-%d').date()
        label = '今天' if d == today else ('昨天' if d == yday else _WD[dt.weekday()])
        out.append({'d': d, 'label': label, 'md': '%d月%d日' % (dt.month, dt.day),
                    'short': '%d/%d' % (dt.month, dt.day),
                    'reported': d in got, 'eat': got.get(d, 0), 'cur': d == cur_d})
    return out


# ============ 厨房只读汇总（不上报名单，只看各单位报了多少人）============
def _today_units_summary(d=None):
    """今天全站各单位报数一览：[(单位, 人数, 是否已报, 上报时刻)] + 合计 + 已报单位数"""
    d = d or date.today().isoformat()
    conn = get_db()
    rows = conn.execute('SELECT unit, SUM(eating) AS eat, MAX(updated_at) AS t '
                        'FROM meal_reports WHERE d=? GROUP BY unit', (d,)).fetchall()
    conn.close()
    got = {r['unit']: r for r in rows}
    ku = _kitchen_units()
    out = []
    for u in all_units():
        if u['unit'] in ku:
            continue          # 厨房是做饭的，不算吃饭的单位
        g = got.get(u['unit'])
        t = str(g['t'])[11:16] if (g and g['t']) else ''
        out.append({'unit': u['unit'], 'eat': (g['eat'] or 0) if g else 0,
                    'reported': bool(g), 'at': t})
    return out, sum(x['eat'] for x in out), sum(1 for x in out if x['reported'])


def _summary_month(ym):
    """按月：逐天全站汇总（total=当天全站合计，orders=各单位分别多少人）"""
    conn = get_db()
    months = [r[0] for r in conn.execute(
        'SELECT DISTINCT substr(d,1,7) AS ym FROM meal_reports ORDER BY ym').fetchall() if r[0]]
    rows = conn.execute('SELECT d, unit, SUM(eating) AS eat, MAX(updated_at) AS t '
                        'FROM meal_reports WHERE substr(d,1,7)=? GROUP BY d, unit ORDER BY d, unit',
                        (ym,)).fetchall()
    conn.close()
    days = {}
    ku = _kitchen_units()
    for r in rows:
        if r['unit'] in ku:
            continue
        day = days.setdefault(r['d'], {'date': r['d'], 'total': 0, 'people': 0, 'orders': []})
        eat = r['eat'] or 0
        day['total'] += eat
        day['people'] += 1
        day['orders'].append({'n': r['unit'], 'e': eat, 't': str(r['t'] or '')[11:16]})
    if ym not in months:
        months = sorted(set(months + [ym]))
    daylist = [days[k] for k in sorted(days)]
    return {'unit': '全站', 'ym': ym, 'mode': 'month', 'months': months, 'days': daylist,
            'total': sum(x['total'] for x in daylist), 'records': len(rows),
            'days_count': len(daylist), 'unit_count': max(0, len(all_units()) - 1)}


def _summary_year(year):
    """按年：12 个月格子 + 全年逐天全站汇总"""
    conn = get_db()
    rows = conn.execute('SELECT d, unit, SUM(eating) AS eat, MAX(updated_at) AS t, substr(d,1,7) AS ym '
                        'FROM meal_reports WHERE substr(d,1,4)=? GROUP BY d, unit ORDER BY d, unit',
                        (year,)).fetchall()
    conn.close()
    days, mstat = {}, {}
    ku = _kitchen_units()
    for r in rows:
        if r['unit'] in ku:
            continue
        day = days.setdefault(r['d'], {'date': r['d'], 'total': 0, 'people': 0, 'orders': []})
        eat = r['eat'] or 0
        day['total'] += eat
        day['people'] += 1
        m = mstat.setdefault(r['ym'], {'total': 0, 'days': set()})
        m['total'] += eat
        m['days'].add(r['d'])
        day['orders'].append({'n': r['unit'], 'e': eat, 't': str(r['t'] or '')[11:16]})
    months_data = []
    for i in range(1, 13):
        k = '%s-%02d' % (year, i)
        v = mstat.get(k)
        months_data.append({'ym': k, 'mm': i, 'total': v['total'] if v else 0,
                            'days': len(v['days']) if v else 0})
    daylist = [days[k] for k in sorted(days)]
    return {'unit': '全站', 'ym': year, 'mode': 'year', 'years': [],
            'months': sorted(mstat.keys()), 'months_data': months_data, 'days': daylist,
            'total': sum(x['total'] for x in daylist), 'records': len(rows),
            'days_count': len(daylist), 'unit_count': max(0, len(all_units()) - 1)}


# ===================== 页面 =====================
@app.route('/meal_report')
def meal_report():
    if not session.get('user_id'):
        return redirect(url_for('login'))
    username = session.get('username', '')
    units = all_units()
    is_kitchen = _is_kitchen(username)
    my_unit = _user_unit(username)
    unit = my_unit
    # 管理员可切换单位（?unit=xx）；联络员只能看自己单位
    req_unit = (request.args.get('unit') or '').strip()
    if username in ADMINS and req_unit:
        unit = req_unit
    is_reporter = False if is_kitchen else _can_report(username, unit)
    members, eat_count, reported_at = [], 0, ''
    cur_d = _pick_d(request.args.get('d'))
    date_bar = []
    if is_reporter and unit:
        tmap = _today_map(unit, cur_d)
        for m in _members(unit):
            eat = tmap.get(m['name'])
            m['eating'] = True if eat is None else bool(eat)
            if m['eating']:
                eat_count += 1
            members.append(m)
        conn = get_db()
        rr = conn.execute('SELECT MAX(updated_at) AS t FROM meal_reports WHERE unit=? AND d=?', (unit, cur_d)).fetchone()
        conn.close()
        if rr and rr['t']:
            reported_at = str(rr['t'])[11:16]
        date_bar = _date_bar(unit, cur_d)
    # 厨房：只读视图，看全站各单位报了多少人，不给上报入口
    summary_rows, summary_total, summary_reported = [], 0, 0
    if is_kitchen:
        unit = ''
        summary_rows, summary_total, summary_reported = _today_units_summary()
    return render_template('meal_report.html', unit=unit, my_unit=my_unit, units=units,
                           is_reporter=is_reporter, is_admin=(username in ADMINS),
                           is_kitchen=is_kitchen, summary_rows=summary_rows,
                           summary_total=summary_total, summary_reported=summary_reported,
                           members=members, eat_count=eat_count, reported_at=reported_at,
                           cur_d=cur_d, cur_label=_date_label(cur_d), date_bar=date_bar,
                           is_today=(cur_d == date.today().isoformat()),
                           today_str=date.today().strftime('%m月%d日'), night=is_night_now())


# ===================== 接口 =====================
@app.route('/api/meal_report_save', methods=['POST'])
def meal_report_save():
    """提交/修改上报：items=[{name,username,eating}]，可带 d=YYYY-MM-DD 改往日（窗口内），
    同一天可反复改（UNIQUE(d,unit,name) + ON CONFLICT DO UPDATE）"""
    if not session.get('user_id'):
        return jsonify({'ok': False, 'error': '未登录'}), 401
    username = session.get('username', '')
    data = request.get_json(silent=True) or {}
    unit = (data.get('unit') or '').strip()
    if not _can_report(username, unit):
        return jsonify({'ok': False, 'error': '无该单位的报数权限'}), 403
    items = data.get('items') or []
    if not isinstance(items, list) or not items:
        return jsonify({'ok': False, 'error': '没有可上报的人员'}), 400
    requested_day = data.get('d')
    if requested_day is not None and requested_day not in _edit_window():
        return jsonify({'ok': False, 'error': '该日期已超出可上报范围，请刷新后重新选择日期'}), 400
    cur_d = requested_day or date.today().isoformat()
    nowstr = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    conn = get_db()
    n_eat, n_all = 0, 0
    for it in items:
        nm = (it.get('name') or '').strip()[:20]
        if not nm:
            continue
        eat = 1 if it.get('eating') else 0
        un = (it.get('username') or '').strip()[:40]
        n_all += 1
        n_eat += eat
        conn.execute('''INSERT INTO meal_reports (d, unit, name, username, eating, reporter, updated_at)
                        VALUES (?,?,?,?,?,?,?)
                        ON CONFLICT(d, unit, name) DO UPDATE SET
                          eating=excluded.eating, username=excluded.username,
                          reporter=excluded.reporter, updated_at=excluded.updated_at''',
                     (cur_d, unit, nm, un, eat, username, nowstr))
    conn.commit()
    conn.close()
    return jsonify({'ok': True, 'unit': unit, 'eat': n_eat, 'total': n_all, 'at': nowstr[11:16],
                    'd': cur_d, 'label': _date_label(cur_d),
                    'is_today': cur_d == date.today().isoformat()})


@app.route('/api/meal_member_add', methods=['POST'])
def meal_member_add():
    """给本单位手工加一个人（外协/厂区/物流没有小站账号的职工）"""
    if not session.get('user_id'):
        return jsonify({'ok': False, 'error': '未登录'}), 401
    username = session.get('username', '')
    data = request.get_json(silent=True) or {}
    unit = (data.get('unit') or '').strip()
    name = re.sub(r'\s+', '', (data.get('name') or ''))[:12]
    if not name:
        return jsonify({'ok': False, 'error': '请输入姓名'}), 400
    if not _can_report(username, unit):
        return jsonify({'ok': False, 'error': '无该单位的报数权限'}), 403
    conn = get_db()
    try:
        conn.execute('INSERT OR IGNORE INTO meal_members (unit, name) VALUES (?,?)', (unit, name))
        conn.commit()
    except Exception as e:
        conn.close()
        return jsonify({'ok': False, 'error': '添加失败'}), 500
    conn.close()
    return jsonify({'ok': True, 'name': name})


def _meal_month(unit, ym):
    """按月聚合：逐天用餐人数明细（供日历）"""
    conn = get_db()
    months = [r[0] for r in conn.execute(
        'SELECT DISTINCT substr(d,1,7) AS ym FROM meal_reports WHERE unit=? ORDER BY ym', (unit,)).fetchall() if r[0]]
    rows = conn.execute('SELECT d, name, username, eating, reporter, updated_at FROM meal_reports '
                        'WHERE unit=? AND substr(d,1,7)=? ORDER BY d, id', (unit, ym)).fetchall()
    conn.close()
    days = {}
    for r in rows:
        day = days.setdefault(r['d'], {'date': r['d'], 'total': 0, 'people': 0, 'orders': []})
        eat = r['eating'] or 0
        day['total'] += eat
        day['people'] += 1
        day['orders'].append({'n': r['name'], 'u': r['username'] or '', 'e': eat, 't': str(r['updated_at'] or '')[11:16]})
    if ym not in months:
        months = sorted(set(months + [ym]))
    return {'unit': unit, 'ym': ym, 'mode': 'month', 'months': months,
            'days': [days[k] for k in sorted(days)],
            'total': sum(v['total'] for v in days.values()),
            'records': len(rows),
            'days_count': len(days)}


def _meal_year(unit, year):
    """按年聚合：12 个月格子 + 全年逐天明细"""
    conn = get_db()
    years = [r[0] for r in conn.execute(
        'SELECT DISTINCT substr(d,1,4) AS y FROM meal_reports WHERE unit=? ORDER BY y', (unit,)).fetchall() if r[0]]
    rows = conn.execute('SELECT d, name, username, eating, reporter, updated_at, substr(d,1,7) AS ym FROM meal_reports '
                        'WHERE unit=? AND substr(d,1,4)=? ORDER BY d, id', (unit, year)).fetchall()
    conn.close()
    days, mstat = {}, {}
    for r in rows:
        day = days.setdefault(r['d'], {'date': r['d'], 'total': 0, 'people': 0, 'orders': []})
        eat = r['eating'] or 0
        day['total'] += eat
        day['people'] += 1
        m = mstat.setdefault(r['ym'], {'total': 0, 'days': set()})
        m['total'] += eat
        m['days'].add(r['d'])
        day['orders'].append({'n': r['name'], 'u': r['username'] or '', 'e': eat, 't': str(r['updated_at'] or '')[11:16]})
    months_data = []
    for i in range(1, 13):
        k = '%s-%02d' % (year, i)
        v = mstat.get(k)
        months_data.append({'ym': k, 'mm': i, 'total': v['total'] if v else 0,
                            'days': len(v['days']) if v else 0})
    daylist = [days[k] for k in sorted(days)]
    return {'unit': unit, 'ym': year, 'mode': 'year', 'years': years, 'months': sorted(mstat.keys()),
            'months_data': months_data, 'days': daylist,
            'total': sum(x['total'] for x in daylist),
            'records': len(rows), 'days_count': len(daylist)}


@app.route('/api/meal_report_data')
def meal_report_data():
    """用餐上报日历数据：联络员看本单位；管理员可指定 unit"""
    if not session.get('user_id'):
        return jsonify({'ok': False, 'error': '未登录'}), 401
    username = session.get('username', '')
    # 用餐日历（2026.9.18 业务方定「除了我 其他人都不能看见用餐日历」）：接口只对本人开放。
    # 光靠模板不渲染不够——对方拿到 URL 直接请求照样能拿数据，必须服务端挡住。
    if username not in ADMINS:
        return jsonify({'ok': False, 'error': '无权限'}), 403
    unit = (request.args.get('unit') or '').strip() or _user_unit(username)
    if not _can_report(username, unit):
        return jsonify({'ok': False, 'error': '无权限'}), 403
    ym = (request.args.get('ym') or '').strip()
    if re.match(r'^\d{4}$', ym):
        return jsonify(dict(ok=True, **_meal_year(unit, ym)))
    if not re.match(r'^\d{4}-\d{2}$', ym):
        ym = date.today().strftime('%Y-%m')
    return jsonify(dict(ok=True, **_meal_month(unit, ym)))


@app.route('/api/meal_unit_info')
def meal_unit_info():
    """切换单位 / 换日期（SPA 无刷新）用：返回该单位该日的完整名册 + 吃/不吃 + 上报时刻 + 日期条。
    业务方 2026.9.17：「我切换单位的时候怎么页面还闪白」——原来是整页 location.href 跳转，
    改成前端拉这个接口局部重渲染，页面不导航 = 不闪白。
    业务方 2026.9.21：「上报后没有地方修改」——加 ?d=，换日期走同一套局部重渲染。"""
    if not session.get('user_id'):
        return jsonify({'ok': False, 'error': '未登录'}), 401
    username = session.get('username', '')
    unit = (request.args.get('unit') or '').strip()
    if not _can_report(username, unit):
        return jsonify({'ok': False, 'error': '无该单位的报数权限'}), 403
    cur_d = _pick_d(request.args.get('d'))
    tmap = _today_map(unit, cur_d)
    members, eat_count = [], 0
    for m in _members(unit):
        eat = tmap.get(m['name'])
        eating = True if eat is None else bool(eat)
        if eating:
            eat_count += 1
        members.append({'name': m['name'], 'username': m['username'] or '',
                        'src': m['src'], 'eating': eating})
    conn = get_db()
    rr = conn.execute('SELECT MAX(updated_at) AS t FROM meal_reports WHERE unit=? AND d=?',
                      (unit, cur_d)).fetchone()
    conn.close()
    at = str(rr['t'])[11:16] if (rr and rr['t']) else ''
    return jsonify({'ok': True, 'unit': unit, 'members': members, 'eat_count': eat_count, 'at': at,
                    'd': cur_d, 'label': _date_label(cur_d),
                    'is_today': cur_d == date.today().isoformat(),
                    'dates': _date_bar(unit, cur_d)})


@app.route('/api/meal_summary_data')
def meal_summary_data():
    """全站用餐汇总日历数据：业务方 + 厨房（张三）。
    2026.9.18 业务方先定「除了我 其他人都不能看见用餐日历」，随即纠正「刚刚说武断了 张三也需要保留」——
    厨房是本 9.17 就定下的「只报数日历看、不报数」角色，不是要防的对象，保留。
    受限上报账号（职工/外协 各科室联络员）和普通职工仍然一律挡在外。"""
    if not session.get('user_id'):
        return jsonify({'ok': False, 'error': '未登录'}), 401
    username = session.get('username', '')
    if not (_is_kitchen(username) or username in ADMINS):
        return jsonify({'ok': False, 'error': '无权限'}), 403
    ym = (request.args.get('ym') or '').strip()
    if re.match(r'^\d{4}$', ym):
        return jsonify(dict(ok=True, **_summary_year(ym)))
    if not re.match(r'^\d{4}-\d{2}$', ym):
        ym = date.today().strftime('%Y-%m')
    return jsonify(dict(ok=True, **_summary_month(ym)))
