 
 
# -*- coding: utf-8 -*-
"""吊装安全作业票（2026.8.23 业务方新建 5 类票之一，照动火/用电/动土/高处克隆）
审批流 4 步（照 Word 附件7，无安全总监档，同动火/动土/高处）：
  科室安全员 → 安全部负责人(安监) → 科室负责人 → 完工验收
状态机：
  pending         待科室安全员审批
  dept_passed     待安监(安全部负责人)审批
  user7_passed  待科室负责人审批
  head_passed     待完工验收
  completed       已完工
  rejected        已驳回
"""
import json, re, sqlite3
from datetime import datetime
from flask import request, session, redirect, url_for, jsonify, render_template
from core import app, get_db, is_night_now
import approval_engine as AE
from routes_hotwork import (
    SAFETY_REVIEWERS, FINAL_REVIEWERS, SAFETY_LEAD,
    DEPT_SAFETY_REVIEWERS, DEPT_HEAD_REVIEWERS,
    _all_dept_safety_users, _all_dept_head_users,
    _is_dept_safety, _is_user7, _is_dept_head,
    _is_safety, _is_final,
)

# 吊装15条安全措施（照 Word 附件7），第15条为「其他安全措施」
LIFT_MEASURES_DEF = [
    "一、二级吊装作业已编制吊装作业方案，已经审查批准；吊装物体形状复杂、刚度小、长径比大、精密贵重，作业条件特殊的三级吊装作业，已编制吊装作业方案，已经审查批准",
    "吊装场所如有含危险物料的设备、管道时，应制定详细吊装方案，并对设备、管道采取有效防护措施，必要时停车、放空物料，置换后再进行吊装作业",
    "作业人员已按规定佩戴个体防护装备",
    "已对起重吊装设备、钢丝绳、揽风绳、链条、吊钩等各种机具进行检查、安全可靠",
    "已明确各自分工、坚守岗位、并统一规定联络信号",
    "将建筑物、构筑物作为锚点，应经所属单位工程管理部门审查核算并批准",
    "吊装绳索、揽风绳、拖拉绳等不应与带电线路接触，并保持安全距离",
    "不应利用管道、管架、电杆、机电设备等作吊装锚点",
    "吊物捆扎坚固，未见绳打结、绳不齐现象，棱角吊物已采取衬垫措施",
    "吊装作业人员持有有效的法定资格证书",
    "起吊物的质量（t）经确认，在吊装机械的承重范围之内",
    "在吊装高度的管线、电缆桥架已做好防护措施",
    "作业现场围栏、警戒线、警告牌、夜间警示灯已按要求设置",
    "作业高度和转臂范围内无架空线路",
    "露天作业，环境风力满足作业安全需求",
    "其他安全措施：有就按实写，没有就写无",
]

STATUS_MAP = {
    'pending': '待科室安全员审批',
    'dept_passed': '待安监(安全部负责人)审批',
    'user7_passed': '待科室负责人审批',
    'head_passed': '待完工验收',
    'rejected': '已驳回',
    'completed': '已完工',
}

def _gen_ticket_no():
    return "DZ-" + datetime.now().strftime("%Y%m%d-%H%M%S")

def _ensure_lift_table():
    try:
        conn = get_db()
        conn.execute('''CREATE TABLE IF NOT EXISTS lift_tickets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ticket_no TEXT,
            project_no TEXT,
            apply_dept TEXT,
            eng_dept TEXT,
            applicant TEXT,
            work_unit TEXT,
            work_place TEXT,
            lifting_tool TEXT,
            lifting_content TEXT,
            operator TEXT,
            rigger TEXT,
            guard TEXT,
            commander TEXT,
            load_weight TEXT,
            level TEXT,
            hazard TEXT,
            start_time TEXT,
            end_time TEXT,
            measures TEXT,
            other_measures TEXT,
            discloser TEXT,
            discloser_to TEXT,
            status TEXT,
            applicant_user TEXT,
            applicant_dept TEXT,
            created_at TEXT DEFAULT (datetime('now','localtime')),
            dept_by TEXT,
            dept_at TEXT,
            dept_remark TEXT,
            safety_by TEXT,
            safety_at TEXT,
            safety_remark TEXT,
            eng_by TEXT,
            eng_at TEXT,
            eng_remark TEXT,
            completed_at TEXT
        )''')
        conn.commit()
        conn.close()
    except Exception:
        pass
