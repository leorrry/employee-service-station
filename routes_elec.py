 
# -*- coding: utf-8 -*-
"""临时用电安全作业票（2026.8.23 业务方新建 5 类票第一张）
审批流 5 步（按 Word 原件）：科室安全员→安全部负责人(安监)→工程科长→安全总监李四→完工验收
状态机：
  pending         待科室安全员审批
  dept_passed     待安监(安全部负责人)审批
  user7_passed  待科长审批
  head_passed     待安全总监(李四)审批
  director_passed 待完工验收
  completed       已完工
  rejected        已驳回
"""
import json, re
from datetime import datetime
from flask import request, session, redirect, url_for, jsonify, render_template
from core import app, get_db, is_night_now
import approval_engine as AE
# 复用动火票角色配置，保证科室安全员/科长/安全部负责人一致
from routes_hotwork import (
    SAFETY_REVIEWERS, FINAL_REVIEWERS, SAFETY_LEAD,
    DEPT_SAFETY_REVIEWERS, DEPT_HEAD_REVIEWERS,
    _all_dept_safety_users, _all_dept_head_users,
    _is_dept_safety, _is_user7, _is_dept_head,
    _is_safety, _is_final,
)

# 安全总监（新增审批档位）
DIRECTOR = 'user5'          # 李四
DIRECTOR_NAME = '李四'

# 电票12条安全措施（照 Word 原件）
ELEC_MEASURES_DEF = [
    "作业人员持有电工作业操作证",
    "在防爆场所使用的临时电源、元器件和线路达到相应的防爆等级要求",
    "临时用电的单相和混用线路要求按照TN-S三相五线制方式接线",
    "临时用电线路如架高敷设，在作业现场敷设高度应不低于2.5m,跨越道路高度应不低于5m",
    "临时用电线路如沿墙面或地面敷设，已沿建筑物墙体根部敷设，穿越道路或其他易受机械损伤的区域，已釆取防机械损伤的措施；在电缆敷设路径附近，已釆取防止火花损伤电缆的措施",
    "临时用电线路架空进线未采用裸线，未在树或脚手架上架设",
    "暗管埋设及地下电缆线路设有“走向标志”和“安全标志”，电缆埋深大于 0.7m",
    "现场临时用配电盘、箱有防雨措施，并可靠接地",
    "临时用电设施有漏电保护器，移动工具、手持工具已采取防漏电的安全措施 “一机一闸一保护”",
    "上级开关已断电、加锁，并挂安全警示标牌；用电设备、线路容量、负荷符合要求",
    "其他相关特殊作业已办理相应安全作业票",
    "其他安全措施：有就按实写，没有就写无",
]

STATUS_MAP = {
    'pending': '待科室安全员审批',
    'dept_passed': '待安监(安全部负责人)审批',
    'safety_passed': '待科长审批',
    'user7_passed': '待科长审批',
    'head_passed': '待安全总监(李四)审批',
    'director_passed': '待完工验收',
    'approved': '已通过',
    'rejected': '已驳回',
    'completed': '已完工',
}

def _is_director(u): return u == DIRECTOR

def _gen_ticket_no():
    return "LD-" + datetime.now().strftime("%Y%m%d-%H%M%S")

# ---- 建表（模块导入时执行，幂等）----
def _ensure_elec_table():
    try:
        conn = get_db()
        conn.execute('''CREATE TABLE IF NOT EXISTS elec_tickets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ticket_no TEXT,
            project_no TEXT,
            apply_dept TEXT,
            eng_dept TEXT,
            applicant TEXT,
            worker TEXT,
            start_time TEXT,
            end_time TEXT,
            work_place TEXT,
            work_unit TEXT,
            power_point TEXT,
            work_voltage TEXT,
            equip_power TEXT,
            guard TEXT,
            operator TEXT,
            cert_no TEXT,
            hazard TEXT,
            related_ticket TEXT,
            measures TEXT,
            other_measures TEXT,
            discloser TEXT,
            discloser_to TEXT,
            status TEXT,
            applicant_user TEXT,
            applicant_dept TEXT,
            created_at TEXT DEFAULT (datetime('now','localtime')),
            safety_by TEXT,
            safety_at TEXT,
            safety_remark TEXT,
            eng_by TEXT,
            eng_at TEXT,
            eng_remark TEXT,
            director_by TEXT,
            director_at TEXT,
            director_remark TEXT,
            completed_at TEXT
        )''')
        conn.commit()
        conn.close()
    except Exception:
        pass
