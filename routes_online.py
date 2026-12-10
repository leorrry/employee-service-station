# -*- coding: utf-8 -*-
"""在线统计（2026.11.27 业务方定）—— 科室在网页上直接填自己那一组，系统自动汇总成 Excel。

与「上传表格」的分工（routes_reports.py 那套不动）：
    上传表格 —— 科室把做好的 Word/Excel 传上来，综合部汇总归档
    在线统计 —— 科室直接在网页上填，手机电脑都能填，综合部一键导出成表

第一张表：工程进度一览表（在建工程进度），按月一期。
    · 每科只填/只看自己科室的行；综合部（ADMINS）看全部、可代填
    · 累计完成默认 = 上月累计 + 本月完成产值
    · 完成进度默认 = 累计完成 ÷ 总预算
    · 导出 xlsx 完全复刻《本单位2026年工程进度一览表》：每期一个分表
"""
import io
import os
import re
from datetime import datetime

from flask import (jsonify, render_template, redirect, request, session,
                   send_file, url_for, Response)
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, Side

from core import app, get_db, _clean_dept, ADMINS

# ---------------------------------------------------------------- 表定义
TABLES = {
    'progress': {
        'code': 'progress',
        'name': '工程进度一览表',
        'short': '工程进度',
        'sub': '在建工程进度',
        'title_fmt': '本单位{y}年{m}月{sub}一览表',
        'sheet_fmt': '{ym}{sub}',
        'depts': ['运维一队', '运维二队', '运维三队', '运维四队', '运维五队', '运维六队'],
        'desc': '在建工程本月完成情况',
    },
}
ORDER = ['progress']


# ---------------------------------------------------------------- 数据表
def _ensure():
    c = get_db()
    c.executescript('''
    CREATE TABLE IF NOT EXISTS online_rows (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      table_code TEXT NOT NULL,
      period_key TEXT NOT NULL,
      dept TEXT NOT NULL,
      seq INTEGER NOT NULL DEFAULT 1,
      name TEXT DEFAULT '',
      budget REAL,
      month_work TEXT DEFAULT '',
      month_value REAL,
      cum_value REAL,
      progress REAL,
      updated_by TEXT DEFAULT '',
      updated_at TEXT DEFAULT ''
    );
    CREATE UNIQUE INDEX IF NOT EXISTS idx_or_key
      ON online_rows(table_code, period_key, dept, seq);
    CREATE INDEX IF NOT EXISTS idx_or_p
      ON online_rows(table_code, period_key);
    ''')
    c.commit()
    c.close()


try:
    _ensure()
except Exception:
    pass


# ---------------------------------------------------------------- 工具
def _me():
    u = session.get('username')
    if not u:
        return None
    c = get_db()
    row = c.execute('SELECT username, display_name, dept FROM users WHERE username=?', (u,)).fetchone()
    c.close()
    if not row:
        return None
    return {'username': row['username'],
            'name': row['display_name'] or row['username'],
            'dept': _clean_dept(row['dept'] or '')}


# 2026.11.27 业务方定：张总在报表中心只读 —— 能看全部报表、总表、归档、导出，
# 但不上传、不开关上报、不代填、不改在线数据。写权限一律只走 ADMINS（站长）。
# 以后再加只读领导，往 _REPORTS_READERS 里补名字即可。
REPORTS_DELEGATE = 'user4'
_REPORTS_READERS = (REPORTS_DELEGATE,)


def can_write_reports():
    """报表中心的写权限：开关上报、上传、删改。只有站长。"""
    return session.get('username') in ADMINS


def can_manage_reports():
    """报表中心的「最高可看」：站长 + 只读领导。只看不改。"""
    username = session.get('username')
    return username in ADMINS or username in _REPORTS_READERS


def is_readonly_leader():
    """只读领导：能看全部报表/总表/归档/导出，但不上传、不开关、不代填、不改数据。
    普通职工不算（他们照常传自己科室的表）。"""
    username = session.get('username')
    return username in _REPORTS_READERS and username not in ADMINS


