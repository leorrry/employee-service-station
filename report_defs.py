# -*- coding: utf-8 -*-
"""报表定义（小站与归档器共用）—— 目录结构完全复刻业务方手搓的命名。

period_key 约定：
  monthly / single -> 'YYYY-MM'
  quarter          -> 'YYYY-Qn'
  weekly           -> 'YYYY-MM-DD'（该周期周一）
"""
from datetime import datetime, timedelta

H = 'H'

REPORTS = {
    'pipe_done': {
        'name': '各管道科完工工程统计表',
        'short': '完工工程统计',
        'root': '2026各管道科完工工程统计表（月初，计划，完成）/2026每月完工工程统计表',
        'kind': 'monthly',
        'deadline': '次月1-5号',
        'period_offset': -1,   # 11月报的是10月计划/完成
        'depts': ['运维一队', '运维二队', '运维三队', '运维四队', '运维五队'],
        'dept_level': True, 'dept_fmt': '{n}科',
        'period_fmt': '{m}月',
    },
    'pipe_month': {
        'name': '每月管道工程报表',
        'short': '管道工程月报',
        'root': '2026每月管道工程报表（每月）',
        'kind': 'monthly',
        'deadline': '每月20号',
        'depts': ['运维一队', '运维二队', '运维三队', '运维四队', '运维五队'],
        'dept_level': False, 'period_fmt': '{m}月管道工程汇总',
    },
    'pipe_len': {
        'name': '管道长度统计及明细',
        'short': '管道长度统计',
        'root': '2026管道长度统计及明细（计划部）',
        'kind': 'monthly',
        'deadline': '每月20号',
        'depts': ['计划部'],
        'dept_level': False, 'period_fmt': '{m}月',
    },
    'waste': {
        'name': '建筑垃圾运输统计',
        'short': '建筑垃圾统计',
        'root': '2026建筑垃圾运输统计（每月）',
        'kind': 'monthly',
        'deadline': '每月20号',
        'depts': ['运维一队', '运维二队', '运维三队', '运维四队', '运维五队', '运维六队'],
        'dept_level': False, 'period_fmt': '{m}月',
        'allow_none': True,
    },
    'review': {
        'name': '每月工作综述（工作简报）',
        'short': '工作综述',
        'root': '2026每月工作综述（每月）',
        'kind': 'monthly',
        'deadline': '每月20-25号',
        'depts': ['运维一队', '运维二队', '运维三队', '运维四队', '运维五队', '运维六队'],
        'dept_level': False, 'period_fmt': '2026.{m}各科综述',
    },
    'site': {
        'name': '在建工地统计',
        'short': '在建工地',
        # root 照抄业务方现有同步目录名（原名里的"每周"是笔误，实际每月15号）
        'root': '2026在建工地统计（每月15号）',
        'kind': 'monthly',
        'deadline': '每月15号（遇周末顺延）',
        'depts': ['运维一队', '运维二队', '运维三队', '运维四队', '运维五队'],
        'dept_level': False, 'period_fmt': '{y}.{m:02d}.{d:02d}',
        'due_day': 15,
    },
    'star': {
        'name': '星级考核',
        'short': '星级考核',
        'root': '2026年度星级考核',
        'kind': 'quarter',
        'deadline': '每季度末月25号',
        'depts': ['运维一队', '运维二队', '运维三队', '运维四队', '运维五队', '运维六队',
                  '仓储部', '安全部', '维修部', '设备部', '计划部'],
        'dept_level': False, 'period_fmt': '{y}第{q}季度星级考核',
    },
    'info': {
        'name': '信息报送',
        'short': '内网信息',
        'root': '2026信息',
        'kind': 'monthly',
        'deadline': '每月25号',
        'depts': None,   # 全科室
        'dept_level': True, 'dept_fmt': '{n}科信息',
        'period_fmt': '{m}月',
    },
    'weekly': {
        'name': '各科每周工作情况',
        'short': '每周工作情况',
        'root': '各科每周工作情况（每周三）',
        'kind': 'weekly',
        'deadline': '每周三 17:00',
        # depts=None：所有科室都能看见、都能交（2026.11.4 业务方纠正：不整合 ≠ 不让人看）
        # summary_depts：真正整合进汇总正文的 9 个科室，只用来算进度
        'depts': None,
        'summary_depts': ['运维一队', '运维二队', '运维三队', '运维四队', '运维五队', '运维六队',
                          '维修部', '安全部', '计划部'],
        'dept_level': False, 'period_fmt': '{md}-{ed}',
        # 2026.11.5 业务方定：必交表，不能标「本月无此项」
    },
    'canteen': {
        'name': '食堂测评',
        'short': '食堂测评',
        'root': '2026食堂测评',
        'kind': 'single',
        'deadline': '不定期',
        'depts': None,
        'dept_level': True, 'dept_fmt': '各科',
        'period_fmt': '2026.{m}食堂测评',
    },
}

