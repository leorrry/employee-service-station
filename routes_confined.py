# -*- coding: utf-8 -*-
"""有限空间作业三张表（2026.8.23 业务方新建）
原文 doc_cf1153834fc9（WPS .doc）：
  表1 有限空间作业审批表 —— 报批：科室负责人→安全部(安全部负责人)→安全总监(李四)→分管领导
  表2 有限空间安全作业票 —— 作业执行：科室负责人→安全部→安全总监(李四)
  表3 有限空间作业气体检测记录表 —— 作业中实时记录，无审批流
三表独立建表、独立列表/表单，用 作业编号(work_no) 关联。
"""
import json, re
from datetime import datetime
from flask import request, session, redirect, url_for, jsonify, render_template
from core import app, get_db, is_night_now
from routes_hotwork import (
    SAFETY_REVIEWERS, FINAL_REVIEWERS, SAFETY_LEAD,
    DEPT_SAFETY_REVIEWERS, DEPT_HEAD_REVIEWERS,
    _all_dept_safety_users, _all_dept_head_users,
    _is_dept_safety, _is_user7, _is_dept_head,
    _is_safety, _is_final,
)

DIRECTOR = 'user5'      # 安全总监 李四
DIRECTOR_NAME = '李四'
FENGGUAN = 'user6'  # 分管领导/分管经理 分管领导
FENGGUAN_NAME = '分管领导'

# 表1 审批表·安全防护措施11条（第11条=其他措施）
APPR_MEASURES_DEF = [
    "现场人员经过培训、掌握操作规程、熟悉作业流程和应急处置措施",
    "现场划分作业区域，设置有限空间作业安全风险告知牌，悬挂安全警示标志",
    "交通疏导、安全围挡等符合作业现场周围环境布置",
    "现场对作业人员进行有限空间作业安全技术交底",
    "现场打开有限空间通风孔、井盖等进行自然通风，温度适宜人员作业",
    "现场配备正压式呼吸器、通风机、防爆手电、梯子、安全绳、安全带等作业设备及物资",
    "气体检测仪正常，进入有限空间前进行气体检测和危险因素分析，检测数据达标后再作业",
    "现场作业人员穿戴安全帽、防护服、防护手套、防护鞋进行作业",
    "作业过程监护人员全程监护，与作业人员保持有效沟通方式",
    "作业结束清点人员、设备、恢复现场",
    "其他安全措施：有就按实写，没有就写无",
]

# 表2 作业票·主要危险因素
HAZARD_OPTIONS = ['中毒','窒息','火灾','触电','物体打击','坠落','机械伤害','其他']

# 表2 作业票·11条安全措施（含落实/责任人/核查人）
TICKET_MEASURES_DEF = [
    "进入有限空间前进行危险因素分析，作业人员年龄不超过55周岁",
    "作业人员安全教育及意外抢救预案告知情况、应急处置措施；发现有限空间内有受伤人员，用安全带系好被抢救者两腿根部及上体妥善提升使患者脱离危险区域",
    "作业现场正压式呼吸器、梯子、安全绳、安全带等物资准备情况；作业人员悬托式安全带、安全绳、呼吸器等个人防护用品佩戴情况",
    "交通疏导、安全围挡等作业现场周围环境布置",
    "提前打开通风孔、井盖等进行自然通风，温度适宜人员作业；必要时采取强制通风或佩戴空气呼吸器",
    "有限空间内氧气和有害气体检测时间、结果是否达标",
    "人工或机械通风排气情况，检查有限空间进出口通道，无阻碍人员进出障碍物",
    "有限空间作业的审核情况",
    "作业期间气体检测应连续监测，作业中断超过30min重新进行监测分析，作业过程作业人员与监护人员随时沟通情况",
    "有限空间作业人员升井及井盖、周边环境恢复",
    "其他安全措施：有就按实写，没有就写无",
]

STATUS_MAP = {
    'pending': '待科室负责人审批',
    'dept_passed': '待安监(安全部负责人)审批',
    'user7_passed': '待安全总监(李四)审批',
    'head_passed': '待分管领导审批',
    'approved': '已批准',
    'completed': '已完工',
    'rejected': '已驳回',
}

def _is_director(u): return u == DIRECTOR
def _is_fg(u): return u == FENGGUAN
def _gen_no(prefix):
    return "%s-%s" % (prefix, datetime.now().strftime("%Y%m%d-%H%M%S"))


