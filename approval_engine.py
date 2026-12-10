# -*- coding: utf-8 -*-
"""approval_engine —— 统一分级审批引擎
所有特殊作业票共用一套 step 步进机制，按作业等级(level)分流审批链。
链中每步绑定 {角色, 写库列, 显示名}，角色判定结合票所属工程科室(科室隔离)。
"""
import json

# ============ 角色常量 ============
SAFETY_LEAD   = 'user7'      # 安监科 安全部负责人
DIRECTOR  = 'user5'      # 安全总监/单位主要负责人 李四
FENGGUAN  = 'user6'  # 分管领导/分管负责人 分管领导
SHEBEI    = 'user7'     # 设备部负责人 安全部负责人

# 科室安全员 / 科室负责人（按工程科室）
DEPT_SAFETY_REVIEWERS = {
    '运维一队': ['user11'], '运维二队': ['user12'], '运维三队': ['user13'],
    '运维四队': ['user14'], '运维五队': ['user15'], '运维六队': ['user16'],
    '维修部': ['zhaosi'],  # 维修部无安全员，用四科赵四
}
DEPT_HEAD_REVIEWERS = {
    '运维一队': ['user17'], '运维二队': ['user18'], '运维三队': ['user19'],
    '运维四队': ['user20'], '运维五队': ['user21'], '运维六队': ['user22'],
    '维修部': ['user23'],
}

def _all_safety(): return {u for v in DEPT_SAFETY_REVIEWERS.values() for u in v}
def _all_head():   return {u for v in DEPT_HEAD_REVIEWERS.values() for u in v}