ORDER = ['pipe_done', 'pipe_month', 'pipe_len', 'waste', 'review',
         'site', 'info', 'weekly', 'canteen', 'star']

DEPT_NUM = {
    '运维一队': '一', '运维二队': '二', '运维三队': '三',
    '运维四队': '四', '运维五队': '五', '运维六队': '六',
}
DEPT_NUM_TO_FULL = {v: k for k, v in DEPT_NUM.items()}


def dept_short(dept):
    """运维一队 -> 一；其余（计划部/仓储部…）原样"""
    return DEPT_NUM.get(dept, dept)


def dept_from_dirname(name):
    """'一科' / '一科信息' -> '运维一队'；认不出返回 None"""
    n = (name or '').strip()
    if n.startswith(H):
        n = n[1:]
    for suf in ('信息',):
        if n.endswith(suf):
            n = n[:-len(suf)]
    m = __import__('re').match(r'^([一二三四五六])科$', n)
    if m:
        return DEPT_NUM_TO_FULL.get(m.group(1))
    return None


ALL_DEPTS = ['运维一队', '运维二队', '运维三队', '运维四队', '运维五队', '运维六队',
             '仓储部', '安全部', '维修部', '设备部', '计划部']
DEPT_ORDER = {d: i for i, d in enumerate(ALL_DEPTS)}
DEPT_ALIAS = {'预算': '计划部', '保管': '仓储部', '安全监管': '安全部',
              '安监': '安全部', '抢修': '维修部', '设备': '设备部'}


def guess_dept(*names):
    """从目录名/文件名里认出是哪个科室交的；认不出返回 ''

    2026.11.6 业务方定：分两轮认。
    第一轮只认硬标识 —— 「科室信息」这种目录名 / 「运维四队」这种全称。
    全都认不出，第二轮才用「预算」「抢修」「设备」这类模糊别名。
    不这么分，《…压力管道抢修任务.docx》装在「科室信息」文件夹里，
    会被文件名里的「抢修」抢走判成维修部，四科那份就凭空没了。
    """
    cand = []
    for s in names:
        if not s:
            continue
        t = s[1:] if s.startswith(H) else s
        d = dept_from_dirname(t)
        if d:
            cand.append(d)
            continue
        for full in ALL_DEPTS:
            if full in t:
                cand.append(full)
                break
    if cand:
        return cand[0]
    for s in names:
        if not s:
            continue
        t = s[1:] if s.startswith(H) else s
        for full, num in DEPT_NUM.items():
            if (num + '科') in t:
                return full
        for al, full in DEPT_ALIAS.items():
            if al in t:
                return full
    return ''


# ---------------------------------------------------------------- 详情页展示规则
# 2026.11.6 业务方定（信息报送）
#   1. 只认文档（doc/docx/txt），图片、pdf 一律不进「文件」列表
#   2. 综合部改写过的，只显示改写版
#   3. 没改过的，只显示一份（最新那份）
#   4. 计划部、安全部是「一人一篇 / 一事一篇」，全留
# 只对 DISPLAY_ONEFILE 里的报表生效，其余报表原样返回，不受影响。
_RE_Q = None

DOC_EXT = ('.doc', '.docx', '.txt')
DISPLAY_ONEFILE = ('info',)
DISPLAY_KEEP_ALL = {'info': ('计划部', '安全部')}


