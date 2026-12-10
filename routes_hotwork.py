 
 
 
# -*- coding: utf-8 -*-
"""hotwork 动火作业票 —— 独立模块（2026.8.20 业务方：安全监管→作业票→动火票，首票）
表单来源 Word《动火安全作业票》红色待填项已结构化；审批流：职工提交→安监(安全部负责人/安全部/业务方任一)→领导终审→职工实时看回执"""
import json, re, sqlite3
from datetime import datetime
from flask import request, session, redirect, url_for, jsonify, render_template
from core import app, get_db, is_night_now, ADMINS
import approval_engine as AE

def _ensure_hotwork_table():
    conn = get_db()
    try:
        conn.execute("""CREATE TABLE IF NOT EXISTS hotwork_tickets (
            id INTEGER PRIMARY KEY AUTOINCREMENT, ticket_no TEXT UNIQUE,
            project_no TEXT, apply_dept TEXT, eng_dept TEXT, applicant TEXT,
            worker TEXT, level TEXT, method TEXT, start_time TEXT, end_time TEXT,
            work_unit TEXT, cert_no TEXT, site_leader TEXT, fire_watcher TEXT, site_worker TEXT,
            analysis_time TEXT, analysis_place TEXT, analysis_data TEXT, analyst TEXT,
            related_ticket TEXT, hazard TEXT, measures TEXT, other_measures TEXT,
            discloser TEXT, discloser_to TEXT, status TEXT DEFAULT 'pending',
            applicant_user TEXT, applicant_dept TEXT,
            created_at TEXT DEFAULT (datetime('now','localtime')),
            safety_by TEXT, safety_at TEXT, safety_remark TEXT,
            final_by TEXT, final_at TEXT, final_remark TEXT, completed_at TEXT,
            step INTEGER DEFAULT 0, director_by TEXT, director_at TEXT, director_remark TEXT,
            fg_by TEXT, fg_at TEXT, fg_remark TEXT,
            eng_dept_head_by TEXT, eng_dept_head_at TEXT, eng_dept_head_remark TEXT
        )""")
        conn.commit()
    finally:
        conn.close()


_ensure_hotwork_table()

SAFETY_REVIEWERS = ['user7', 'user8'] + list(ADMINS)
FINAL_REVIEWERS = ['user6'] + list(ADMINS)
# 单审：安全部仅安全部负责人
SAFETY_LEAD = 'user7'
# 科室安全员（2026.8.22 业务方名单）
DEPT_SAFETY_REVIEWERS = {
    '运维一队': ['user11'],
    '运维二队': ['user12'],
    '运维三队': ['user13'],
    '运维四队': ['user14'],
    '运维五队': ['user15'],
    '运维六队': ['user16'],
    # 维修部没有安全员，用四科赵四（zhaosi）
    '维修部': ['zhaosi'],
}
# 科室科长占位（业务方名单到手后填）
DEPT_HEAD_REVIEWERS = {
    '运维一队': ['user17'],
    '运维二队': ['user18'],
    '运维三队': ['user19'],
    '运维四队': ['user20'],
    '运维五队': ['user21'],
    '运维六队': ['user22'],
    '维修部': ['user23'],
}
def _all_dept_safety_users():
    s=set()
    for v in DEPT_SAFETY_REVIEWERS.values():
        s.update(v)
    return s
def _all_dept_head_users():
    s=set()
    for v in DEPT_HEAD_REVIEWERS.values():
        s.update(v)
    return s
def _is_dept_safety(u): return u in _all_dept_safety_users()
def _is_user7(u): return u == SAFETY_LEAD
def _is_dept_head(u): return u in _all_dept_head_users()