_ensure_elec_table()



@app.route('/elec')
def elec_list():
    if not session.get('user_id'):
        return redirect(url_for('login'))
    u = session.get('username', '')
    tab = request.args.get('tab', 'all')
    conn = get_db()
    my_cnt = conn.execute("SELECT COUNT(*) FROM elec_tickets WHERE applicant_user=?", (u,)).fetchone()[0]
    pending_cnt = AE.count_pending(conn, 'elec_tickets', u, 'elec', level_col='', eng_col='eng_dept')

    if tab == 'my':
        rows = conn.execute("SELECT * FROM elec_tickets WHERE applicant_user=? ORDER BY id DESC", (u,)).fetchall()
    elif tab == 'pending':
        rows = AE.fetch_pending(conn, 'elec_tickets', u, 'elec', level_col='', eng_col='eng_dept')
    else:
        if _is_safety(u) or _is_final(u) or _is_director(u):
            rows = conn.execute("SELECT * FROM elec_tickets ORDER BY id DESC LIMIT 100").fetchall()
        else:
            rows = conn.execute("SELECT * FROM elec_tickets WHERE applicant_user=? ORDER BY id DESC", (u,)).fetchall()
    ur = conn.execute("SELECT display_name, dept FROM users WHERE username=?", (u,)).fetchone()
    disp = ur['display_name'] if ur else u
    dept = ur['dept'] if ur and ur['dept'] else ''
    try:
        m = re.match(r'^[\u4e00-\u9fa5]{2,}', dept)
        if m: dept = m.group(0)
    except: pass
    conn.close()
    return render_template('elec_list.html', rows=rows, tab=tab, my_cnt=my_cnt, pending_cnt=pending_cnt,
                           is_safety=_is_safety(u), is_final=_is_final(u), is_dept_safety=_is_dept_safety(u),
                           is_user7=_is_user7(u), is_dept_head=_is_dept_head(u),
                           is_any_reviewer=(u in AE._all_safety() or u in AE._all_head() or u==AE.SAFETY_LEAD or u==AE.DIRECTOR or u==AE.FENGGUAN or u==AE.SHEBEI), is_director=_is_director(u),
                           status_map=STATUS_MAP, night=is_night_now(),
                           disp=disp, dept=dept, measures=ELEC_MEASURES_DEF)


@app.route('/elec/new')
def elec_new():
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
    return render_template('elec_form.html', disp=disp, dept=dept, night=is_night_now(), measures=ELEC_MEASURES_DEF)