_ensure_lift_table()


@app.route('/lift')
def lift_list():
    if not session.get('user_id'):
        return redirect(url_for('login'))
    u = session.get('username', '')
    tab = request.args.get('tab', 'all')
    conn = get_db()
    my_cnt = conn.execute("SELECT COUNT(*) FROM lift_tickets WHERE applicant_user=?", (u,)).fetchone()[0]
    pending_cnt = AE.count_pending(conn, 'lift_tickets', u, 'lift', level_col='level', eng_col='eng_dept')

    if tab == 'my':
        rows = conn.execute("SELECT * FROM lift_tickets WHERE applicant_user=? ORDER BY id DESC", (u,)).fetchall()
    elif tab == 'pending':
        rows = AE.fetch_pending(conn, 'lift_tickets', u, 'lift', level_col='level', eng_col='eng_dept')
    else:
        if _is_safety(u) or _is_final(u):
            rows = conn.execute("SELECT * FROM lift_tickets ORDER BY id DESC LIMIT 100").fetchall()
        else:
            rows = conn.execute("SELECT * FROM lift_tickets WHERE applicant_user=? ORDER BY id DESC", (u,)).fetchall()
    ur = conn.execute("SELECT display_name, dept FROM users WHERE username=?", (u,)).fetchone()
    disp = ur['display_name'] if ur else u
    dept = ur['dept'] if ur and ur['dept'] else ''
    try:
        m = re.match(r'^[\u4e00-\u9fa5]{2,}', dept)
        if m: dept = m.group(0)
    except: pass
    conn.close()
    return render_template('lift_list.html', rows=rows, tab=tab, my_cnt=my_cnt, pending_cnt=pending_cnt,
                           is_safety=_is_safety(u), is_final=_is_final(u), is_dept_safety=_is_dept_safety(u),
                           is_user7=_is_user7(u), is_dept_head=_is_dept_head(u),
                           is_any_reviewer=(u in AE._all_safety() or u in AE._all_head() or u==AE.SAFETY_LEAD or u==AE.DIRECTOR or u==AE.FENGGUAN or u==AE.SHEBEI),
                           status_map=STATUS_MAP, night=is_night_now(),
                           disp=disp, dept=dept, measures=LIFT_MEASURES_DEF)


@app.route('/lift/new')
def lift_new():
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
    return render_template('lift_form.html', disp=disp, dept=dept, night=is_night_now(), measures=LIFT_MEASURES_DEF)