# ============ 三张表建表（模块加载时执行，幂等） ============
def _ensure_tables():
    try:
        conn = get_db()
        # ---- 表1 作业审批表 ----
        conn.execute('''CREATE TABLE IF NOT EXISTS confined_appr (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            work_no TEXT, project_no TEXT,
            apply_dept TEXT, work_place TEXT, work_name TEXT,
            work_content TEXT, work_unit TEXT,
            involved_contract TEXT, contract_unit TEXT,
            apply_time TEXT, start_time TEXT, end_time TEXT,
            site_leader TEXT, guard TEXT, operator TEXT,
            discloser TEXT, discloser_to TEXT,
            site_desc TEXT,  -- 作业现场情况说明
            structure TEXT, nature TEXT, well TEXT, site_env TEXT,
            measures TEXT, other_measures TEXT,
            status TEXT, applicant_user TEXT, applicant_dept TEXT,
            created_at TEXT DEFAULT (datetime('now','localtime')),
            dept_by TEXT, dept_at TEXT, dept_remark TEXT,
            safety_by TEXT, safety_at TEXT, safety_remark TEXT,
            director_by TEXT, director_at TEXT, director_remark TEXT,
            fg_by TEXT, fg_at TEXT, fg_remark TEXT,
            completed_at TEXT
        )''')
        # ---- 表2 作业票 ----
        conn.execute('''CREATE TABLE IF NOT EXISTS confined_ticket (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            work_no TEXT, project_no TEXT,
            apply_dept TEXT, place TEXT, name TEXT,
            applicant TEXT, work_content TEXT, work_unit TEXT,
            start_time TEXT, end_time TEXT, analysis_time TEXT,
            leader TEXT, guard TEXT, operator TEXT,
            related_ticket TEXT, hazard TEXT,
            measures TEXT, other_measures TEXT,
            discloser TEXT, discloser_to TEXT,
            status TEXT, applicant_user TEXT, applicant_dept TEXT,
            created_at TEXT DEFAULT (datetime('now','localtime')),
            dept_by TEXT, dept_at TEXT, dept_remark TEXT,
            safety_by TEXT, safety_at TEXT, safety_remark TEXT,
            director_by TEXT, director_at TEXT, director_remark TEXT,
            fg_by TEXT, fg_at TEXT, fg_remark TEXT,
            completed_at TEXT
        )''')
        # ---- 表3 气体检测记录 ----
        conn.execute('''CREATE TABLE IF NOT EXISTS confined_gas (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            work_no TEXT, work_place TEXT, work_time TEXT,
            detector TEXT, 检测人 TEXT, 作业时间 TEXT,
            rows TEXT,  -- JSON 数组 [{time,pos,h2s,co,combustible,o2,judge}]
            status TEXT DEFAULT 'recorded',
            created_at TEXT DEFAULT (datetime('now','localtime'))
        )''')
        conn.commit()
        conn.close()
    except Exception:
        pass
_ensure_tables()


# ============ 单页三表合一（总览入口） ============
@app.route('/confined')
def confined_home():
    if not session.get('user_id'):
        return redirect(url_for('login'))
    u = session.get('username', '')
    conn = get_db()
    ur = conn.execute("SELECT display_name, dept FROM users WHERE username=?", (u,)).fetchone()
    conn.close()
    disp = ur['display_name'] if ur else u
    dept = ur['dept'] if ur and ur['dept'] else ''
    try:
        m = re.match(r'^[\u4e00-\u9fa5]{2,}', dept)
        if m: dept = m.group(0)
    except: pass
    return render_template('confined_combined.html', disp=disp, dept=dept,
                           night=is_night_now(),
                           appr_measures=APPR_MEASURES_DEF,
                           tick_measures=TICKET_MEASURES_DEF,
                           hazards=HAZARD_OPTIONS)