@app.route('/elec/create', methods=['POST'])
def elec_create():
    if not session.get('user_id'):
        return jsonify({'ok': False, 'error': '未登录'}), 401
    u = session.get('username', '')
    f = request.form
    measures = []
    for i, txt in enumerate(ELEC_MEASURES_DEF, 1):
        v = f.get(f'm_{i}') or ''
        if v == '1': involved = 1
        elif v == '0': involved = 0
        else: involved = -1
        if i == 12:
            other = (f.get('other_measures') or '').strip()
            measures.append({'idx': i, 'text': txt, 'involved': 2, 'value': other})
        else:
            measures.append({'idx': i, 'text': txt, 'involved': involved})
    ticket_no = (f.get('ticket_no') or '').strip() or _gen_ticket_no()
    conn = get_db()
    try:
        exist = conn.execute("SELECT id FROM elec_tickets WHERE ticket_no=?", (ticket_no,)).fetchone()
        if exist:
            ticket_no = _gen_ticket_no()
        ur = conn.execute("SELECT display_name, dept FROM users WHERE username=?", (u,)).fetchone()
        disp = ur['display_name'] if ur else u
        dept_raw = ur['dept'] if ur and ur['dept'] else ''
        m = re.match(r'^[\u4e00-\u9fa5]{2,}', dept_raw or '')
        applicant_dept = m.group(0) if m else (dept_raw or '')
        conn.execute('''INSERT INTO elec_tickets
            (ticket_no, project_no, apply_dept, eng_dept, applicant, worker, start_time, end_time,
             work_place, work_unit, power_point, work_voltage, equip_power, guard,
             operator, cert_no, hazard, related_ticket, measures, other_measures,
             discloser, discloser_to, applicant_user, applicant_dept, status)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
            (ticket_no, f.get('project_no', '').strip(), f.get('apply_dept', '').strip(),
             f.get('eng_dept', '').strip(), disp, f.get('worker', '').strip() or disp,
             f.get('start_time', '').strip(), f.get('end_time', '').strip(),
             f.get('work_place', '').strip(), f.get('work_unit', '').strip(),
              f.get('power_point', '').strip(), f.get('work_type', '').strip() or f.get('work_voltage', '').strip(),
              f.get('equip_power', '').strip(), f.get('power_guard', '').strip() or f.get('guard', '').strip(),
              f.get('operator', '').strip() or disp, f.get('cert_no', '').strip(),
              f.get('hazard', '').strip(), f.get('related_guard', '').strip() or f.get('related_ticket', '').strip(),
             json.dumps(measures, ensure_ascii=False), f.get('other_measures', '').strip(),
             f.get('discloser', '').strip() or disp, f.get('discloser_to', '').strip(),
             u, applicant_dept, 'pending'))
        conn.commit()
        nid = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        conn.close()
        try:
            from core import push_notify_to
            for reviewer in SAFETY_REVIEWERS:
                push_notify_to(reviewer, 'hotwork', f'新临时用电票 {ticket_no}', f'{disp} 提交临时用电作业票，请审批', '/elec')
        except: pass
        return jsonify({'ok': True, 'id': nid})
    except sqlite3.IntegrityError as e:
        conn.close()
        return jsonify({'ok': False, 'error': '票号重复，请重试'}), 400
    except Exception as e:
        conn.close()
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/elec/<int:tid>')
def elec_detail(tid):
    if not session.get('user_id'):
        return redirect(url_for('login'))
    u = session.get('username', '')
    conn = get_db()
    row = conn.execute("SELECT * FROM elec_tickets WHERE id=?", (tid,)).fetchone()
    conn.close()
    if not row: return "不存在", 404
    measures = []
    try: measures = json.loads(row['measures'] or '[]')
    except: measures = []
    can_approve, cur_label, is_final_state, cur_role = AE.detail_perms(u, row, 'elec', level_col='')
    can_complete = row['applicant_user']==u and row['status']=='approved'
    if row['status']=='completed':
        can_complete = False
    is_owner = row['applicant_user']==u
    is_reviewer = can_approve
    return render_template('elec_detail.html', r=row, measures=measures, can_approve=can_approve, cur_label=cur_label,
                           can_complete=can_complete, is_owner=is_owner, is_reviewer=is_reviewer,
                           status_map=STATUS_MAP, night=is_night_now())


@app.route('/elec/<int:tid>/export')
def elec_export(tid):
    if not session.get('user_id'):
        return redirect(url_for('login'))
    conn = get_db()
    row = conn.execute("SELECT * FROM elec_tickets WHERE id=?", (tid,)).fetchone()
    conn.close()
    if not row: return "不存在", 404
    import io
    from elec_export import build_export
    buf = io.BytesIO()
    build_export(dict(row), buf)
    buf.seek(0)
    from flask import Response
    fn = (row['ticket_no'] or ('elec_%d' % tid)) + '.docx'
    resp = Response(buf.getvalue(), mimetype='application/vnd.openxmlformats-officedocument.wordprocessingml.document')
    resp.headers['Content-Disposition'] = 'attachment; filename*=UTF-8\'\'%s' % fn
    return resp


@app.route('/elec/<int:tid>/dept', methods=['POST'])
def elec_dept(tid):
    if not session.get('user_id'): return jsonify({'ok': False}), 401
    u = session.get('username', '')
    is_dept = u in _all_dept_safety_users()
    if _all_dept_safety_users() and not is_dept:
        return jsonify({'ok': False, 'error': '无权限'}), 403
    if not _all_dept_safety_users():
        if not _is_safety(u):
            return jsonify({'ok': False, 'error': '无权限'}), 403
    data = request.get_json(silent=True) or {}
    if not data: data = request.form or {}
    action = data.get('action')
    remark = (data.get('remark') or '').strip()
    conn = get_db()
    row = conn.execute("SELECT * FROM elec_tickets WHERE id=?", (tid,)).fetchone()
    if not row or row['status'] != 'pending':
        conn.close(); return jsonify({'ok': False, 'error': '状态已变更'}), 400
    if row['applicant_user'] == u:
        conn.close(); return jsonify({'ok': False, 'error': '不能审批自己提交的票'}), 403
    if action == 'approve':
        conn.execute("UPDATE elec_tickets SET status='dept_passed', safety_by=?, safety_at=datetime('now','localtime'), safety_remark=? WHERE id=?", (u, remark or '同意', tid))
        conn.commit(); conn.close()
        return jsonify({'ok': True})
    else:
        conn.execute("UPDATE elec_tickets SET status='rejected', safety_by=?, safety_at=datetime('now','localtime'), safety_remark=? WHERE id=?", (u, remark, tid))
        conn.commit(); conn.close()
        return jsonify({'ok': True})


@app.route('/elec/<int:tid>/safety', methods=['POST'])
def elec_safety(tid):
    if not session.get('user_id'): return jsonify({'ok': False}), 401
    u = session.get('username', '')
    if not _is_user7(u): return jsonify({'ok': False, 'error': '无权限'}), 403
    data = request.get_json(silent=True) or {}
    if not data: data = request.form or {}
    action = data.get('action')
    remark = (data.get('remark') or '').strip()
    conn = get_db()
    row = conn.execute("SELECT * FROM elec_tickets WHERE id=?", (tid,)).fetchone()
    if not row or row['status'] not in ('dept_passed',):
        conn.close(); return jsonify({'ok': False, 'error': '状态已变更'}), 400
    if row['applicant_user'] == u:
        conn.close(); return jsonify({'ok': False, 'error': '不能审批自己提交的票'}), 403
    if action == 'approve':
        conn.execute("UPDATE elec_tickets SET status='safety_passed', final_by=?, final_at=datetime('now','localtime'), final_remark=? WHERE id=?", (u, remark or '同意', tid))
        conn.commit(); conn.close()
        return jsonify({'ok': True})
    else:
        conn.execute("UPDATE elec_tickets SET status='rejected', final_by=?, final_at=datetime('now','localtime'), final_remark=? WHERE id=?", (u, remark, tid))
        conn.commit(); conn.close()
        return jsonify({'ok': True})


@app.route('/elec/<int:tid>/eng', methods=['POST'])
def elec_eng(tid):
    if not session.get('user_id'): return jsonify({'ok': False}), 401
    u = session.get('username', '')
    if not (_is_dept_head(u) or (not _all_dept_head_users() and _is_final(u))): return jsonify({'ok': False, 'error': '无权限'}), 403
    data = request.get_json(silent=True) or {}
    if not data: data = request.form or {}
    action = data.get('action')
    remark = (data.get('remark') or '').strip()
    conn = get_db()
    row = conn.execute("SELECT * FROM elec_tickets WHERE id=?", (tid,)).fetchone()
    if not row or row['status'] not in ('safety_passed',):
        conn.close(); return jsonify({'ok': False, 'error': '状态已变更'}), 400
    if row['applicant_user'] == u:
        conn.close(); return jsonify({'ok': False, 'error': '不能审批自己提交的票'}), 403
    if action == 'approve':
        conn.execute("UPDATE elec_tickets SET status='head_passed', eng_by=?, eng_at=datetime('now','localtime'), eng_remark=? WHERE id=?", (u, remark or '同意', tid))
        conn.commit(); return jsonify({'ok': True})
    else:
        conn.execute("UPDATE elec_tickets SET status='rejected', eng_by=?, eng_at=datetime('now','localtime'), eng_remark=? WHERE id=?", (u, remark, tid))
        conn.commit(); return jsonify({'ok': True})


@app.route('/elec/<int:tid>/director', methods=['POST'])
def elec_director(tid):
    if not session.get('user_id'): return jsonify({'ok': False}), 401
    u = session.get('username', '')
    if not _is_director(u): return jsonify({'ok': False, 'error': '无权限'}), 403
    data = request.get_json(silent=True) or {}
    if not data: data = request.form or {}
    action = data.get('action')
    remark = (data.get('remark') or '').strip()
    conn = get_db()
    row = conn.execute("SELECT * FROM elec_tickets WHERE id=?", (tid,)).fetchone()
    if not row or row['status'] not in ('head_passed',):
        conn.close(); return jsonify({'ok': False, 'error': '状态已变更'}), 400
    if row['applicant_user'] == u:
        conn.close(); return jsonify({'ok': False, 'error': '不能审批自己提交的票'}), 403
    if action == 'approve':
        conn.execute("UPDATE elec_tickets SET status='director_passed', director_by=?, director_at=datetime('now','localtime'), director_remark=? WHERE id=?", (u, remark or '同意', tid))
        conn.commit(); return jsonify({'ok': True})
    else:
        conn.execute("UPDATE elec_tickets SET status='rejected', director_by=?, director_at=datetime('now','localtime'), director_remark=? WHERE id=?", (u, remark, tid))
        conn.commit(); return jsonify({'ok': True})


@app.route('/elec/<int:tid>/approve', methods=['POST'])
def elec_approve(tid):
    if not session.get('user_id'): return jsonify({'ok':False}),401
    u = session.get('username','')
    data = request.get_json(silent=True) or {}
    if not data: data = request.form or {}
    action = data.get('action'); remark = (data.get('remark') or '').strip()
    conn = get_db()
    ok, err = AE.run_approve(conn, 'elec_tickets', tid, u, action, remark, 'elec', level_col='', expected_step=data.get('step'))
    conn.close()
    if not ok: return jsonify({'ok':False,'error':err}),403
    return jsonify({'ok':True})


@app.route('/elec/<int:tid>/complete', methods=['POST'])
def elec_complete(tid):
    if not session.get('user_id'): return jsonify({'ok': False}), 401
    u = session.get('username', '')
    conn = get_db()
    row = conn.execute("SELECT * FROM elec_tickets WHERE id=?", (tid,)).fetchone()
    if not row or row['applicant_user'] != u or row['status'] not in ('director_passed',):
        conn.close(); return jsonify({'ok': False, 'error': '无权限或状态不对'}), 400
    conn.execute("UPDATE elec_tickets SET status='completed', completed_at=datetime('now','localtime') WHERE id=?", (tid,))
    conn.commit(); conn.close()
    return jsonify({'ok': True})


@app.route('/api/elec/pending_count')
def elec_pending_count():
    if not session.get('user_id'): return jsonify({'ok': False}), 401
    u = session.get('username', '')
    conn = get_db()
    c = 0
    if _is_dept_safety(u) or (not _all_dept_safety_users() and _is_user7(u)):
        c += conn.execute("SELECT COUNT(*) FROM elec_tickets WHERE status='pending'").fetchone()[0]
    if _is_user7(u):
        c += conn.execute("SELECT COUNT(*) FROM elec_tickets WHERE status='dept_passed'").fetchone()[0]
    if _is_dept_head(u) or (not _all_dept_head_users() and _is_final(u)):
        c += conn.execute("SELECT COUNT(*) FROM elec_tickets WHERE status='safety_passed'").fetchone()[0]
    if _is_director(u):
        c += conn.execute("SELECT COUNT(*) FROM elec_tickets WHERE status='head_passed'").fetchone()[0]
    conn.close()
    return jsonify({'ok': True, 'count': c})