# ============ 审批链定义 ============
# 每步: (role_key, by_col, at_col, remark_col, label)
# role_key: dept_safety科室安全员 / dept_head科室负责人 / user7安监科 / fg分管 / director安全总监 / shebei设备部
# level 键: 动火/高处/吊装用 一级/二级/三级/特级；临时用电/动土用 default
CHAINS = {
    'hotwork': {  # 动火
        '一级': [
            ('dept_head','final_by','final_at','final_remark','科室负责人审核'),
            ('user7','safety_by','safety_at','safety_remark','安全部(安全部负责人)同意'),
            ('fg','fg_by','fg_at','fg_remark','公司分管负责人批准'),
            ('director','director_by','director_at','director_remark','安全总监+单位主要负责人(李四)批准'),
        ],
        '二级': [
            ('dept_head','final_by','final_at','final_remark','科室负责人审核'),
            ('user7','safety_by','safety_at','safety_remark','安全部(安全部负责人)同意'),
            ('fg','fg_by','fg_at','fg_remark','公司分管负责人批准'),
            ('director','director_by','director_at','director_remark','安全总监(李四)批准'),
        ],
        '三级': [
            ('dept_safety','safety_by','safety_at','safety_remark','科室安全员审核'),
            ('user7','director_by','director_at','director_remark','安全部(安全部负责人)同意'),
            ('dept_head','final_by','final_at','final_remark','科室负责人批准'),
        ],
    },
    'high': {  # 高处
        '一级': [
            ('dept_safety','safety_by','safety_at','safety_remark','科室安全员审核'),
            ('user7','director_by','director_at','director_remark','安全部(安全部负责人)同意'),
            ('dept_head','final_by','final_at','final_remark','科室负责人批准'),
        ],
        '二级': [
            ('dept_head','final_by','final_at','final_remark','科室负责人同意'),
            ('user7','safety_by','safety_at','safety_remark','安全部(安全部负责人)审核'),
            ('fg','fg_by','fg_at','fg_remark','分管负责人批准'),
            ('director','director_by','director_at','director_remark','安全总监(李四)批准'),
        ],
        '三级': [
            ('dept_head','final_by','final_at','final_remark','科室负责人同意'),
            ('user7','safety_by','safety_at','safety_remark','安全部(安全部负责人)审核'),
            ('fg','fg_by','fg_at','fg_remark','分管负责人批准'),
            ('director','director_by','director_at','director_remark','安全总监(李四)批准'),
        ],
        '特级': [
            ('dept_head','eng_dept_head_by','eng_dept_head_at','eng_dept_head_remark','工程科室负责人审核'),
            ('user7','safety_by','safety_at','safety_remark','安全部(安全部负责人)审核'),
            ('fg','fg_by','fg_at','fg_remark','分管领导审批'),
            ('director','director_by','director_at','director_remark','安全总监+主要负责人(李四)审批'),
            ('fg','final_by','final_at','final_remark','报公司分管领导审批'),
        ],
    },
    'lift': {  # 吊装（同高处）
        '一级': [
            ('dept_safety','safety_by','safety_at','safety_remark','科室安全员审核'),
            ('user7','director_by','director_at','director_remark','安全部(安全部负责人)同意'),
            ('dept_head','final_by','final_at','final_remark','科室负责人批准'),
        ],
        '二级': [
            ('dept_head','final_by','final_at','final_remark','科室负责人同意'),
            ('user7','safety_by','safety_at','safety_remark','安全部(安全部负责人)审核'),
            ('fg','fg_by','fg_at','fg_remark','分管负责人批准'),
            ('director','director_by','director_at','director_remark','安全总监(李四)批准'),
        ],
        '三级': [
            ('dept_head','final_by','final_at','final_remark','科室负责人同意'),
            ('user7','safety_by','safety_at','safety_remark','安全部(安全部负责人)审核'),
            ('fg','fg_by','fg_at','fg_remark','分管负责人批准'),
            ('director','director_by','director_at','director_remark','安全总监(李四)批准'),
        ],
        '特级': [
            ('dept_head','eng_dept_head_by','eng_dept_head_at','eng_dept_head_remark','工程科室负责人审核'),
            ('user7','safety_by','safety_at','safety_remark','安全部(安全部负责人)审核'),
            ('fg','fg_by','fg_at','fg_remark','分管领导审批'),
            ('director','director_by','director_at','director_remark','安全总监+主要负责人(李四)审批'),
            ('fg','final_by','final_at','final_remark','报公司分管领导审批'),
        ],
    },
    'elec': {  # 临时用电 —— 全内部链
        'default': [
            ('user7','safety_by','safety_at','safety_remark','安全部(安全部负责人)审核'),
            ('shebei','director_by','director_at','director_remark','设备部负责人(安全部负责人)审批'),
            ('director','final_by','final_at','final_remark','安全总监(李四)审批'),
        ],
    },
    'dig': {  # 动土
        'default': [
            ('dept_safety','safety_by','safety_at','safety_remark','科室安全员审核'),
            ('user7','director_by','director_at','director_remark','安全部(安全部负责人)同意'),
            ('dept_head','final_by','final_at','final_remark','科室负责人批准'),
        ],
    },
}

# ============ 角色判定（含科室隔离）============
def perm_for_role(role, u, row):
    """判断 u 能否以 role 身份审批 row。row 需含 eng_dept / dept"""
    eng = (row['eng_dept'] if 'eng_dept' in row.keys() else (row['dept'] or '')) or ''
    if role == 'dept_safety':
        return u in DEPT_SAFETY_REVIEWERS.get(eng, [])
    if role == 'dept_head':
        return u in DEPT_HEAD_REVIEWERS.get(eng, [])
    if role == 'user7':  return u == SAFETY_LEAD
    if role == 'director': return u == DIRECTOR
    if role == 'fg':       return u == FENGGUAN
    if role == 'shebei':   return u == SHEBEI
    return False

def get_chain(chain_key, level):
    ch = CHAINS.get(chain_key, {})
    if not ch: return []
    return ch.get(level, ch.get('default', []))

def current_step(chain, step):
    """返回当前待批步骤的 (role_key, label) 或 None(已终审)"""
    if step is None: step = 0
    if step >= len(chain): return None
    return chain[step]