def _disp_base(name):
    """判重用的基名：剥掉 H 前缀、科室前缀、(1)/-副本 后缀。
    只用来把同一个文件的多份副本并成一份，标题不同的绝不合并。"""
    _re = __import__('re')
    n = (name or '').strip()
    if n.startswith(H):
        n = n[1:]
    n = _re.sub(r'^(?:工程)?[一二三四五六]科(?:信息)?', '', n)
    n = _re.sub(r'\s*\(\d{1,2}\)(\s*-\s*副本)?$', '', n)
    n = _re.sub(r'\s*-\s*副本$', '', n)
    n = _re.sub(r'\.(docx?|txt)$', '', n, flags=_re.I)
    return n.strip().lower()


def _disp_score(f, dept):
    """同科室多篇候选、又没有改写版时，判断哪篇最像正式上报件。
    标题里明说「信息」的最像；带科室名的次之；实在都没有就靠修改时间。"""
    n = f.get('name') or ''
    s = 0
    if '信息' in n:
        s += 10
    if dept and dept in n:
        s += 5
    short = dept_short(dept or '')
    if short and short != dept and (short + '科') in n:
        s += 5
    return s


def pick_display_files(code, dept, files, period_name=''):
    """一个科室某一期，详情页到底该显示哪几个文件。

    files 每项至少要有 name；有 mtime（'YYYY-MM-DD HH:MM'）就按它取最新。
    period_name 是周期名（如 '9月'），用来避开「本期目录里混进来的别的东西」。
    """
    fs = [f for f in (files or []) if (f.get('name') or '').strip()]
    if code not in DISPLAY_ONEFILE:
        return fs
    _re = __import__('re')
    fs = [f for f in fs if _re.search(r'\.(docx?|txt)$', f.get('name') or '', _re.I)]
    # 「样文」「模板」是给人套格式用的样板，不是上报件，一律不算
    fs = [f for f in fs if not _re.search(r'样文|模板|样板', f.get('name') or '')]
    if not fs:
        return []
    keep_all = (dept or '') in (DISPLAY_KEEP_ALL.get(code) or ())
    if not keep_all:
        rw = [f for f in fs if '综合部改写' in (f.get('name') or '')]
        if rw:
            # 2026.11.18 改写版只有在它本身就是最新那稿时才独占显示；
            # 若之后又有更新的稿子（业务方改名后的定稿），按最新取，别把新稿压掉。
            newest = max((f.get('mtime') or '') for f in fs)
            if max((f.get('mtime') or '') for f in rw) >= newest:
                fs = rw
    best = {}
    for f in fs:
        k = _disp_base(f.get('name'))
        cur = best.get(k)
        if cur is None or (f.get('mtime') or '') > (cur.get('mtime') or ''):
            best[k] = f
    out = list(best.values())
    if not keep_all and len(out) > 1:
        # 目录里混进别的月份的东西时（比如把会议纪要扔进了「9月/五科信息」），
        # 先挑修改时间落在本周期内的，再从中取最新；一条都没有才退回全部取最新。
        pool = out
        _pm = _re.match(r'^(\d{1,2})月$', period_name or '')
        if _pm:
            _mm = '%02d' % int(_pm.group(1))
            _in = [f for f in out if (f.get('mtime') or '')[5:7] == _mm]
            if _in:
                pool = _in
        out = [max(pool, key=lambda x: (x.get('mtime') or '', _disp_score(x, dept)))]
    out.sort(key=lambda x: (x.get('mtime') or ''), reverse=True)
    return out


def period_sort_key(name):
    """周期目录名 -> [年, 月, 日]，用于往期倒序排列"""
    import re as _re
    s = (name or '').strip()
    y = 0
    m = d = 0
    my = _re.search(r'(20\d{2})', s)
    if my:
        y = int(my.group(1))
    else:
        y = datetime.now().year
    q = _re.search(r'第?([一二三四1-4])季度', s)
    if q:
        qm = {'一': 3, '二': 6, '三': 9, '四': 12, '1': 3, '2': 6, '3': 9, '4': 12}
        return [y, qm.get(q.group(1), 0), 0]
    m1 = _re.search(r'(\d{1,2})\s*月', s)
    if m1:
        m = int(m1.group(1))
    else:
        m3 = _re.search(r'(20\d{2})[.\-](\d{1,2})(?:[.\-](\d{1,2}))?', s)
        if m3:
            m = int(m3.group(2))
            if m3.group(3):
                d = int(m3.group(3))
        else:
            m4 = _re.search(r'(\d{1,2})[.\-](\d{1,2})', s)
            if m4:
                m = int(m4.group(1))
                d = int(m4.group(2))
    if m > 12 or m < 1:
        m, d = 0, 0
    return [y, m, d]