# 在线申报「可代填全部科室」白名单：除管理员外，业务方指定的综合部人员同权
# 2026.11.27 业务方：张三要能看到并使用「编辑填报」
FILL_ALL = ('lilingrui',)


def _can_fill_all():
    # 写权限：站长 + 业务方点名的代填人；只读领导不在此列
    return can_write_reports() or session.get('username') in FILL_ALL


def _office():
    """综合部全员可看总表和导出，跨科室代填另行判断。"""
    if can_manage_reports():
        return True
    me = _me()
    return bool(me and me['dept'] == '综合部')


def _period_now():
    return datetime.now().strftime('%Y-%m')


def _period_ok(pk):
    return bool(re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', pk or ''))


def _period_label(pk):
    y, m = pk.split('-')
    return '%d年%d月' % (int(y), int(m))


def _period_prev(pk):
    y, m = int(pk[:4]), int(pk[5:7])
    m -= 1
    if m == 0:
        y, m = y - 1, 12
    return '%04d-%02d' % (y, m)


def _num(v):
    if v is None:
        return None
    s = str(v).strip().replace(',', '').replace('，', '')
    if s in ('', '-', '—', '无'):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _frac(v):
    """完成进度：填 95 或 0.95 都收，落库存 0~1"""
    n = _num(v)
    if n is None:
        return None
    if n > 1.00001:
        n = n / 100.0
    return round(max(0.0, min(1.5, n)), 4)


def _load(code, pk, dept=None):
    c = get_db()
    sql = 'SELECT * FROM online_rows WHERE table_code=? AND period_key=?'
    args = [code, pk]
    if dept:
        sql += ' AND dept=?'
        args.append(dept)
    sql += ' ORDER BY dept, seq'
    rows = [dict(r) for r in c.execute(sql, args).fetchall()]
    c.close()
    return rows


def _filled_depts(code, pk):
    c = get_db()
    rs = c.execute('SELECT dept, COUNT(*) n FROM online_rows '
                   'WHERE table_code=? AND period_key=? GROUP BY dept', (code, pk)).fetchall()
    c.close()
    return {r['dept']: r['n'] for r in rs}


# ---------------------------------------------------------------- 报表中心上的卡片
def online_cards(me, admin=False, office=False, pk=None):
    """给报表中心首页用的「在线统计」板块数据"""
    pk = pk or _period_now()
    out = []
    for code in ORDER:
        cfg = TABLES[code]
        filled = _filled_depts(code, pk)
        mine = filled.get(me['dept'], 0) if me else 0
        in_scope = bool(admin or office or (me and me['dept'] in cfg['depts']))
        if mine:
            st, cls = '已填 %d 项' % mine, 'okc'
        elif admin or office:
            st, cls = '', ''
        elif not in_scope:
            st, cls = '非本科室填报', ''
        else:
            st, cls = '还没填', ''
        out.append({
            'code': code,
            'name': cfg['name'],
            'sub': cfg['sub'],
            'desc': cfg['desc'],
            'period_label': _period_label(pk),
            'mine': mine,
            'filled_n': len(filled),
            'depts_n': len(cfg['depts']),
            'in_scope': in_scope,
            'state_text': st,
            'state_cls': cls,
        })
    return out


# ---------------------------------------------------------------- 页面


@app.route('/reports/online/<code>')
def online_edit(code):
    me = _me()
    if not me:
        return redirect(url_for('login'))
    cfg = TABLES.get(code)
    if not cfg:
        return redirect(url_for('online_home'))
    admin = _can_fill_all()
    # 只有汇总权限的综合部人员直接进入总表。
    if not admin and _office():
        return redirect(url_for('online_view', code=code))
    pk = request.args.get('p') or _period_now()
    if not _period_ok(pk):
        pk = _period_now()
    dept = (request.args.get('d') or '').strip()
    if admin:
        if dept not in cfg['depts']:
            dept = me['dept'] if me['dept'] in cfg['depts'] else cfg['depts'][0]
    else:
        dept = me['dept']
        if dept not in cfg['depts']:
            return '本科室不在本表填报范围', 403

    rows = _load(code, pk, dept)
    carried = False
    if not rows:
        # 本期还没填：把上一期的工程行带过来当底稿（名称/预算/累计），本月数留空
        prev = _load(code, _period_prev(pk), dept)
        if prev:
            carried = True
            rows = [{'name': r['name'], 'budget': r['budget'], 'month_work': '',
                     'month_value': None, 'cum_value': r['cum_value'],
                     'progress': r['progress'], 'base_cum': r['cum_value'],
                     'seq': r['seq']} for r in prev]

    # 每行的「上月累计」基准：按工程名称对上期的累计完成
    prev_map = {r['name']: r['cum_value'] for r in _load(code, _period_prev(pk), dept)}
    for i, r in enumerate(rows, 1):
        r['seq'] = i
        if not carried:
            r['base_cum'] = prev_map.get(r['name'])
        r['saved'] = not carried

    filled = _filled_depts(code, pk)
    return render_template('online_edit.html', me=me, cfg=cfg, code=code,
                           period=pk, period_label=_period_label(pk),
                           prev_label=_period_label(_period_prev(pk)),
                           dept=dept, rows=rows, carried=carried, is_admin=admin,
                           depts=cfg['depts'], filled=filled)


# ---------------------------------------------------------------- 接口
@app.route('/api/online/save', methods=['POST'])
def online_save():
    me = _me()
    if not me:
        return jsonify(ok=False, msg='请先登录'), 401
    d = request.get_json(silent=True) or {}
    code = d.get('table') or 'progress'
    cfg = TABLES.get(code)
    if not cfg:
        return jsonify(ok=False, msg='表不存在'), 400
    pk = d.get('period') or _period_now()
    if not _period_ok(pk):
        return jsonify(ok=False, msg='期次不对'), 400
    admin = _can_fill_all()
    dept = (d.get('dept') or '').strip() or me['dept']
    if dept not in cfg['depts']:
        return jsonify(ok=False, msg='科室不在填报范围'), 403
    if not admin and dept != me['dept']:
        return jsonify(ok=False, msg='只能填本科室'), 403
    # 2026.11.27 业务方定：往期一律只读，补录历史只有站长能改；代填和只读领导都不行
    if pk != _period_now() and not can_write_reports():
        return jsonify(ok=False, msg='往期只读，只能填当月'), 403

    rows = d.get('rows')
    if not isinstance(rows, list):
        return jsonify(ok=False, msg='数据格式不对'), 400
    if len(rows) > 80:
        return jsonify(ok=False, msg='单科室超过 80 行，请分开报'), 400

    clean = []
    for i, r in enumerate(rows, 1):
        if not isinstance(r, dict):
            continue
        name = (r.get('name') or '').strip()[:120]
        work = (r.get('month_work') or '').strip()[:600]
        if not name and not work:
            continue          # 整行空白直接跳过
        if not name:
            return jsonify(ok=False, msg='第 %d 行缺工程名称' % i), 400
        clean.append({
            'seq': len(clean) + 1,
            'name': name,
            'budget': _num(r.get('budget')),
            'month_work': work,
            'month_value': _num(r.get('month_value')),
            'cum_value': _num(r.get('cum_value')),
            'progress': _frac(r.get('progress')),
        })

    now = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    c = get_db()
    try:
        c.execute('DELETE FROM online_rows WHERE table_code=? AND period_key=? AND dept=?',
                  (code, pk, dept))
        for r in clean:
            c.execute('INSERT INTO online_rows (table_code, period_key, dept, seq, name, budget,'
                      ' month_work, month_value, cum_value, progress, updated_by, updated_at)'
                      ' VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                      (code, pk, dept, r['seq'], r['name'], r['budget'], r['month_work'],
                       r['month_value'], r['cum_value'], r['progress'], me['username'], now))
        c.commit()
    except Exception as e:
        c.rollback()
        c.close()
        app.logger.exception('online save failed')
        return jsonify(ok=False, msg='保存失败，请重试'), 500
    c.close()
    return jsonify(ok=True, msg='已保存（%s %s，%d 项）' % (dept, _period_label(pk), len(clean)),
                   n=len(clean))