MEASURES_DEF = [
    "动火设备内部构件清理干净，蒸汽吹扫或水洗、置换合格，达到用火条件",
    "动火点周围及附近的孔洞、窖井、地沟、水封设施、地下井等已清除易燃物，并已采取覆盖、铺沙等手段进行隔离",
    "高处作业已采取防方火花飞溅措施，作业人员佩戴必要的个人防护装备",
    "在有可燃物构件和使用可燃物做防腐内衬的设备内部动火作业，已采取防火隔离措施",
    "动火点30m内垂直空间未排放可燃气体；15m内垂直空间未排放可燃液体；10m范围内及动火点下方未同时进行可燃溶剂清洗或喷漆等作业，10m范围内未见有可燃性粉尘清扫作业",
    "电焊机所处位置已考虑防火防爆要求，且已可靠接地",
    "乙炔瓶（直立放置）已采取防倾倒措施并安装防回火装置，与氧气瓶间距大于5米，两瓶与火源的间距大于10米",
    "其他相关特殊作业已办理相应安全作业票，作业现场四周已设立警戒区",
    "现场配备，灭火器（  2）台，铁锹（  2 ）把",
    "动火点周围规定距离内没有易燃易爆化学品的装卸、排放、喷漆等可能引起火灾爆炸的危险作业",
    "其他安全措施：有就按实写，没有就写无",
]

STATUS_MAP = {
    'pending': '待科室安全员审批',
    'dept_passed': '待安监(安全部负责人)审批',
    'user7_passed': '待科长审批',
    'head_passed': '待完工验收',
    'approved': '已通过',
    'rejected': '已驳回',
    'completed': '已完工',
    # 兼容旧状态
    'safety_passed': '待科长审批',
    'eng_passed': '待安监审批',
}

def _is_safety(user): return user in SAFETY_REVIEWERS
def _is_final(user): return user in FINAL_REVIEWERS

def _gen_ticket_no():
    return "DH-" + datetime.now().strftime("%Y%m%d-%H%M%S")

@app.route('/hotwork')
def hotwork_list():
    if not session.get('user_id'):
        return redirect(url_for('login'))
    u = session.get('username','')
    tab = request.args.get('tab','all')
    conn = get_db()
    # counts for header
    my_cnt = conn.execute("SELECT COUNT(*) FROM hotwork_tickets WHERE applicant_user=?", (u,)).fetchone()[0]
    pending_cnt = AE.count_pending(conn, 'hotwork_tickets', u, 'hotwork', eng_col='eng_dept')
    # query
    if tab == 'my':
        rows = conn.execute("SELECT * FROM hotwork_tickets WHERE applicant_user=? ORDER BY id DESC", (u,)).fetchall()
    elif tab == 'pending':
        rows = AE.fetch_pending(conn, 'hotwork_tickets', u, 'hotwork', eng_col='eng_dept')
    else:
        if _is_safety(u) or _is_final(u):
            rows = conn.execute("SELECT * FROM hotwork_tickets ORDER BY id DESC LIMIT 100").fetchall()
        else:
            rows = conn.execute("SELECT * FROM hotwork_tickets WHERE applicant_user=? ORDER BY id DESC", (u,)).fetchall()
    ur = conn.execute("SELECT display_name, dept FROM users WHERE username=?", (u,)).fetchone()
    disp = ur['display_name'] if ur else u
    dept = ur['dept'] if ur and ur['dept'] else ''
    try:
        import re as _re
        m=_re.match(r'^[\u4e00-\u9fa5]{2,}', dept)
        if m: dept=m.group(0)
    except: pass
    conn.close()
    # 电票措施（延迟导入避免循环依赖）
    try:
        from routes_elec import ELEC_MEASURES_DEF as _e
    except Exception:
        _e = []
    # 动土票措施（延迟导入避免循环依赖）
    try:
        from routes_dig import DIG_MEASURES_DEF as _d
    except Exception:
        _d = []
    # 高处票措施（延迟导入避免循环依赖）
    try:
        from routes_high import HIGH_MEASURES_DEF as _h
    except Exception:
        _h = []
    # 吊装票措施（延迟导入避免循环依赖）
    try:
        from routes_lift import LIFT_MEASURES_DEF as _l
    except Exception:
        _l = []
    # 有限空间票措施（延迟导入避免循环依赖）
    try:
        from routes_confined import APPR_MEASURES_DEF as _cm_appr, TICKET_MEASURES_DEF as _cm_tick, HAZARD_OPTIONS as _cm_haz
    except Exception:
        _cm_appr, _cm_tick, _cm_haz = [], [], []
    return render_template('hotwork_list.html', rows=rows, tab=tab, my_cnt=my_cnt, pending_cnt=pending_cnt,
                           is_safety=_is_safety(u), is_final=_is_final(u), is_dept_safety=_is_dept_safety(u),
                           is_user7=_is_user7(u), is_dept_head=_is_dept_head(u),
                           is_any_reviewer=(u in AE._all_safety() or u in AE._all_head() or u in AE._all_head() or u==AE.SAFETY_LEAD or u==AE.DIRECTOR or u==AE.FENGGUAN or u==AE.SHEBEI),
                           status_map=STATUS_MAP, night=is_night_now(),
                           disp=disp, dept=dept, measures=MEASURES_DEF, elec_measures=_e, dig_measures=_d, high_measures=_h, lift_measures=_l,
                           appr_measures=_cm_appr, tick_measures=_cm_tick, hazards=_cm_haz)