def _shift_month(dt, months):
    y, m = dt.year, dt.month + months
    while m < 1:
        m += 12; y -= 1
    while m > 12:
        m -= 12; y += 1
    import calendar as _c
    d = min(dt.day, _c.monthrange(y, m)[1])
    return dt.replace(year=y, month=m, day=d)


def period_key(cfg, now=None):
    """按报表类型算当前周期的 period_key"""
    now = now or datetime.now()
    off = cfg.get('period_offset') or 0
    if off:
        now = _shift_month(now, off)
    k = cfg['kind']
    if k in ('monthly', 'single'):
        return now.strftime('%Y-%m')
    if k == 'quarter':
        return '%d-Q%d' % (now.year, (now.month - 1) // 3 + 1)
    if k == 'weekly':
        monday = now - timedelta(days=now.weekday())
        return monday.strftime('%Y-%m-%d')
    raise ValueError(k)


def _week_parts(pkey):
    d0 = datetime.strptime(pkey, '%Y-%m-%d')
    d1 = d0 + timedelta(days=6)
    thu = d0 + timedelta(days=3)
    return {
        'y': d0.year, 'm': d0.month, 'd': d0.day,
        'md': '%d.%d' % (d0.month, d0.day),
        'ed': '%d.%d' % (d1.month, d1.day),
        'thu_y': thu.year, 'thu_m': thu.month, 'thu_d': thu.day,
    }


def period_dirname(cfg, pkey):
    """周期层目录名（不含 H 前缀）"""
    k = cfg['kind']
    if k in ('monthly', 'single'):
        y, m = pkey.split('-')[:2]
        kw = {'y': int(y), 'm': int(m)}
        if cfg.get('due_day'):
            kw['d'] = _due_shift(int(y), int(m), cfg['due_day']).day
        return cfg['period_fmt'].format(**kw)
    if k == 'quarter':
        y, q = pkey.split('-Q')
        return cfg['period_fmt'].format(y=int(y), q=int(q))
    if k == 'weekly':
        return cfg['period_fmt'].format(**_week_parts(pkey))
    raise ValueError(k)


def period_label(cfg, pkey):
    """给人看的周期名"""
    k = cfg['kind']
    if k in ('monthly', 'single'):
        y, m = pkey.split('-')[:2]
        return '%s年%s月' % (y, int(m))
    if k == 'quarter':
        y, q = pkey.split('-Q')
        return '%s年第%s季度' % (y, q)
    if k == 'weekly':
        return '（下周一起算）'
    return pkey


def h(name):
    return name if name.startswith(H) else H + name


# ===================== 截止日期（真实日期） =====================
# rule: (kind, value)  month=每月第N天 / week=周几(周一0) / quarter=季末 / none=无固定截止
DUE = {
    'pipe_done':  ('month', 5),
    'pipe_month': ('month', 20),
    'pipe_len':   ('month', 20),
    'waste':      ('month', 20),
    'review':     ('month', 25),
    'site':       ('month_wd', 15),  # 每月15号，遇周末顺延到之后第一个工作日
    'weekly':     ('week', 2),    # 周三
    'star':       ('quarter', 25),
    'info':       ('month', 25),
    'canteen':    ('none', 0),
}

WD = ['周一', '周二', '周三', '周四', '周五', '周六', '周日']


def _due_shift(y, m, day):
    """每月 day 号；遇周六/周日顺延到之后第一个工作日（只算周末，不含法定节假日）"""
    import calendar as _cal
    d = datetime(y, m, min(day, _cal.monthrange(y, m)[1]))
    if d.weekday() == 5:
        d = d + timedelta(days=2)
    elif d.weekday() == 6:
        d = d + timedelta(days=1)
    return d


def _at(d, hour=18):
    return d.replace(hour=hour, minute=0, second=0, microsecond=0)


def due_at(code, now=None):
    """报表本期最近截止时刻；无固定截止返回 None"""
    import calendar as _cal
    now = now or datetime.now()
    kind, val = DUE.get(code, ('none', 0))
    if kind == 'month':
        try:
            return _at(now.replace(day=val))
        except ValueError:
            return _at(now.replace(day=_cal.monthrange(now.year, now.month)[1]))
    if kind == 'month_wd':
        # 2026.11.13 业务方：每月15号，赶上周末顺延到之后第一个工作日
        return _at(_due_shift(now.year, now.month, val))
    if kind == 'week':
        # 2026.11.6 业务方：周报按【本周期】算截止，过了就是逾期。
        # 原写法 (val - weekday()) % 7 会把刚过截止的那天直接跳到下周，
        # 等于上周没交的事一笔勾销，卡片永远显示"下周截止"、永远不红。
        monday = now - timedelta(days=now.weekday())
        return _at(monday + timedelta(days=val))
    if kind == 'quarter':
        endm = ((now.month - 1) // 3 + 1) * 3
        last = _cal.monthrange(now.year, endm)[1]
        day = val if val else last
        return _at(now.replace(month=endm, day=min(day, last)))
    return None


# 卡片上带管理员手动开关的报表（2026.11.5 业务方：星级考核、食堂测评）
TOGGLEABLE = ('star', 'canteen')


def is_open(code, now=None):
    """该报表本期是否开放上报的【默认值】，可被管理员开关覆盖。

    星级只在季末月（3/6/9/12）开放；食堂测评默认关闭，按需手动开。
    """
    now = now or datetime.now()
    if code == 'star':
        return now.month in (3, 6, 9, 12)
    if code == 'canteen':
        return False
    return True


def open_hint(code, now=None):
    """暂未开放时，告诉用户什么时候开放"""
    import calendar as _cal
    now = now or datetime.now()
    if code == 'canteen':
        return '按需开放，等综合部通知'
    if code == 'star':
        m = now.month
        day = DUE.get('star', ('quarter', 25))[1] or 25
        for cand in (3, 6, 9, 12):
            if cand >= m:
                yy = now.year if cand >= m else now.year + 1
                return '%d月开放，%d号截止' % (cand, min(day, _cal.monthrange(yy, cand)[1]))
    return ''


def timeline_nodes(codes, now=None, limit=10):
    """本月报送日历：按真实日期聚合，今天及以后优先"""
    import calendar as _cal
    now = now or datetime.now()
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)

    def collect(yy, mm):
        out = {}
        ld = _cal.monthrange(yy, mm)[1]
        for code in codes:
            kind, val = DUE.get(code, ('none', 0))
            if kind == 'none':
                continue
            name = REPORTS[code]['short']
            if kind == 'month':
                d = min(val, ld)
                out.setdefault('%04d-%02d-%02d' % (yy, mm, d), []).append(name)
            elif kind == 'month_wd':
                dt = _due_shift(yy, mm, val)
                out.setdefault(dt.strftime('%Y-%m-%d'), []).append(name)
            elif kind == 'week':
                for dd in range(1, ld + 1):
                    dt = datetime(yy, mm, dd)
                    if dt.weekday() == val:
                        out.setdefault(dt.strftime('%Y-%m-%d'), []).append(name)
            elif kind == 'quarter' and mm in (3, 6, 9, 12):
                d = min(val, ld) if val else ld
                out.setdefault('%04d-%02d-%02d' % (yy, mm, d), []).append(name)
        return out

    y, m = now.year, now.month
    nodes = collect(y, m)
    tkey = today.strftime('%Y-%m-%d')
    nodes.setdefault(tkey, [])
    keys = sorted(k for k in nodes if datetime.strptime(k, '%Y-%m-%d') >= today)[:limit]
    if len(keys) < 3:
        ny, nm = (y, m + 1) if m < 12 else (y + 1, 1)
        keys += sorted(collect(ny, nm))[:limit - len(keys)]

    res = []
    for k in keys:
        dt = datetime.strptime(k, '%Y-%m-%d')
        res.append({
            'key': k, 'md': '%02d' % dt.day, 'mon': dt.month,
            'wd': WD[dt.weekday()],
            'today': dt.date() == today.date(),
            'names': nodes.get(k, []) or ['今天'],
            'n': len(nodes.get(k, [])),
        })
    return res