# ---------------------------------------------------------------- 导出
_THIN = Side(style='thin', color='FF000000')
_BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)
_F_TITLE = Font(name='方正小标宋_GBK', size=20)
_F_HEAD = Font(name='黑体', size=12)
_F_BODY = Font(name='仿宋_GB2312', size=11)
_F_DEPT = Font(name='仿宋_GB2312', size=12, bold=True)
_F_SUM = Font(name='仿宋_GB2312', size=12, bold=True)
_C = Alignment(horizontal='center', vertical='center', wrap_text=True)
_L = Alignment(horizontal='left', vertical='center', wrap_text=True)
_WIDTHS = {'A': 4.9, 'B': 10.3, 'C': 35.9, 'D': 10.0, 'E': 36.5,
           'F': 12.9, 'G': 11.6, 'H': 13.0}


def _write_sheet(ws, cfg, pk, rows):
    y, m = int(pk[:4]), int(pk[5:7])
    ym = '%d%02d' % (y, m)
    ws.merge_cells('A1:H1')
    ws['A1'] = cfg['title_fmt'].format(y=y, m=m, sub=cfg['sub'])
    ws['A1'].font = _F_TITLE
    ws['A1'].alignment = _C
    ws.row_dimensions[1].height = 43

    heads = ['序号', '科室', '工程名称', '总预算（万元）', '本月工作',
             '本月完成产值（万元）', '累计完成（万元）', '完成进度']
    for i, h in enumerate(heads, 1):
        c = ws.cell(2, i, h)
        c.font = _F_HEAD
        c.alignment = _C
        c.border = _BORDER
    ws.row_dimensions[2].height = 30

    by_dept = {}
    for r in rows:
        by_dept.setdefault(r['dept'], []).append(r)

    r = 3
    seq = 0
    for dept in cfg['depts']:
        items = by_dept.get(dept) or []
        if not items:
            continue
        start = r
        for it in items:
            seq += 1
            vals = [seq, dept if r == start else '', it.get('name') or '',
                    it.get('budget'), it.get('month_work') or '',
                    it.get('month_value'), it.get('cum_value'), it.get('progress')]
            for ci, v in enumerate(vals, 1):
                c = ws.cell(r, ci, v)
                c.border = _BORDER
                c.font = _F_BODY
                c.alignment = _L if ci in (3, 5) else _C
                if ci == 8:
                    c.number_format = '0%'
            r += 1
        end = r - 1
        if end > start:
            ws.merge_cells(start_row=start, start_column=2, end_row=end, end_column=2)
        ws.cell(start, 2).font = _F_DEPT
        ws.cell(start, 2).alignment = _C
        # 科室合计行
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=3)
        c = ws.cell(r, 1, '科室合计')
        c.font = _F_SUM
        c.alignment = _C
        for ci in (1, 2, 3, 4, 5, 6, 7, 8):
            ws.cell(r, ci).border = _BORDER
        ws.cell(r, 4, '=SUM(D%d:D%d)' % (start, end)).font = _F_BODY
        ws.cell(r, 4).alignment = _C
        ws.cell(r, 6, '=SUM(F%d:F%d)' % (start, end)).font = _F_BODY
        ws.cell(r, 6).alignment = _C
        ws.cell(r, 7, '=SUM(G%d:G%d)' % (start, end)).font = _F_BODY
        ws.cell(r, 7).alignment = _C
        r += 1

    for col, w in _WIDTHS.items():
        ws.column_dimensions[col].width = w
    ws.freeze_panes = 'A3'
    return r