@app.route('/confined/create', methods=['POST'])
def confined_create():
    """单页三表合一：一次提交建三张票（审批表/作业票/气体检测），共享作业编号"""
    if not session.get('user_id'):
        return jsonify({'ok': False, 'error': '未登录'}), 401
    u = session.get('username', '')
    f = request.form
    conn = get_db()
    ur = conn.execute("SELECT display_name, dept FROM users WHERE username=?", (u,)).fetchone()
    disp = ur['display_name'] if ur else u
    dept_raw = ur['dept'] if ur and ur['dept'] else ''
    m = re.match(r'^[\u4e00-\u9fa5]{2,}', dept_raw or '')
    applicant_dept = m.group(0) if m else (dept_raw or '')
    # 统一作业编号
    work_no = (f.get('a_work_no') or f.get('t_work_no') or f.get('g_work_no') or f.get('work_no') or '').strip() or _gen_no('YXSP')

    # ---- 表1 审批表 ----
    a_measures = []
    for i, txt in enumerate(APPR_MEASURES_DEF, 1):
        v = f.get(f'a_m_{i}') or ''
        if v == '1': involved = 1
        elif v == '0': involved = 0
        else: involved = -1
        if i == 11:
            a_measures.append({'idx': i, 'text': txt, 'involved': 2, 'value': (f.get('a_other_measures') or '').strip()})
        else:
            a_measures.append({'idx': i, 'text': txt, 'involved': involved})
    # ---- 表2 作业票 ----
    t_measures = []
    for i, txt in enumerate(TICKET_MEASURES_DEF, 1):
        v = f.get(f't_m_{i}') or ''
        if v == '1': involved = 1
        elif v == '0': involved = 0
        else: involved = -1
        if i == 11:
            t_measures.append({'idx': i, 'text': txt, 'involved': 2, 'value': (f.get('t_other_measures') or '').strip()})
        else:
            t_measures.append({'idx': i, 'text': txt, 'involved': involved})
    # ---- 表3 气体检测 ----
    gas_rows = []
    times = f.getlist('g_t_time'); positions = f.getlist('g_t_pos')
    h2s = f.getlist('g_t_h2s'); co = f.getlist('g_t_co'); comb = f.getlist('g_t_comb'); o2 = f.getlist('g_t_o2'); judge = f.getlist('g_t_judge')
    for i in range(len(times)):
        gas_rows.append({'time': times[i], 'pos': positions[i] if i < len(positions) else '',
                         'h2s': h2s[i] if i < len(h2s) else '', 'co': co[i] if i < len(co) else '',
                         'comb': comb[i] if i < len(comb) else '', 'o2': o2[i] if i < len(o2) else '',
                         'judge': judge[i] if i < len(judge) else ''})
    try:
        # 审批表
        cur = conn.execute('''INSERT INTO confined_appr
            (work_no, project_no, apply_dept, work_place, work_name, work_content, work_unit,
             involved_contract, contract_unit, apply_time, start_time, end_time, site_leader, guard,
             operator, discloser, discloser_to, structure, nature, well, site_env,
             measures, other_measures, applicant_user, applicant_dept, status)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
            (work_no, (f.get('a_project_no') or f.get('t_project_no') or '').strip(),
             (f.get('a_apply_dept') or '').strip(),
             (f.get('a_work_place') or '').strip(), (f.get('a_work_name') or '').strip(),
             (f.get('a_work_content') or '').strip(), (f.get('a_work_unit') or '').strip(),
             (f.get('a_involved') or '').strip(), (f.get('a_contract_unit') or '').strip(),
             (f.get('a_apply_time') or '').strip(), (f.get('a_start_time') or '').strip(),
             (f.get('a_end_time') or '').strip(), (f.get('a_site_leader') or '').strip(),
             (f.get('a_guard') or '').strip(), (f.get('a_operator') or '').strip() or disp,
             (f.get('a_discloser') or '').strip() or disp, (f.get('a_discloser_to') or '').strip(),
             (f.get('a_structure') or '').strip(), (f.get('a_nature') or '').strip(),
             (f.get('a_well') or '').strip(), (f.get('a_site_env') or '').strip(),
             json.dumps(a_measures, ensure_ascii=False), (f.get('a_other_measures') or '').strip(),
             u, applicant_dept, 'pending'))
        appr_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        # 作业票
        cur = conn.execute('''INSERT INTO confined_ticket
            (work_no, project_no, apply_dept, place, name, applicant, work_content, work_unit,
             start_time, end_time, analysis_time, leader, guard, operator, related_ticket,
             hazard, measures, other_measures, discloser, discloser_to,
             applicant_user, applicant_dept, status)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
            (work_no, (f.get('t_project_no') or f.get('a_project_no') or '').strip(),
             (f.get('t_apply_dept') or '').strip(),
             (f.get('t_place') or f.get('a_work_place') or '').strip(),
             (f.get('t_name') or f.get('a_work_name') or '').strip(), disp,
             (f.get('t_work_content') or f.get('a_work_content') or '').strip(),
             (f.get('t_work_unit') or f.get('a_work_unit') or '').strip(),
             (f.get('t_start_time') or f.get('a_start_time') or '').strip(),
             (f.get('t_end_time') or f.get('a_end_time') or '').strip(),
             (f.get('t_analysis_time') or '').strip(), (f.get('t_leader') or '').strip(),
             (f.get('t_guard') or f.get('a_guard') or '').strip(),
             (f.get('t_operator') or f.get('a_operator') or '').strip() or disp,
             (f.get('t_related_ticket') or '').strip(), (f.get('t_hazard') or '').strip(),
             json.dumps(t_measures, ensure_ascii=False), (f.get('t_other_measures') or '').strip(),
             (f.get('t_discloser') or f.get('a_discloser') or '').strip() or disp,
             (f.get('t_discloser_to') or f.get('a_discloser_to') or '').strip(),
             u, applicant_dept, 'pending'))
        conn.commit()
        tick_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        # 气体检测
        conn.execute("INSERT INTO confined_gas (work_no, work_place, work_time, detector, rows) VALUES (?,?,?,?,?)",
                     (work_no, (f.get('g_work_place') or f.get('a_work_place') or '').strip(),
                      (f.get('g_work_time') or '').strip(),
                      (f.get('g_detector') or '').strip() or disp,
                      json.dumps(gas_rows, ensure_ascii=False)))
        conn.commit()
        gas_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        conn.close()
        try:
            from core import push_notify_to
            for rv in _all_dept_head_users():
                push_notify_to(rv, 'hotwork', f'新有限空间作业 {work_no}', f'{disp} 提交有限空间作业三张表，请审批', '/confined/appr')
        except: pass
        return jsonify({'ok': True, 'id': tick_id, 'appr_id': appr_id, 'gas_id': gas_id})
    except Exception as e:
        conn.close()
        return jsonify({'ok': False, 'error': str(e)}), 500