@app.route('/lift/create', methods=['POST'])
def lift_create():
    if not session.get('user_id'):
        return jsonify({'ok': False, 'error': '未登录'}), 401
    u = session.get('username', '')
    f = request.form
    measures = []
    for i, txt in enumerate(LIFT_MEASURES_DEF, 1):
        v = f.get(f'm_{i}') or ''
        if v == '1': involved = 1
        elif v == '0': involved = 0
        else: involved = -1
        if i == 16:
            other = (f.get('other_measures') or '').strip()
            measures.append({'idx': i, 'text': txt, 'involved': 2, 'value': other})
        else:
            measures.append({'idx': i, 'text': txt, 'involved': involved})
    ticket_no = (f.get('ticket_no') or '').strip() or _gen_ticket_no()
    conn = get_db()
    try:
        exist = conn.execute("SELECT id FROM lift_tickets WHERE ticket_no=?", (ticket_no,)).fetchone()
        if exist:
            ticket_no = _gen_ticket_no()
        ur = conn.execute("SELECT display_name, dept FROM users WHERE username=?", (u,)).fetchone()
        disp = ur['display_name'] if ur else u
        dept_raw = ur['dept'] if ur and ur['dept'] else ''
        m = re.match(r'^[\u4e00-\u9fa5]{2,}', dept_raw or '')
        applicant_dept = m.group(0) if m else (dept_raw or '')
        conn.execute('''INSERT INTO lift_tickets
            (ticket_no, project_no, apply_dept, eng_dept, applicant, work_unit, work_place,
             lifting_tool, lifting_content, operator, rigger, guard, commander, load_weight,
             level, hazard, start_time, end_time, measures, other_measures, discloser, discloser_to,
             applicant_user, applicant_dept, status)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
            (ticket_no, f.get('project_no', '').strip(), f.get('apply_dept', '').strip(),
             applicant_dept, disp, f.get('work_unit', '').strip(),
             f.get('work_place', '').strip(), f.get('lifting_tool', '').strip(),
             f.get('lifting_content', '').strip(), f.get('operator', '').strip() or disp,
             f.get('rigger', '').strip(), f.get('guard', '').strip(),
             f.get('commander', '').strip(), f.get('load_weight', '').strip(),
             f.get('level', '').strip(), f.get('hazard', '').strip(),
             f.get('start_time', '').strip(), f.get('end_time', '').strip(),
             json.dumps(measures, ensure_ascii=False), f.get('other_measures', '').strip(),
             f.get('discloser', '').strip() or disp, f.get('discloser_to', '').strip(),
             u, applicant_dept, 'pending'))
        conn.commit()
        nid = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        conn.close()
        try:
            from core import push_notify_to
            for reviewer in SAFETY_REVIEWERS:
                push_notify_to(reviewer, 'hotwork', f'新吊装票 {ticket_no}', f'{disp} 提交吊装安全作业票，请审批', '/lift')
        except: pass
        return jsonify({'ok': True, 'id': nid})
    except sqlite3.IntegrityError as e:
        conn.close()
        return jsonify({'ok': False, 'error': '票号重复，请重试'}), 400
    except Exception as e:
        conn.close()
        return jsonify({'ok': False, 'error': str(e)}), 500


@app.route('/lift/<int:tid>')
def lift_detail(tid):
    if not session.get('user_id'):
        return redirect(url_for('login'))
    u = session.get('username', '')
    conn = get_db()
    row = conn.execute("SELECT * FROM lift_tickets WHERE id=?", (tid,)).fetchone()
    conn.close()
    if not row: return "不存在", 404
    measures = []
    try: measures = json.loads(row['measures'] or '[]')
    except: measures = []
    can_approve, cur_label, is_final_state, cur_role = AE.detail_perms(u, row, 'lift', level_col='level')
    can_complete = row['applicant_user']==u and row['status']=='approved'
    if row['status']=='completed':
        can_complete = False
    is_owner = row['applicant_user']==u
    is_reviewer = can_approve
    return render_template('lift_detail.html', r=row, measures=measures, can_approve=can_approve, cur_label=cur_label,
                           can_complete=can_complete, is_owner=is_owner, is_reviewer=is_reviewer,
                           status_map=STATUS_MAP, night=is_night_now())


@app.route('/lift/<int:tid>/dept', methods=['POST'])
def lift_dept(tid):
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
    row = conn.execute("SELECT * FROM lift_tickets WHERE id=?", (tid,)).fetchone()
    if not row or row['status'] != 'pending':
        conn.close(); return jsonify({'ok': False, 'error': '状态已变更'}), 400
    if row['applicant_user'] == u:
        conn.close(); return jsonify({'ok': False, 'error': '不能审批自己提交的票'}), 403
    if action == 'approve':
        conn.execute("UPDATE lift_tickets SET status='dept_passed', dept_by=?, dept_at=datetime('now','localtime'), dept_remark=? WHERE id=?", (u, remark or '同意', tid))
        conn.commit(); conn.close()
        return jsonify({'ok': True})
    else:
        conn.execute("UPDATE lift_tickets SET status='rejected', dept_by=?, dept_at=datetime('now','localtime'), dept_remark=? WHERE id=?", (u, remark, tid))
        conn.commit(); conn.close()
        return jsonify({'ok': True})


@app.route('/lift/<int:tid>/safety', methods=['POST'])
def lift_safety(tid):
    if not session.get('user_id'): return jsonify({'ok': False}), 401
    u = session.get('username', '')
    if not _is_user7(u): return jsonify({'ok': False, 'error': '无权限'}), 403
    data = request.get_json(silent=True) or {}
    if not data: data = request.form or {}
    action = data.get('action')
    remark = (data.get('remark') or '').strip()
    conn = get_db()
    row = conn.execute("SELECT * FROM lift_tickets WHERE id=?", (tid,)).fetchone()
    if not row or row['status'] not in ('dept_passed',):
        conn.close(); return jsonify({'ok': False, 'error': '状态已变更'}), 400
    if row['applicant_user'] == u:
        conn.close(); return jsonify({'ok': False, 'error': '不能审批自己提交的票'}), 403
    if action == 'approve':
        conn.execute("UPDATE lift_tickets SET status='user7_passed', safety_by=?, safety_at=datetime('now','localtime'), safety_remark=? WHERE id=?", (u, remark or '同意', tid))
        conn.commit(); return jsonify({'ok': True})
    else:
        conn.execute("UPDATE lift_tickets SET status='rejected', safety_by=?, safety_at=datetime('now','localtime'), safety_remark=? WHERE id=?", (u, remark, tid))
        conn.commit(); return jsonify({'ok': True})


@app.route('/lift/<int:tid>/eng', methods=['POST'])
def lift_eng(tid):
    if not session.get('user_id'): return jsonify({'ok': False}), 401
    u = session.get('username', '')
    if not (_is_dept_head(u) or (not _all_dept_head_users() and _is_final(u))): return jsonify({'ok': False, 'error': '无权限'}), 403
    data = request.get_json(silent=True) or {}
    if not data: data = request.form or {}
    action = data.get('action')
    remark = (data.get('remark') or '').strip()
    conn = get_db()
    row = conn.execute("SELECT * FROM lift_tickets WHERE id=?", (tid,)).fetchone()
    if not row or row['status'] not in ('user7_passed',):
        conn.close(); return jsonify({'ok': False, 'error': '状态已变更'}), 400
    if row['applicant_user'] == u:
        conn.close(); return jsonify({'ok': False, 'error': '不能审批自己提交的票'}), 403
    if action == 'approve':
        conn.execute("UPDATE lift_tickets SET status='head_passed', eng_by=?, eng_at=datetime('now','localtime'), eng_remark=? WHERE id=?", (u, remark or '同意', tid))
        conn.commit(); return jsonify({'ok': True})
    else:
        conn.execute("UPDATE lift_tickets SET status='rejected', eng_by=?, eng_at=datetime('now','localtime'), eng_remark=? WHERE id=?", (u, remark, tid))
        conn.commit(); return jsonify({'ok': True})


@app.route('/lift/<int:tid>/approve', methods=['POST'])
def lift_approve(tid):
    if not session.get('user_id'): return jsonify({'ok':False}),401
    u = session.get('username','')
    data = request.get_json(silent=True) or {}
    if not data: data = request.form or {}
    action = data.get('action'); remark = (data.get('remark') or '').strip()
    conn = get_db()
    ok, err = AE.run_approve(conn, 'lift_tickets', tid, u, action, remark, 'lift', level_col='level', expected_step=data.get('step'))
    conn.close()
    if not ok: return jsonify({'ok':False,'error':err}),403
    return jsonify({'ok':True})


@app.route('/lift/<int:tid>/complete', methods=['POST'])
def lift_complete(tid):
    if not session.get('user_id'): return jsonify({'ok': False}), 401
    u = session.get('username', '')
    conn = get_db()
    row = conn.execute("SELECT * FROM lift_tickets WHERE id=?", (tid,)).fetchone()
    if not row or row['applicant_user'] != u or row['status'] not in ('head_passed',):
        conn.close(); return jsonify({'ok': False, 'error': '无权限或状态不对'}), 400
    conn.execute("UPDATE lift_tickets SET status='completed', completed_at=datetime('now','localtime') WHERE id=?", (tid,))
    conn.commit(); conn.close()
    return jsonify({'ok': True})


@app.route('/lift/<int:tid>/export')
def lift_export(tid):
    if not session.get('user_id'):
        return redirect(url_for('login'))
    conn = get_db()
    row = conn.execute("SELECT * FROM lift_tickets WHERE id=?", (tid,)).fetchone()
    conn.close()
    if not row: return "不存在", 404
    import io
    from lift_export import build_export
    buf = io.BytesIO()
    build_export(dict(row), buf)
    buf.seek(0)
    from flask import Response
    fn = (row['ticket_no'] or ('lift_%d' % tid)) + '.docx'
    resp = Response(buf.getvalue(), mimetype='application/vnd.openxmlformats-officedocument.wordprocessingml.document')
    resp.headers['Content-Disposition'] = 'attachment; filename*=UTF-8\'\'%s' % fn
    return resp