@app.route('/api/online/export')
def online_export():
    me = _me()
    if not me:
        return redirect(url_for('login'))
    if not _office():
        return '只有综合部能导出', 403
    code = request.args.get('table') or 'progress'
    cfg = TABLES.get(code)
    if not cfg:
        return '表不存在', 404
    period = request.args.get('period') or _period_now()
    year = request.args.get('year') or ''
    wb = Workbook()

    if year and re.fullmatch(r'\d{4}', year):
        pk_list = [p for p in _year_periods(code, year)]
        if not pk_list:
            return '这一年还没有填报数据', 404
        first = True
        for pk in pk_list:
            rows = _load(code, pk)
            if not rows:
                continue
            ws = wb.active if first else wb.create_sheet()
            y, m = int(pk[:4]), int(pk[5:7])
            ws.title = '%d%02d%s' % (y, m, cfg['sub'])
            _write_sheet(ws, cfg, pk, rows)
            first = False
        if first:
            return '这一年还没有填报数据', 404
        fn = '本单位%s年%s一览表（分月）' % (year, cfg['sub'])
    else:
        if not _period_ok(period):
            return '期次不对', 400
        rows = _load(code, period)
        if not rows:
            return '这一期还没有科室填报', 404
        y, m = int(period[:4]), int(period[5:7])
        ws = wb.active
        ws.title = '%d%02d%s' % (y, m, cfg['sub'])
        _write_sheet(ws, cfg, period, rows)
        fn = cfg['title_fmt'].format(y=y, m=m, sub=cfg['sub'])

    bio = io.BytesIO()
    wb.save(bio)
    bio.seek(0)
    return send_file(bio, as_attachment=True, download_name=fn + '.xlsx',
                     mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')


def _year_periods(code, year):
    c = get_db()
    rs = c.execute("SELECT DISTINCT period_key FROM online_rows WHERE table_code=? "
                   "AND period_key LIKE ? ORDER BY period_key", (code, year + '-%')).fetchall()
    c.close()
    return [r['period_key'] for r in rs]


def _all_periods(code):
    """所有有数据的期次（倒序），给综合部看往期用"""
    c = get_db()
    rs = c.execute("SELECT period_key, COUNT(*) n FROM online_rows WHERE table_code=? "
                   "GROUP BY period_key ORDER BY period_key DESC", (code,)).fetchall()
    c.close()
    return [{'pk': r['period_key'], 'label': _period_label(r['period_key']), 'n': r['n']} for r in rs]


# ---------------------------------------------------------------- 工作简报识别
# 2026.11.27 业务方：各科简报是主要数据来源，上传后直接读出来填进表。
# 简报是纯文字 Word（没有表格），各科写法不一样，靠规则抽；抽不准的留空让人补。
_SEC = re.compile(r'^(?:[2-9][.．、]\s*(?:热线|日常|工作|亮点|需报|其他)|（[一二三四]）|[一二三四]、|'
                  r'[一二三四]、\s*(?:本月|工作))')
_ENG = r'([0-9][0-9,]*(?:\.[0-9]+)?)\s*(万元|元|万)?'
_BADNAME = re.compile(r'热线|日常事务|竣工资料|签证|^无$|^\d+$')
_SEPS = ['。', '，', '；', '：', ':', ';']
_MOUNT = re.compile(r'安装(?:DN|DE|PE|D\d|WPD|球管|夹砂管|钢管|衬塑|钢塑|计量表|检查井|\d)')


def _amt(v, u):
    try:
        x = float(str(v).replace(',', ''))
    except (TypeError, ValueError):
        return None
    if (u or '万元') == '元':
        x = x / 10000.0
    return round(x, 2)


def _parse_fields(t):
    """从一段工程描述里抽 总预算/本月产值/累计/进度"""
    o = {}
    for m in re.finditer(r'(本月|累计)?完成(?:预算)?产值\s*[:：]?\s*' + _ENG, t):
        pre, v = m.group(1), _amt(m.group(2), m.group(3))
        if pre == '累计':
            o['cum_value'] = v
        elif pre == '本月':
            o['month_value'] = v
        else:
            o.setdefault('month_value', v)      # 一科写法：不带「本月」
    if 'cum_value' not in o:
        m = re.search(r'累计完成总工程[^。]*?完成预算\s*' + _ENG, t) \
            or re.search(r'完成预算\s*' + _ENG + r'\s*。?\s*$', t)
        if m:
            o['cum_value'] = _amt(m.group(1), m.group(2))
    if 'budget' not in o:
        m = re.search(r'(?<!完成)预算\s*' + _ENG, t)
        if m:
            o['budget'] = _amt(m.group(1), m.group(2))
    m = re.search(r'(?:已完成?整体工程|完成整体工程|累计完成总工程|完成总工程的?)\s*的?\s*'
                  r'([0-9]+(?:\.[0-9]+)?)\s*%', t)
    if m:
        o['progress'] = round(float(m.group(1)) / 100, 4)
    return o


def _clean_name(s):
    s = re.sub(r'^\s*(?:\d{1,2}[、.．)）]\s*|[、.．]\s*|①\s*|截止[^，。]*?日)', '', s).strip()
    pos = [s.find(x) for x in _SEPS if s.find(x) >= 4]
    if pos:
        s = s[:min(pos)]
    m = _MOUNT.search(s)
    if m and m.start() >= 4:
        s = s[:m.start()]
    if len(s) > 64:
        m = re.search(r'(本月|已完成|完成整体|铺设)', s)
        if m and m.start() >= 4:
            s = s[:m.start()]
    s = s.strip('，。；： 、')
    if s.count('（') > s.count('）'):          # 括号被截断就补回来，别吃掉右半边
        s += '）'
    elif s.count('(') > s.count(')'):
        s += ')'
    return s


def _work_text(t, name):
    """本月工作只留「工程名之后、产值/进度描述之前」那段施工内容，跟样表口径一致"""
    rest = t
    i = t.find(name) if name else -1
    if i >= 0:
        rest = t[i + len(name):]
    rest = rest.lstrip('。，、；：: ')
    rest = re.sub(r'^预算[^。]{0,26}。\s*', '', rest)
    m = re.search(r'(?:已完成?整体工程|完成整体工程|累计完成(?:总工程|预算|产值)|'
                  r'本月完成(?:预算)?产值|完成预算产值)', rest)
    if m:
        rest = rest[:m.start()]
    return rest.strip('。，；：: ；、')[:590]


def parse_briefing(raw):
    """docx 二进制 → [{name,budget,month_value,cum_value,progress,month_work}]"""
    from docx import Document
    doc = Document(io.BytesIO(raw))
    paras = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    for t in doc.tables:                       # 有的科会把工程做成表格
        for row in t.rows:
            cells = [c.text.strip() for c in row.cells]
            if len([x for x in cells if x]) >= 2:
                paras.append('，'.join([x for x in cells if x]))

    st = 0
    for i, p in enumerate(paras):
        if '工程进展' in p:
            st = i + 1
            break

    out, buf = [], None
    for p in paras[st:]:
        if _SEC.match(p):
            break
        if len(p) < 4:
            continue
        if p.endswith('：') or p.endswith(':'):
            if buf:
                out.append(buf)
            buf = {'name': _clean_name(p[:-1]), 'cont': []}
            continue
        if buf is not None:
            if p.startswith(('①', '②', '③', '④')) or len(p) < 40:
                buf['cont'].append(p)
                continue
            out.append(buf)
            buf = None
        f = _parse_fields(p)
        f['name'] = _clean_name(p)
        f['month_work'] = _work_text(p, f['name'])
        out.append(f)
    if buf:
        out.append(buf)

    fin = []
    for r in out:
        if 'cont' in r:
            txt = ' '.join(r['cont'])
            r2 = {'name': r['name'], 'month_work': txt[:590]}
            r2.update(_parse_fields(txt))
            r = r2
        nm = (r.get('name') or '').strip()
        if len(nm) >= 4 and not _BADNAME.search(nm):
            fin.append(r)
    return fin


def _guess_dept(text_name, me, admin):
    for d in ['运维一队', '运维二队', '运维三队', '运维四队', '运维五队', '运维六队']:
        if d in text_name or d.replace('工程', '') in text_name:
            return d
    return me['dept'] if me else ''


def _guess_period(text_name):
    m = re.search(r'(20\d{2})\s*年[^0-9，。]{0,14}?(\d{1,2})\s*月', text_name)
    if m:
        y, mo = int(m.group(1)), int(m.group(2))
        if 1 <= mo <= 12:
            return '%04d-%02d' % (y, mo)
    return None


# 老版 .doc（Word 97-2003 二进制）没法用 python-docx 直读，靠常驻 LibreOffice 容器转成 docx
_DOC_WORK = '/srv/data/station_doc_tmp'
_DOC_BOX = 'station-soffice'


def _doc_to_docx(raw):
    """老版 .doc 字节 -> docx 字节。成功返回 (bytes, '')，失败返回 (None, 原因)。"""
    import shutil
    import subprocess
    import uuid
    sub = 'r' + uuid.uuid4().hex[:12]
    d = os.path.join(_DOC_WORK, sub)
    try:
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, 'in.doc'), 'wb') as fh:
            fh.write(raw)
        p = subprocess.run(
            ['/usr/bin/sudo', '-n', '/usr/bin/docker', 'exec', _DOC_BOX,
             'soffice', '--headless', '--convert-to', 'docx',
             '--outdir', '/data/' + sub, '/data/' + sub + '/in.doc'],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=90)
        out = os.path.join(d, 'in.docx')
        if not os.path.exists(out):
            app.logger.warning('doc->docx failed rc=%s out=%s err=%s', p.returncode,
                               (p.stdout or b'')[-300:], (p.stderr or b'')[-300:])
            return None, '转档没成功'
        with open(out, 'rb') as fh:
            return fh.read(), ''
    except subprocess.TimeoutExpired:
        app.logger.warning('doc->docx timeout')
        return None, '转档超时'
    except Exception:
        app.logger.exception('doc->docx error')
        return None, '转档出错'
    finally:
        shutil.rmtree(d, ignore_errors=True)