# ============ 表1 作业审批表 ============
@app.route('/confined/appr')
def confined_appr_list():
    if not session.get('user_id'):
        return redirect(url_for('login'))
    u = session.get('username', '')
    tab = request.args.get('tab', 'all')
    conn = get_db()
    my_cnt = conn.execute("SELECT COUNT(*) FROM confined_appr WHERE applicant_user=?", (u,)).fetchone()[0]
    if tab == 'my':
        rows = conn.execute("SELECT * FROM confined_appr WHERE applicant_user=? ORDER BY id DESC", (u,)).fetchall()
    elif tab == 'pending':
        if _is_dept_head(u):
            rows = conn.execute("SELECT * FROM confined_appr WHERE status='pending' ORDER BY id DESC").fetchall()
        elif _is_user7(u):
            rows = conn.execute("SELECT * FROM confined_appr WHERE status='dept_passed' ORDER BY id DESC").fetchall()
        elif _is_director(u):
            rows = conn.execute("SELECT * FROM confined_appr WHERE status='user7_passed' ORDER BY id DESC").fetchall()
        elif _is_fg(u):
            rows = conn.execute("SELECT * FROM confined_appr WHERE status='head_passed' ORDER BY id DESC").fetchall()
        else:
            rows = []
    else:
        if _is_safety(u) or _is_final(u) or _is_director(u) or _is_fg(u):
            rows = conn.execute("SELECT * FROM confined_appr ORDER BY id DESC LIMIT 100").fetchall()
        else:
            rows = conn.execute("SELECT * FROM confined_appr WHERE applicant_user=? ORDER BY id DESC", (u,)).fetchall()
    conn.close()
    return render_template('confined_appr_list.html', rows=rows, tab=tab, my_cnt=my_cnt,
                           status_map=STATUS_MAP, night=is_night_now(),
                           is_dept_head=_is_dept_head(u), is_user7=_is_user7(u),
                           is_director=_is_director(u), is_fg=_is_fg(u),
                           is_safety=_is_safety(u), is_final=_is_final(u))


@app.route('/confined/appr/new')
def confined_appr_new():
    if not session.get('user_id'):
        return redirect(url_for('login'))
    u = session.get('username', '')
    conn = get_db()
    ur = conn.execute("SELECT display_name, dept FROM users WHERE username=?", (u,)).fetchone()
    conn.close()
    disp = ur['display_name'] if ur else u
    dept = ur['dept'] if ur and ur['dept'] else ''
    try:
        m = re.match(r'^[\u4e00-\u9fa5]{2,}', dept)
        if m: dept = m.group(0)
    except: pass
    return render_template('confined_appr_form.html', disp=disp, dept=dept,
                           night=is_night_now(), measures=APPR_MEASURES_DEF)