# ============ 审批动作 ============
def ensure_approval_columns(conn):
    """补齐当前审批链使用的列，保留已经存在的字段和历史记录。"""
    for kind in ('hotwork', 'elec', 'dig', 'high', 'lift'):
        table = kind + '_tickets'
        known = {r[1] for r in conn.execute(f'PRAGMA table_info({table})')}
        fields = {field for chain in CHAINS[kind].values() for step in chain for field in step[1:4]}
        if 'step' not in known:
            conn.execute(f'ALTER TABLE {table} ADD COLUMN step INTEGER DEFAULT 0')
        for field in sorted(fields - known):
            conn.execute(f'ALTER TABLE {table} ADD COLUMN {field} TEXT')


def run_approve(conn, table, tid, u, action, remark, chain_key, level_col='level', expected_step=None):
    """执行审批。返回 (ok:bool, error:str)"""
    if action not in ('approve', 'reject'):
        return False, '请选择同意或驳回'
    row = conn.execute(f"SELECT * FROM {table} WHERE id=?", (tid,)).fetchone()
    if not row:
        return False, '票不存在'
    if row['status'] != 'pending':
        return False, '状态已变更，请刷新'
    # level 列可能不存在（动土/临时用电不分级），兜底为空字符串走 default 链
    try:
        level = row[level_col] or ''
    except Exception:
        level = ''
    chain = get_chain(chain_key, level)
    if not chain:
        return False, '未配置审批链'
    step = row['step'] or 0
    if expected_step is not None and expected_step != step:
        return False, '审批步骤已变更，请刷新'
    cur = current_step(chain, step)
    if cur is None:
        return False, '已终审'
    role_key, by_col, at_col, remark_col, label = cur
    if not perm_for_role(role_key, u, row):
        return False, '无权限'
    if row['applicant_user'] == u:
        return False, '不能审批自己提交的票'
    if action == 'approve':
        new_step = step + 1
        new_status = 'approved' if new_step >= len(chain) else 'pending'
        cur = conn.execute(
            f"UPDATE {table} SET step=?, status=?, {by_col}=?, {at_col}=datetime('now','localtime'), {remark_col}=? "
            "WHERE id=? AND status='pending' AND COALESCE(step,0)=?",
            (new_step, new_status, u, remark or '同意', tid, step))
    else:
        cur = conn.execute(
            f"UPDATE {table} SET status='rejected', {by_col}=?, {at_col}=datetime('now','localtime'), {remark_col}=? "
            "WHERE id=? AND status='pending' AND COALESCE(step,0)=?",
            (u, remark, tid, step))
    if cur.rowcount != 1:
        conn.rollback()
        return False, '状态已变更，请刷新'
    conn.commit()
    return True, None

def fetch_pending(conn, table, u, chain_key, level_col='level', eng_col='eng_dept'):
    """返回 u 当前能审批的待办票列表（科室隔离）"""
    rows = conn.execute(f"SELECT * FROM {table} WHERE status='pending'").fetchall()
    out = []
    for r in rows:
        try:
            lv = r[level_col] or ''
        except Exception:
            lv = ''
        chain = get_chain(chain_key, lv)
        cur = current_step(chain, r['step'] or 0)
        if not cur: continue
        role_key, *_ = cur
        if perm_for_role(role_key, u, r):
            out.append(r)
    return out

def count_pending(conn, table, u, chain_key, level_col='level', eng_col='eng_dept'):
    return len(fetch_pending(conn, table, u, chain_key, level_col, eng_col))

def detail_perms(u, row, chain_key, level_col='level'):
    """详情页：返回 (can_approve:bool, cur_label:str, is_final:bool, cur_role)"""
    if row['status'] != 'pending':
        return False, '', True, None
    try:
        lv = row[level_col] or ''
    except Exception:
        lv = ''
    chain = get_chain(chain_key, lv)
    cur = current_step(chain, row['step'] or 0)
    if not cur:
        return False, '', True, None
    role_key, by_col, at_col, remark_col, label = cur
    if row['applicant_user'] == u:
        return False, label, False, role_key
    return perm_for_role(role_key, u, row), label, False, role_key