_DOCX_MIME = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'


@app.route('/api/doc2docx', methods=['POST'])
def doc2docx():
    """老版 .doc 字节 -> docx 字节，给在线预览弹层用（存量文件也能看，不用重传）"""
    if not session.get('username'):
        return jsonify(ok=False, msg='请先登录'), 401
    raw = request.get_data(cache=False)
    if not raw:
        return jsonify(ok=False, msg='空文件'), 400
    if len(raw) > 40 * 1024 * 1024:
        return jsonify(ok=False, msg='文件超过 40MB'), 400
    if raw[:2] == b'PK':                      # 其实是 docx（或改名的 docx），原样返回
        return Response(raw, mimetype=_DOCX_MIME)
    if raw[:8] != b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1':
        return jsonify(ok=False, msg='不是 Word 文件'), 400
    out, why = _doc_to_docx(raw)
    if not out:
        return jsonify(ok=False, msg=why), 502
    return Response(out, mimetype=_DOCX_MIME)


@app.route('/api/online/parse', methods=['POST'])
def online_parse():
    """上传工作简报（.docx / .doc）→ 抽成表格行回给前端，不落库，人工核对后自己保存"""
    me = _me()
    if not me:
        return jsonify(ok=False, msg='请先登录'), 401
    code = request.form.get('table') or 'progress'
    cfg = TABLES.get(code)
    if not cfg:
        return jsonify(ok=False, msg='表不存在'), 400
    admin = _can_fill_all()
    dept = (request.form.get('dept') or me['dept'] or '').strip()
    if not admin and dept != me['dept']:
        return jsonify(ok=False, msg='只能填本科室'), 403

    f = request.files.get('file')
    if not f or not f.filename:
        return jsonify(ok=False, msg='没选文件'), 400
    fn = f.filename
    raw = f.read()
    if len(raw) > 12 * 1024 * 1024:
        return jsonify(ok=False, msg='文件超过 12MB'), 400
    low = fn.lower()
    if low.endswith('.doc'):
        if raw[:2] != b'PK':
            if raw[:8] != b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1':
                return jsonify(ok=False, msg='这个 .doc 不是 Word 文件（别的格式改了后缀？），换个原件再传'), 400
            raw, why = _doc_to_docx(raw)
            if not raw:
                return jsonify(ok=False, msg='老版 .doc 转档失败（%s），用 Word 另存为 .docx 再传' % why), 400
    elif not low.endswith('.docx'):
        return jsonify(ok=False, msg='只认 Word 的 .docx / .doc 文件'), 400
    if not raw[:2] == b'PK':
        return jsonify(ok=False, msg='这个文件不是 Word，换个原件再传'), 400

    try:
        rows = parse_briefing(raw)
    except Exception as e:
        app.logger.exception('briefing parse failed')
        return jsonify(ok=False, msg='读不出来（%s），要不手填吧' % type(e).__name__), 500
    if not rows:
        return jsonify(ok=False, msg='没抽到工程条目——这份简报可能是整段流水，手填更快'), 400

    # 跟本期库里已有行做名称匹配，标出「更新」还是「新增」
    pk = request.form.get('period') or ''
    if not _period_ok(pk):
        pk = _guess_period(fn) or _period_now()
    have = {r['name']: r for r in _load(code, pk, dept)}
    import difflib
    for r in rows:
        best, score = None, 0.0
        for nm in have:
            s = difflib.SequenceMatcher(None, nm, r['name']).ratio()
            if s > score:
                best, score = nm, s
        r['match'] = best if score >= 0.72 else None
        r['match_score'] = round(score, 2)
        if r['match'] and not r.get('budget'):
            r['budget'] = have[r['match']].get('budget')

    return jsonify(ok=True, rows=rows, n=len(rows), period_key=pk,
                   dept=_guess_dept(fn, me, admin), period=_guess_period(fn),
                   file=fn)