@app.route('/confined/appr/create', methods=['POST'])
def confined_appr_create():
    if not session.get('user_id'):
        return jsonify({'ok': False, 'error': '未登录'}), 401
    u = session.get('username', '')
    f = request.form
    measures = []
    for i, txt in enumerate(APPR_MEASURES_DEF, 1):
        v = f.get(f'm_{i}') or ''
        if v == '1': involved = 1
        elif v == '0': involved = 0
        else: involved = -1
        if i == 11:
            measures.append({'idx': i, 'text': txt, 'involved': 2, 'value': (f.get('other_measures') or '').strip()})
        else:
            measures.append({'idx': i, 'text': txt, 'involved': involved})
    work_no = (f.get('work_no') or '').strip() or _gen_no('YXSP')
    conn = get_db()
    ur = conn.execute("SELECT display_name, dept FROM users WHERE username=?", (u,)).fetchone()
    disp = ur['display_name'] if ur else u
    dept_raw = ur['dept'] if ur and ur['dept'] else ''
    m = re.match(r'^[\u4e00-\u9fa5]{2,}', dept_raw or '')
    applicant_dept = m.group(0) if m else (dept_raw or '')
    try:
        conn.execute('''INSERT INTO confined_appr
            (work_no, project_no, apply_dept, work_place, work_name, work_content, work_unit,
             involved_contract, contract_unit, apply_time, start_time, end_time, site_leader, guard,
             operator, discloser, discloser_to, structure, nature, welljack, site_env,
             measures, other_measures, applicant_user, applicant_dept, status)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
            (work_no, f.get('project_no', '').strip(), f.get('apply_dept', '').strip(),
             f.get('work_place', '').strip(), f.get('work_name', '').strip(),
             f.get('work_content', '').strip(), f.get('work_unit', '').strip(),
             f.get('involved', '').strip(), f.get('contract_unit', '').strip(),
             f.get('apply_time', '').strip(), f.get('start_time', '').strip(),
             f.get('end_time', '').strip(), f.get('site_leader', '').strip(),
             f.get('guard', '').strip(), f.get('operator', '').strip() or disp,
             f.get('discloser', '').strip() or disp, f.get('discloser_to', '').strip(),
             f.get('structure', '').strip(), f.get('nature', '').strip(),
             f.get('well', '').strip(), f.get('site_env', '').strip(),
             json.dumps(measures, ensure_ascii=False), f.get('other_measures', '').strip(),
             u, applicant_dept, 'pending'))
        conn.commit()
        nid = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        conn.close()
        try:
            from core import push_notify_to
            for rv in _all_dept_head_users():
                push_notify_to(rv, 'hotwork', f'新有限空间审批表 {work_no}', f'{disp} 提交有限空间作业审批表，请审批', '/confined/appr')
        except: pass
        return jsonify({'ok': True, 'id': nid})
    except Exception as e:
        conn.close()
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/confined/appr/<int:tid>')
def confined_appr_detail(tid):
    if not session.get('user_id'):
        return redirect(url_for('login'))
    u = session.get('username', '')
    conn = get_db()
    row = conn.execute("SELECT * FROM confined_appr WHERE id=?", (tid,)).fetchone()
    conn.close()
    if not row: return "不存在", 404
    measures = []
    try: measures = json.loads(row['measures'] or '[]')
    except: measures = []
    can_dept = _is_dept_head(u) and row['status'] == 'pending'
    can_user7 = _is_user7(u) and row['status'] == 'dept_passed'
    can_director = _is_director(u) and row['status'] == 'user7_passed'
    can_fg = _is_fg(u) and row['status'] == 'head_passed'
    can_complete = row['applicant_user'] == u and row['status'] == 'approved'
    is_owner = row['applicant_user'] == u
    return render_template('confined_appr_detail.html', r=row, measures=measures,
                           can_dept=can_dept, can_user7=can_user7,
                           can_director=can_director, can_fg=can_fg, can_complete=can_complete,
                           is_owner=is_owner, status_map=STATUS_MAP, night=is_night_now())


@app.route('/confined/appr/<int:tid>/dept', methods=['POST'])
def confined_appr_dept(tid):
    return _confined_appr_step(tid, 'pending', 'dept_passed', 'dept_by', 'dept_at', 'dept_remark', _is_dept_head)


@app.route('/confined/appr/<int:tid>/safety', methods=['POST'])
def confined_appr_safety(tid):
    return _confined_appr_step(tid, 'dept_passed', 'user7_passed', 'safety_by', 'safety_at', 'safety_remark', _is_user7)


@app.route('/confined/appr/<int:tid>/director', methods=['POST'])
def confined_appr_director(tid):
    return _confined_appr_step(tid, 'user7_passed', 'head_passed', 'director_by', 'director_at', 'director_remark', _is_director)


@app.route('/confined/appr/<int:tid>/fg', methods=['POST'])
def confined_appr_fg(tid):
    return _confined_appr_step(tid, 'head_passed', 'approved', 'fg_by', 'fg_at', 'fg_remark', _is_fg)


@app.route('/confined/appr/<int:tid>/complete', methods=['POST'])
def confined_appr_complete(tid):
    return _confined_this_complete('confined_appr', tid, 'approved')


# ============ 表2 作业票 ============
@app.route('/confined/ticket')
def confined_ticket_list():
    if not session.get('user_id'):
        return redirect(url_for('login'))
    u = session.get('username', '')
    tab = request.args.get('tab', 'all')
    conn = get_db()
    my_cnt = conn.execute("SELECT COUNT(*) FROM confined_ticket WHERE applicant_user=?", (u,)).fetchone()[0]
    if tab == 'my':
        rows = conn.execute("SELECT * FROM confined_ticket WHERE applicant_user=? ORDER BY id DESC", (u,)).fetchall()
    elif tab == 'pending':
        if _is_dept_head(u):
            rows = conn.execute("SELECT * FROM confined_ticket WHERE status='pending' ORDER BY id DESC").fetchall()
        elif _is_user7(u):
            rows = conn.execute("SELECT * FROM confined_ticket WHERE status='dept_passed' ORDER BY id DESC").fetchall()
        elif _is_director(u):
            rows = conn.execute("SELECT * FROM confined_ticket WHERE status='user7_passed' ORDER BY id DESC").fetchall()
        else:
            rows = []
    else:
        if _is_safety(u) or _is_final(u) or _is_director(u):
            rows = conn.execute("SELECT * FROM confined_ticket ORDER BY id DESC LIMIT 100").fetchall()
        else:
            rows = conn.execute("SELECT * FROM confined_ticket WHERE applicant_user=? ORDER BY id DESC", (u,)).fetchall()
    conn.close()
    return render_template('confined_ticket_list.html', rows=rows, tab=tab, my_cnt=my_cnt,
                           status_map=STATUS_MAP, night=is_night_now(),
                           is_dept_head=_is_dept_head(u), is_user7=_is_user7(u),
                           is_director=_is_director(u), is_safety=_is_safety(u), is_final=_is_final(u))


@app.route('/confined/ticket/new')
def confined_ticket_new():
    if not session.get('user_id'):
        return redirect(url_for('login'))
    u = session.get('username', '')
    conn = get_db()
    ur = conn.execute("SELECT display_name, dept FROM users WHERE username=?", (u,)).fetchone()
    conn.close()
    disp = ur['display_name'] if ur else u
    dept = ur['dept'] if ur and ur['dept'] else ''
    try:
        m = re.match(r'^[\u4e00-\u9fa5]{2,}', dept)
        if m: dept = m.group(0)
    except: pass
    return render_template('confined_ticket_form.html', disp=disp, dept=dept,
                           night=is_night_now(), measures=TICKET_MEASURES_DEF,
                           hazards=HAZARD_OPTIONS)


@app.route('/confined/ticket/create', methods=['POST'])
def confined_ticket_create():
    if not session.get('user_id'):
        return jsonify({'ok': False, 'error': '未登录'}), 401
    u = session.get('username', '')
    f = request.form
    measures = []
    for i, txt in enumerate(TICKET_MEASURES_DEF, 1):
        v = f.get(f'm_{i}') or ''
        if v == '1': involved = 1
        elif v == '0': involved = 0
        else: involved = -1
        if i == 11:
            measures.append({'idx': i, 'text': txt, 'involved': 2, 'value': (f.get('other_measures') or '').strip()})
        else:
            measures.append({'idx': i, 'text': txt, 'involved': involved})
    work_no = (f.get('work_no') or '').strip() or _gen_no('YXSP')
    conn = get_db()
    ur = conn.execute("SELECT display_name, dept FROM users WHERE username=?", (u,)).fetchone()
    disp = ur['display_name'] if ur else u
    dept_raw = ur['dept'] if ur and ur['dept'] else ''
    m = re.match(r'^[\u4e00-\u9fa5]{2,}', dept_raw or '')
    applicant_dept = m.group(0) if m else (dept_raw or '')
    try:
        conn.execute("""INSERT INTO confined_ticket
            (work_no, project_no, apply_dept, place, name, applicant, work_content, work_unit,
             start_time, end_time, analysis_time, leader, guard, operator, related_ticket,
             hazard, measures, other_measures, discloser, discloser_to,
             applicant_user, applicant_dept, status)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (work_no, f.get('project_no', '').strip(), f.get('apply_dept', '').strip(),
             f.get('place', '').strip(), f.get('name', '').strip(), disp,
             f.get('work_content', '').strip(), f.get('work_unit', '').strip(),
             f.get('start_time', '').strip(), f.get('end_time', '').strip(),
             f.get('analysis_time', '').strip(), f.get('leader', '').strip(),
             f.get('guard', '').strip(), f.get('operator', '').strip() or disp,
             f.get('related_ticket', '').strip(), f.get('hazard', '').strip(),
             json.dumps(measures, ensure_ascii=False), f.get('other_measures', '').strip(),
             f.get('discloser', '').strip() or disp, f.get('discloser_to', '').strip(),
             u, applicant_dept, 'pending'))
        conn.commit()
        nid = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        conn.close()
        return jsonify({'ok': True, 'id': nid})
    except Exception as e:
        conn.close()
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/confined/ticket/<int:tid>')
def confined_ticket_detail(tid):
    if not session.get('user_id'):
        return redirect(url_for('login'))
    u = session.get('username', '')
    conn = get_db()
    row = conn.execute("SELECT * FROM confined_ticket WHERE id=?", (tid,)).fetchone()
    conn.close()
    if not row: return "不存在", 404
    measures = []
    try: measures = json.loads(row['measures'] or '[]')
    except: measures = []
    can_dept = _is_dept_head(u) and row['status'] == 'pending'
    can_user7 = _is_user7(u) and row['status'] == 'dept_passed'
    can_director = _is_director(u) and row['status'] == 'user7_passed'
    can_complete = row['applicant_user'] == u and row['status'] == 'approved'
    is_owner = row['applicant_user'] == u
    return render_template('confined_ticket_detail.html', r=row, measures=measures,
                           can_dept=can_dept, can_user7=can_user7,
                           can_director=can_director, can_complete=can_complete,
                           is_owner=is_owner, status_map=STATUS_MAP, night=is_night_now())


@app.route('/confined/ticket/<int:tid>/dept', methods=['POST'])
def confined_ticket_dept(tid):
    return _confined_ticket_step(tid, 'pending', 'dept_passed', 'dept_by', 'dept_at', 'dept_remark', _is_dept_head)


@app.route('/confined/ticket/<int:tid>/safety', methods=['POST'])
def confined_ticket_safety(tid):
    return _confined_ticket_step(tid, 'dept_passed', 'user7_passed', 'safety_by', 'safety_at', 'safety_remark', _is_user7)


@app.route('/confined/ticket/<int:tid>/director', methods=['POST'])
def confined_ticket_director(tid):
    return _confined_ticket_step(tid, 'user7_passed', 'approved', 'director_by', 'director_at', 'director_remark', _is_director)


@app.route('/confined/ticket/<int:tid>/complete', methods=['POST'])
def confined_ticket_complete(tid):
    return _confined_this_complete('confined_ticket', tid, 'approved')


# ============ 表3 气体检测记录 ============
@app.route('/confined/gas')
def confined_gas_list():
    if not session.get('user_id'):
        return redirect(url_for('login'))
    u = session.get('username', '')
    conn = get_db()
    rows = conn.execute("SELECT * FROM confined_gas ORDER BY id DESC LIMIT 100").fetchall()
    conn.close()
    return render_template('confined_gas_list.html', rows=rows, night=is_night_now())


@app.route('/confined/gas/new')
def confined_gas_new():
    if not session.get('user_id'):
        return redirect(url_for('login'))
    u = session.get('username', '')
    conn = get_db()
    ur = conn.execute("SELECT display_name FROM users WHERE username=?", (u,)).fetchone()
    conn.close()
    disp = ur['display_name'] if ur else u
    return render_template('confined_gas_form.html', disp=disp, night=is_night_now())


@app.route('/confined/gas/create', methods=['POST'])
def confined_gas_create():
    if not session.get('user_id'):
        return jsonify({'ok': False, 'error': '未登录'}), 401
    u = session.get('username', '')
    f = request.form
    rows = []
    times = f.getlist('t_time'); positions = f.getlist('t_pos')
    h2s = f.getlist('t_h2s'); co = f.getlist('t_co'); comb = f.getlist('t_comb'); o2 = f.getlist('t_o2'); judge = f.getlist('t_judge')
    for i in range(len(times)):
        rows.append({'time': times[i], 'pos': positions[i] if i < len(positions) else '',
                     'h2s': h2s[i] if i < len(h2s) else '', 'co': co[i] if i < len(co) else '',
                     'comb': comb[i] if i < len(comb) else '', 'o2': o2[i] if i < len(o2) else '',
                     'judge': judge[i] if i < len(judge) else ''})
    conn = get_db()
    work_no = (f.get('work_no') or '').strip() or _gen_no('YXQC')
    try:
        conn.execute("INSERT INTO confined_gas (work_no, work_place, work_time, detector, rows) VALUES (?,?,?,?,?)",
                     (work_no, f.get('work_place', '').strip(), f.get('work_time', '').strip(),
                      f.get('detector', '').strip(), json.dumps(rows, ensure_ascii=False)))
        conn.commit()
        nid = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        conn.close()
        return jsonify({'ok': True, 'id': nid})
    except Exception as e:
        conn.close()
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/confined/gas/<int:tid>')
def confined_gas_detail(tid):
    if not session.get('user_id'):
        return redirect(url_for('login'))
    conn = get_db()
    row = conn.execute("SELECT * FROM confined_gas WHERE id=?", (tid,)).fetchone()
    conn.close()
    if not row: return "不存在", 404
    rows = []
    try: rows = json.loads(row['rows'] or '[]')
    except: rows = []
    return render_template('confined_gas_detail.html', r=row, rows=rows, night=is_night_now())


# ============ 通用审批动作（表1/表2） ============
def _guard_step(table, tid, from_st, perm):
    if not session.get('user_id'): return jsonify({'ok': False}), 401
    u = session.get('username', '')
    if not perm(u): return jsonify({'ok': False, 'error': '无权限'}), 403
    data = request.get_json(silent=True) or {}
    if not data: data = request.form or {}
    action = data.get('action'); remark = (data.get('remark') or '').strip()
    conn = get_db()
    row = conn.execute("SELECT * FROM %s WHERE id=?" % table, (tid,)).fetchone()
    if not row or row['status'] != from_status:
        conn.close(); return jsonify({'ok': False, 'error': '状态已变更'}), 400
    if row['applicant_user'] == u:
        conn.close(); return jsonify({'ok': False, 'error': '不能审批自己提交的票'}), 403
    return conn, row, u, action, remark


def _confined_appr_step(tid, from_status, to_status, by_col, at_col, remark_col, perm):
    if not session.get('user_id'): return jsonify({'ok': False}), 401
    u = session.get('username', '')
    if not perm(u): return jsonify({'ok': False, 'error': '无权限'}), 403
    data = request.get_json(silent=True) or {}
    if not data: data = request.form or {}
    action = data.get('action'); remark = (data.get('remark') or '').strip()
    if action not in ('approve', 'reject'):
        return jsonify(ok=False, error='请选择同意或驳回'), 400
    conn = get_db()
    conn.execute('BEGIN IMMEDIATE')
    row = conn.execute("SELECT * FROM confined_appr WHERE id=?", (tid,)).fetchone()
    if not row or row['status'] != from_status:
        conn.close(); return jsonify({'ok': False, 'error': '状态已变更'}), 400
    if row['applicant_user'] == u:
        conn.close(); return jsonify({'ok': False, 'error': '不能审批自己提交的'}), 400
    if action == 'approve':
        conn.execute("UPDATE confined_appr SET status=?, %s=?, %s=datetime('now','localtime'), %s=? WHERE id=?"
                     % (by_col, at_col, remark_col), (to_status, u, remark or '同意', tid))
    else:
        conn.execute("UPDATE confined_appr SET status='rejected', %s=?, %s=datetime('now','localtime'), %s=? WHERE id=?"
                     % (by_col, at_col, remark_col), (u, remark, tid))
    conn.commit(); conn.close()
    return jsonify({'ok': True})


def _confined_ticket_step(tid, from_status, to_status, by_col, at_col, remark_col, perm):
    if not session.get('user_id'): return jsonify({'ok': False}), 401
    u = session.get('username', '')
    if not perm(u): return jsonify({'ok': False, 'error': '无权限'}), 403
    data = request.get_json(silent=True) or {}
    if not data: data = request.form or {}
    action = data.get('action'); remark = (data.get('remark') or '').strip()
    if action not in ('approve', 'reject'):
        return jsonify(ok=False, error='请选择同意或驳回'), 400
    conn = get_db()
    conn.execute('BEGIN IMMEDIATE')
    row = conn.execute("SELECT * FROM confined_ticket WHERE id=?", (tid,)).fetchone()
    if not row or row['status'] != from_status:
        conn.close(); return jsonify({'ok': False, 'error': '状态已变更'}), 400
    if row['applicant_user'] == u:
        conn.close(); return jsonify({'ok': False, 'error': '不能审批自己提交的'}), 400
    if action == 'approve':
        conn.execute("UPDATE confined_ticket SET status=?, %s=?, %s=datetime('now','localtime'), %s=? WHERE id=?"
                     % (by_col, at_col, remark_col), (to_status, u, remark or '同意', tid))
    else:
        conn.execute("UPDATE confined_ticket SET status='rejected', %s=?, %s=datetime('now','localtime'), %s=? WHERE id=?"
                     % (by_col, at_col, remark_col), (u, remark, tid))
    conn.commit(); conn.close()
    return jsonify({'ok': True})


def _confined_this_complete(table, tid, from_status):
    if not session.get('user_id'): return jsonify({'ok': False}), 401
    u = session.get('username', '')
    conn = get_db()
    conn.execute('BEGIN IMMEDIATE')
    row = conn.execute("SELECT * FROM %s WHERE id=?" % table, (tid,)).fetchone()
    if not row or row['applicant_user'] != u or row['status'] != from_status:
        conn.close(); return jsonify({'ok': False, 'error': '无权限或状态不对'}), 400
    conn.execute("UPDATE %s SET status='completed', completed_at=datetime('now','localtime') WHERE id=?" % table, (tid,))
    conn.commit(); conn.close()
    return jsonify({'ok': True})