@app.route('/hotwork/create', methods=['POST'])
def hotwork_create():
    if not session.get('user_id'):
        return jsonify({'ok':False,'error':'未登录'}),401
    u = session.get('username','')
    f = request.form
    # collect measures
    measures=[]
    for i, txt in enumerate(MEASURES_DEF, 1):
        v = f.get(f'm_{i}') or ''
        if v == '1': involved = 1
        elif v == '0': involved = 0
        else: involved = -1  # 三态：√=1 ×=0 空=-1
        # 第11条其他措施用文本
        if i == 11:
            other = (f.get('other_measures') or '').strip()
            measures.append({'idx':i,'text':txt,'involved': 2, 'value': other})  # 2=文本型
        else:
            measures.append({'idx':i,'text':txt,'involved':involved})
    ticket_no = (f.get('ticket_no') or '').strip() or _gen_ticket_no()
    # 防止重复ticket_no：若重复则重写
    conn = get_db()
    try:
        exist = conn.execute("SELECT id FROM hotwork_tickets WHERE ticket_no=?", (ticket_no,)).fetchone()
        if exist:
            ticket_no = _gen_ticket_no()
        ur = conn.execute("SELECT display_name, dept FROM users WHERE username=?", (u,)).fetchone()
        disp = ur['display_name'] if ur else u
        dept_raw = ur['dept'] if ur and ur['dept'] else ''
        import re as _re
        m=_re.match(r'^[\u4e00-\u9fa5]{2,}', dept_raw or '')
        applicant_dept = m.group(0) if m else (dept_raw or '')
        conn.execute('''INSERT INTO hotwork_tickets
            (ticket_no, project_no, apply_dept, eng_dept, applicant, worker, level, method, start_time, end_time,
             work_unit, cert_no, site_leader, fire_watcher, site_worker,
             analysis_time, analysis_place, analysis_data, analyst,
             related_ticket, hazard, measures, other_measures, discloser, discloser_to,
             applicant_user, applicant_dept, status)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
            (ticket_no, f.get('project_no','').strip(), f.get('apply_dept','').strip(), applicant_dept,
             disp, f.get('worker','').strip() or disp, f.get('level',''), f.get('method',''),
             f.get('start_time','').strip(), f.get('end_time','').strip(),
             f.get('work_unit','').strip(), f.get('cert_no','').strip(),
             f.get('site_leader','').strip(), f.get('fire_watcher','').strip(), f.get('site_worker','').strip(),
             f.get('analysis_time','').strip(), f.get('analysis_place','').strip(), f.get('analysis_data','').strip(), f.get('analyst','').strip() or disp,
             f.get('related_ticket','').strip(), f.get('hazard','').strip(),
             json.dumps(measures, ensure_ascii=False), f.get('other_measures','').strip(),
             f.get('discloser','').strip() or disp, f.get('discloser_to','').strip(),
             u, applicant_dept, 'pending'))
        conn.commit()
        nid = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        conn.close()
        # push 给安监三人
        try:
            from core import push_notify_to
            for reviewer in SAFETY_REVIEWERS:
                push_notify_to(reviewer,'hotwork',f'新动火票 {ticket_no}', f'{disp} 提交动火作业票，请审批','/hotwork')
        except: pass
        return jsonify({'ok':True,'id':nid})
    except sqlite3.IntegrityError as e:
        conn.close()
        return jsonify({'ok':False,'error':'票号重复，请重试'}),400
    except Exception as e:
        conn.close()
        return jsonify({'ok':False,'error':str(e)}),500

@app.route('/hotwork/<int:tid>')
def hotwork_detail(tid):
    if not session.get('user_id'):
        return redirect(url_for('login'))
    u = session.get('username','')
    conn = get_db()
    row = conn.execute("SELECT * FROM hotwork_tickets WHERE id=?", (tid,)).fetchone()
    conn.close()
    if not row: return "不存在",404
    measures = []
    try: measures = json.loads(row['measures'] or '[]')
    except: measures=[]
    can_approve, cur_label, is_final_state, cur_role = AE.detail_perms(u, row, 'hotwork', level_col='level')
    can_complete = row['applicant_user']==u and row['status']=='approved'
    if row['status']=='completed':
        can_complete = False
    is_owner = row['applicant_user']==u
    is_reviewer = can_approve
    # 工作流提示
    return render_template('hotwork_detail.html', r=row, measures=measures, can_approve=can_approve, cur_label=cur_label,
                           can_complete=can_complete, is_owner=is_owner, is_reviewer=is_reviewer,
                           status_map=STATUS_MAP, night=is_night_now())

@app.route('/hotwork/<int:tid>/export')
def hotwork_export(tid):
    if not session.get('user_id'):
        return redirect(url_for('login'))
    conn = get_db()
    row = conn.execute("SELECT * FROM hotwork_tickets WHERE id=?", (tid,)).fetchone()
    conn.close()
    if not row: return "不存在", 404
    import io
    from hotwork_export import build_export
    buf = io.BytesIO()
    build_export(dict(row), buf)
    buf.seek(0)
    from flask import Response
    fn = (row['ticket_no'] or ('hotwork_%d' % tid)) + '.docx'
    resp = Response(buf.getvalue(), mimetype='application/vnd.openxmlformats-officedocument.wordprocessingml.document')
    resp.headers['Content-Disposition'] = 'attachment; filename*=UTF-8\'\'%s' % fn
    return resp

@app.route('/hotwork/<int:tid>/update', methods=['POST'])
def hotwork_update(tid):
    if not session.get('user_id'): return jsonify({'ok':False,'error':'未登录'}),401
    u = session.get('username','')
    f = request.form
    conn = get_db()
    ur = conn.execute("SELECT display_name FROM users WHERE username=?", (u,)).fetchone()
    disp = ur['display_name'] if ur else u
    row = conn.execute("SELECT * FROM hotwork_tickets WHERE id=?", (tid,)).fetchone()
    if not row:
        conn.close(); return jsonify({'ok':False,'error':'不存在'}),404
    # 只有申请人本人在待审批前可编辑
    if row['applicant_user'] != u:
        conn.close(); return jsonify({'ok':False,'error':'无权限'}),403
    if row['status'] not in ('pending',):
        conn.close(); return jsonify({'ok':False,'error':'已进入审批流程，不能再修改'}),400
    # 安全措施（重建11条，从旧值取text）
    measures = []
    old_measures = []
    try: old_measures = json.loads(row['measures'] or '[]')
    except: old_measures = []
    for i in range(1, 12):
        v = f.get('m_%d' % i) or ''
        if v == '1': involved = 1
        elif v == '0': involved = 0
        else: involved = -1  # 三态：√=1 ×=0 空=-1
        if i == 11:
            other = (f.get('other_measures') or '').strip()
            measures.append({'idx':i,'text':'其他安全措施：有就按实写，没有就写无','involved': 2, 'value': other})
        else:
            # 保留原text
            txt = old_measures[i-1]['text'] if i-1 < len(old_measures) else ''
            measures.append({'idx':i,'text':txt,'involved':involved})
    conn.execute('''UPDATE hotwork_tickets SET
        apply_dept=?, eng_dept=?, worker=?, project_no=?, level=?, method=?,
        start_time=?, end_time=?, work_unit=?, cert_no=?, site_leader=?, fire_watcher=?,
        site_worker=?, analysis_time=?, analysis_place=?, analysis_data=?, analyst=?,
        related_ticket=?, hazard=?, measures=?, other_measures=?, discloser=?, discloser_to=?
        WHERE id=?''',
        (f.get('apply_dept','').strip(), f.get('eng_dept','').strip(), f.get('worker','').strip() or disp,
         f.get('project_no','').strip(), f.get('level',''), f.get('method',''),
         f.get('start_time','').strip(), f.get('end_time','').strip(),
         f.get('work_unit','').strip(), f.get('cert_no','').strip(), f.get('site_leader','').strip(),
         f.get('fire_watcher','').strip(), f.get('site_worker','').strip(),
         f.get('analysis_time','').strip(), f.get('analysis_place','').strip(),
         f.get('analysis_data','').strip(), f.get('analyst','').strip() or disp,
         f.get('related_ticket','').strip(), f.get('hazard','').strip(),
         json.dumps(measures, ensure_ascii=False), f.get('other_measures','').strip(),
         f.get('discloser','').strip() or disp, f.get('discloser_to','').strip(), tid))
    conn.commit()
    conn.close()
    return jsonify({'ok':True})


@app.route('/hotwork/<int:tid>/dept', methods=['POST'])
def hotwork_dept(tid):
    if not session.get('user_id'): return jsonify({'ok':False}),401
    u = session.get('username','')
    is_dept = u in _all_dept_safety_users()
    # 名单为空时，允许安监代审批不阻塞
    if not is_dept and _all_dept_safety_users():
        return jsonify({'ok':False,'error':'无权限'}),403
    if _all_dept_safety_users() and not is_dept:
        return jsonify({'ok':False,'error':'无权限'}),403
    if not _all_dept_safety_users():
        # 名单未配置时，复用安监权限
        if not _is_safety(u):
            return jsonify({'ok':False,'error':'无权限'}),403
    data = request.get_json(silent=True) or {}
    if not data: data = request.form or {}
    action = data.get('action')
    if action not in ('approve', 'reject'):
        return jsonify(ok=False, error='请选择同意或驳回'), 400
    remark = (data.get('remark') or '').strip()
    conn = get_db()
    conn.execute('BEGIN IMMEDIATE')
    row = conn.execute("SELECT * FROM hotwork_tickets WHERE id=?", (tid,)).fetchone()
    if not row or row['status']!='pending':
        conn.close()
        return jsonify({'ok':False,'error':'状态已变更'}),400
    # 回避：不能审自己提交的票
    if row['applicant_user'] == u:
        conn.close()
        return jsonify({'ok':False,'error':'不能审批自己提交的票'}),403
    if action=='approve':
        conn.execute("UPDATE hotwork_tickets SET status='dept_passed', safety_by=?, safety_at=datetime('now','localtime'), safety_remark=? WHERE id=?", (u, remark or '同意', tid))
        conn.commit(); conn.close()
        return jsonify({'ok':True})
    else:
        conn.execute("UPDATE hotwork_tickets SET status='rejected', safety_by=?, safety_at=datetime('now','localtime'), safety_remark=? WHERE id=?", (u, remark, tid))
        conn.commit(); conn.close()
        return jsonify({'ok':True})

@app.route('/hotwork/<int:tid>/eng', methods=['POST'])
def hotwork_eng(tid):
    if not session.get('user_id'): return jsonify({'ok':False}),401
    u = session.get('username','')
    if not (_is_dept_head(u) or (not _all_dept_head_users() and _is_final(u))): return jsonify({'ok':False,'error':'无权限'}),403
    data = request.get_json(silent=True) or {}
    if not data: data = request.form or {}
    action = data.get('action')
    if action not in ('approve', 'reject'):
        return jsonify(ok=False, error='请选择同意或驳回'), 400
    remark = (data.get('remark') or '').strip()
    conn = get_db()
    conn.execute('BEGIN IMMEDIATE')
    row = conn.execute("SELECT * FROM hotwork_tickets WHERE id=?", (tid,)).fetchone()
    if not row or row['status'] not in ('user7_passed','safety_passed'):
        conn.close()
        return jsonify({'ok':False,'error':'状态已变更'}),400
    # 回避：科长不能审自己提交的票
    if row['applicant_user'] == u:
        conn.close()
        return jsonify({'ok':False,'error':'不能审批自己提交的票'}),403
    if action=='approve':
        conn.execute("UPDATE hotwork_tickets SET status='head_passed', final_by=?, final_at=datetime('now','localtime'), final_remark=? WHERE id=?", (u, remark or '同意', tid))
        conn.commit(); conn.close()
        return jsonify({'ok':True})
    else:
        conn.execute("UPDATE hotwork_tickets SET status='rejected', final_by=?, final_at=datetime('now','localtime'), final_remark=? WHERE id=?", (u, remark, tid))
        conn.commit(); conn.close()
        return jsonify({'ok':True})

@app.route('/hotwork/<int:tid>/safety', methods=['POST'])
def hotwork_safety(tid):
    if not session.get('user_id'): return jsonify({'ok':False}),401
    u = session.get('username','')
    if not _is_user7(u): return jsonify({'ok':False,'error':'无权限'}),403
    data = request.get_json(silent=True) or {}
    # 兼容表单提交（detail页form POST）
    if not data:
        data = request.form or {}
    action = data.get('action') # approve / reject
    if action not in ('approve', 'reject'):
        return jsonify(ok=False, error='请选择同意或驳回'), 400
    remark = (data.get('remark') or '').strip()
    conn = get_db()
    conn.execute('BEGIN IMMEDIATE')
    row = conn.execute("SELECT * FROM hotwork_tickets WHERE id=?", (tid,)).fetchone()
    if not row or row['status'] not in ('dept_passed', 'safety_passed'):
        conn.close()
        return jsonify({'ok':False,'error':'状态已变更'}),400
    # 回避：安全部负责人不能审自己提交的票
    if row['applicant_user'] == u:
        conn.close()
        return jsonify({'ok':False,'error':'不能审批自己提交的票'}),403
    if action=='approve':
        conn.execute("UPDATE hotwork_tickets SET status='user7_passed', safety_by=?, safety_at=datetime('now','localtime'), safety_remark=? WHERE id=?", (u, remark, tid))
        conn.commit()
        conn.close()
        try:
            from core import push_notify_to
            # 推给分管领导
            push_notify_to('user6','hotwork',f'动火票待终审 {row["ticket_no"]}', f'安监 {u} 已通过，请终审','/hotwork')
            # 推给申请人
            push_notify_to(row['applicant_user'],'hotwork',f'动火票安监已通过 {row["ticket_no"]}', '已进入终审','/hotwork')
        except: pass
        return jsonify({'ok':True})
    else:
        conn.execute("UPDATE hotwork_tickets SET status='rejected', safety_by=?, safety_at=datetime('now','localtime'), safety_remark=? WHERE id=?", (u, remark, tid))
        conn.commit()
        conn.close()
        try:
            from core import push_notify_to
            push_notify_to(row['applicant_user'],'hotwork',f'动火票被驳回 {row["ticket_no"]}', remark or '安监驳回','/hotwork')
        except: pass
        return jsonify({'ok':True})

@app.route('/hotwork/<int:tid>/final', methods=['POST'])
def hotwork_final(tid):
    if not session.get('user_id'): return jsonify({'ok':False}),401
    u = session.get('username','')
    if not (_is_dept_head(u) or (not _all_dept_head_users() and _is_final(u))): return jsonify({'ok':False,'error':'无权限'}),403
    data = request.get_json(silent=True) or {}
    if not data:
        data = request.form or {}
    action = data.get('action')
    if action not in ('approve', 'reject'):
        return jsonify(ok=False, error='请选择同意或驳回'), 400
    remark = (data.get('remark') or '').strip()
    conn = get_db()
    conn.execute('BEGIN IMMEDIATE')
    row = conn.execute("SELECT * FROM hotwork_tickets WHERE id=?", (tid,)).fetchone()
    if not row or row['status'] not in ('head_passed','safety_passed'):
        conn.close()
        return jsonify({'ok':False,'error':'状态已变'}),400
    if row['applicant_user'] == u:
        conn.close()
        return jsonify(ok=False, error='不能审批自己提交的票'), 403
    if action=='approve':
        conn.execute("UPDATE hotwork_tickets SET status='approved', final_by=?, final_at=datetime('now','localtime'), final_remark=? WHERE id=?", (u, remark, tid))
        conn.commit()
        conn.close()
        try:
            from core import push_notify_to
            push_notify_to(row['applicant_user'],'hotwork',f'动火票已通过 {row["ticket_no"]}', '终审通过，可作业','/hotwork')
        except: pass
        return jsonify({'ok':True})
    else:
        conn.execute("UPDATE hotwork_tickets SET status='rejected', final_by=?, final_at=datetime('now','localtime'), final_remark=? WHERE id=?", (u, remark, tid))
        conn.commit()
        conn.close()
        try:
            from core import push_notify_to
            push_notify_to(row['applicant_user'],'hotwork',f'动火票终审驳回 {row["ticket_no"]}', remark or '终审驳回','/hotwork')
        except: pass
        return jsonify({'ok':True})

@app.route('/hotwork/<int:tid>/approve', methods=['POST'])
def hotwork_approve(tid):
    if not session.get('user_id'): return jsonify({'ok':False}),401
    u = session.get('username','')
    data = request.get_json(silent=True) or {}
    if not data: data = request.form or {}
    action = data.get('action'); remark = (data.get('remark') or '').strip()
    conn = get_db()
    ok, err = AE.run_approve(conn, 'hotwork_tickets', tid, u, action, remark, 'hotwork', level_col='level', expected_step=data.get('step'))
    conn.close()
    if not ok: return jsonify({'ok':False,'error':err}),403
    return jsonify({'ok':True})


@app.route('/hotwork/<int:tid>/complete', methods=['POST'])
def hotwork_complete(tid):
    if not session.get('user_id'): return jsonify({'ok':False}),401
    u = session.get('username','')
    conn = get_db()
    conn.execute('BEGIN IMMEDIATE')
    row = conn.execute("SELECT * FROM hotwork_tickets WHERE id=?", (tid,)).fetchone()
    if not row or row['applicant_user']!=u or row['status'] not in ('head_passed','approved'):
        conn.close()
        return jsonify({'ok':False,'error':'无权限或状态不对'}),400
    conn.execute("UPDATE hotwork_tickets SET status='completed', completed_at=datetime('now','localtime') WHERE id=?", (tid,))
    conn.commit()
    conn.close()
    return jsonify({'ok':True})

@app.route('/api/hotwork/pending_count')
def hotwork_pending_count():
    if not session.get('user_id'): return jsonify({'ok':False}),401
    u = session.get('username','')
    conn = get_db()
    c=AE.count_pending(conn, 'hotwork_tickets', u, 'hotwork', eng_col='eng_dept')
    conn.close()
    return jsonify({'ok':True,'count':c})