# ---------------------------------------------------------------- 综合部总表查看
@app.route('/reports/online/<code>/view')
def online_view(code):
    """综合部看整张表：能切本期/往期，按 Excel 原样铺开（不分科室查看）"""
    me = _me()
    if not me:
        return redirect(url_for('login'))
    if not _office():
        return redirect(url_for('online_edit', code=code))
    cfg = TABLES.get(code)
    if not cfg:
        return redirect(url_for('online_home'))
    periods = _all_periods(code)
    pk = request.args.get('p') or (periods[0]['pk'] if periods else _period_now())
    if not _period_ok(pk):
        pk = _period_now()
    rows = _load(code, pk)

    # 早期月份（1~8月）原表只记施工内容，没有预算/产值列：合计显示「—」而不是 0.00
    has_money = any((x['budget'] is not None or x['month_value'] is not None
                     or x['cum_value'] is not None) for x in rows)
    by_dept = {}
    for r in rows:
        by_dept.setdefault(r['dept'], []).append(r)
    blocks = []
    seq = 0
    for d in cfg['depts']:
        items = by_dept.get(d) or []
        if not items:
            continue
        sub = []
        for it in items:
            seq += 1
            it = dict(it)
            it['seq_all'] = seq
            sub.append(it)
        tot = {'budget': sum(x['budget'] or 0 for x in sub),
               'month_value': sum(x['month_value'] or 0 for x in sub),
               'cum_value': sum(x['cum_value'] or 0 for x in sub)}
        if not has_money:
            tot = {'budget': None, 'month_value': None, 'cum_value': None}
        blocks.append({'dept': d, 'rows': sub, 'total': tot})

    grand = {'budget': sum(x['budget'] or 0 for x in rows),
             'month_value': sum(x['month_value'] or 0 for x in rows),
             'cum_value': sum(x['cum_value'] or 0 for x in rows)}
    if not has_money:
        grand = {'budget': None, 'month_value': None, 'cum_value': None}
    filled = _filled_depts(code, pk)
    return render_template('online_view.html', me=me, cfg=cfg, code=code,
                           period=pk, period_label=_period_label(pk),
                           periods=periods, blocks=blocks, total_n=len(rows),
                           grand=grand, filled=filled, depts=cfg['depts'], has_money=has_money,
                           editable=(pk == _period_now()), is_admin=_can_fill_all())

