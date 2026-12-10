# -*- coding: utf-8 -*-
"""菜品点评模块（2026.9.21 业务方定）：
   · 把每日菜谱的 ❤️/👎 打分挪出来，做成独立卡片「菜品点评」
   · 全部开放点评（2026.9.21 业务方「往日的菜最好也能点评 全部开放点评吧」）：往月/往日的菜都能评，只有还没吃到的菜不能评
   · 便签式评论：一层跟帖（回复自动带 @昵称），全程匿名
   · 匿名昵称：工程系"形容词+工种"，**每次进页面现摇一个**（2026.9.23 业务方：不再按人按月固定）
   · 本人可删自己的便签，管理员 admin 可删任何一条（软删除、留痕）
旧表 dish_reactions 一字未动，月度/季度/年度排行与 Excel 导出不受影响。
"""
import hashlib
import random
from datetime import date, datetime, timedelta

from flask import request, session, redirect, url_for, jsonify, render_template, make_response

from core import app, get_db, is_night_now, _menu_dish_list, ADMINS

# ---------------------------------------------------------------- 匿名昵称池
# 工程味：形容词 + 工种/家伙事儿，20×30=600 组合，一个月百十来人够用且不重名
_ANON_A = ['爱较真的', '靠谱的', '手稳的', '眼神好的', '沉默的', '爱笑的', '起早的', '老练的',
           '勤快的', '心细的', '胆大的', '嘴甜的', '闷头干活的', '戴红帽的', '穿反光衣的',
           '跑现场的', '扛仪器的', '不爱说话的', '脾气好的', '干活麻利的']
_ANON_B = ['测量员', '质检员', '钢筋工', '塔吊司机', '泵车手', '资料员', '安全员', '挖掘机师傅',
           '水准仪', '全站仪', '电工', '焊工', '架子工', '木工', '瓦工', '管道工', '装载机手',
           '压路机手', '试验员', '材料员', '预算员', '监理员', '施工员', '技术员', '放线员',
           '混凝土工', '防水工', '起重工', '信号工', '保管员']
_ANON_POOL = [a + b for a in _ANON_A for b in _ANON_B]

ADMIN = 'admin'          # 可删任何一条便签的人（仅业务方）
PAGE_SIZE_LIMIT = 200        # 单条便签最长字数


# ---------------------------------------------------------------- 建表
def _ensure_tables():
    conn = get_db()
    try:
        conn.executescript('''
        CREATE TABLE IF NOT EXISTS dish_comments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            menu_id INTEGER NOT NULL,
            dish_field TEXT NOT NULL,
            dish_name TEXT NOT NULL,
            username TEXT NOT NULL,
            content TEXT NOT NULL,
            parent_id INTEGER DEFAULT 0,
            status INTEGER DEFAULT 0,
            created_at TEXT DEFAULT (datetime('now','localtime')),
            nick TEXT,
            deleted_by TEXT,
            deleted_at TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_dish_comments_dish
            ON dish_comments(menu_id, dish_field, dish_name, status);
        CREATE INDEX IF NOT EXISTS idx_dish_comments_parent ON dish_comments(parent_id);
        CREATE TABLE IF NOT EXISTS dish_anon (
            username TEXT NOT NULL,
            month TEXT NOT NULL,
            nick TEXT NOT NULL,
            created_at TEXT DEFAULT (datetime('now','localtime')),
            PRIMARY KEY (username, month)
        );
        CREATE UNIQUE INDEX IF NOT EXISTS idx_dish_anon_nick ON dish_anon(month, nick);
        -- 跟帖提醒角标（2026.9.22 业务方需求）：每人上次进点评页的时间，用来算「有没有没看过的新跟帖」
        CREATE TABLE IF NOT EXISTS dish_read (
            username TEXT PRIMARY KEY,
            seen_at TEXT NOT NULL
        );
        ''')
        # 2026.9.23：老库补 nick 列。新发的便签挂「本次进页面随机到的昵称」并存下来；
        # 老便签这列是 NULL，显示时回退 dish_anon（按月固定的旧昵称）——历史便签名字一个字不变。
        try:
            cols = [r[1] for r in conn.execute('PRAGMA table_info(dish_comments)').fetchall()]
            if 'nick' not in cols:
                conn.execute('ALTER TABLE dish_comments ADD COLUMN nick TEXT')
        except Exception:
            pass
        conn.commit()
    finally:
        conn.close()


try:
    _ensure_tables()
except Exception:
    pass      # 首次导入时库可能还没准备好，路由里还有一道兜底


# ---------------------------------------------------------------- 工具
def _cat_of(field):
    if field.startswith('main'):
        return '主菜'
    if field.startswith('side'):
        return '副菜'
    if field == 'staple':
        return '主食'
    if field == 'soup':
        return '汤粥'
    return '水果'


def _ago(ts):
    """相对时间：刚刚 / 12分钟前 / 昨天 12:20 / 9月18日 12:20"""
    try:
        t = datetime.strptime((ts or '')[:19], '%Y-%m-%d %H:%M:%S')
    except Exception:
        return ts or ''
    sec = (datetime.now() - t).total_seconds()
    if sec < 60:
        return '刚刚'
    if sec < 3600:
        return '%d分钟前' % int(sec // 60)
    if sec < 86400:
        return '%d小时前' % int(sec // 3600)
    if sec < 172800:
        return '昨天 ' + t.strftime('%H:%M')
    if sec < 604800:
        return '%d天前' % int(sec // 86400)
    return t.strftime('%m月%d日 %H:%M')


def _month_bounds(month_str):
    """'2026-09' -> (date(2026,9,1), date(2026,9,30))"""
    y, m = int(month_str[:4]), int(month_str[5:7])
    start = date(y, m, 1)
    end = (date(y, m + 1, 1) - timedelta(days=1)) if m < 12 else date(y, 12, 31)
    return start, end


def _month_of(d):
    return '%04d-%02d' % (d.year, d.month)


def _all_menu_dates(conn):
    """库里所有有菜谱的日期"""
    ds = set()
    for r in conn.execute("SELECT week_start, day_index FROM weekly_menu").fetchall():
        d = _menu_date(r)
        if d:
            ds.add(d)
    return ds


def _menu_blocks(all_dates):
    """把有菜谱的日子切成「一段一段的菜谱周」。

    业务方 2026.9.21：「每周分类是按照我每周给你发的菜谱日期 比如这周是 9.20-9.24 周日-周四
    上周是 9.14-9.18 周一到周五」——所以**不能按日历周切**：库里 week_start 是按周一存的，
    9月20日（周日）那天会挂到 9月14日那一周底下，一刀下去就把业务方发的一整段劈成两半。
    规则：日期连着就是一段，中间断了一天（9月19日周六没菜谱）就另起一段。
    """
    ds = sorted(all_dates)
    blocks, cur = [], []
    for d in ds:
        if cur and (d - cur[-1]).days != 1:
            blocks.append(cur)
            cur = []
        cur.append(d)
    if cur:
        blocks.append(cur)
    return blocks


def _cur_block_key(blocks, today):
    """今天落在哪一段（今天没菜谱就取最近一段已经开始的）"""
    key = ''
    for b in blocks:
        if b[0] <= today:
            key = b[0].isoformat()
    return key


def _group_weeks(out_days, blocks, cur_key):
    """按「业务方每周发的那段菜谱」分组。out_days 已是倒序（新 → 旧），所以段也是新 → 旧。

    · 段标题 = 这一段菜谱的完整起止（如 9月20日 - 9月24日），即使里面还有没吃到的天
    · n_days/n_dishes = 已经吃上、能点评的天/菜；n_all = 这一段一共几天（周条上显示 2/5 天）
    · badge = 本周 / 上周 / 上上周（往月没有 badge）
    """
    idx = {b[0].isoformat(): i for i, b in enumerate(blocks)}
    cur_i = idx.get(cur_key)
    weeks = []
    for day in out_days:
        k = day['wk']
        if not weeks or weeks[-1]['k'] != k:
            b = blocks[idx[k]] if k in idx else [date.fromisoformat(day['date'])]
            weeks.append({'k': k, 'days': [], 'start': b[0], 'end': b[-1], 'n_all': len(b)})
        weeks[-1]['days'].append(day)
    for w in weeks:
        a, b = w['start'], w['end']
        w['label'] = '%d月%d日 - %d月%d日' % (a.month, a.day, b.month, b.day) if a != b \
            else '%d月%d日' % (a.month, a.day)
        ds = sorted(x['date'] for x in w['days'])
        w['dates'] = ds
        w['n_days'] = len(ds)
        w['n_all'] = max(w['n_all'], len(ds))
        w['n_dishes'] = sum(len(x['dishes']) for x in w['days'])
        n = (cur_i - idx[w['k']]) if (cur_i is not None and w['k'] in idx) else None
        w['badge'] = ({0: '本周', 1: '上周', 2: '上上周'}.get(n, '') if n is not None else '')
    return weeks


def _menu_date(row):
    """weekly_menu 一行 -> 真实的日期"""
    try:
        return date.fromisoformat(row['week_start']) + timedelta(days=int(row['day_index'] or 0))
    except Exception:
        return None


# ---------------------------------------------------------------- 跟帖提醒角标
# 2026.9.22 业务方：「有人跟帖了 卡片上显示角标提醒」——口径（他当天拍板）：
#   · 首页「菜品点评」卡片右上角红角标 = 别人回复了我发的便签、我还没看过的条数
#   · 一进 /dish_review 页就算读过、角标清空（不搞「点开某条才算读」那套）
#   · 自己回自己的不算；被删（status=1）的跟帖不算
def _seen_at(conn, username):
    """我上次进点评页的时间（没进过返回空串）"""
    try:
        r = conn.execute("SELECT seen_at FROM dish_read WHERE username=?", (username,)).fetchone()
        return (r['seen_at'] or '') if r else ''
    except Exception:
        return ''


def _mark_seen(conn, username):
    """进点评页即标记已读"""
    if not username:
        return
    try:
        conn.execute("INSERT INTO dish_read(username, seen_at) VALUES(?, datetime('now','localtime')) "
                     "ON CONFLICT(username) DO UPDATE SET seen_at=excluded.seen_at", (username,))
        conn.commit()
    except Exception:
        pass


def _unread_count(conn, username):
    """别人回复了我发的便签、我还没看过的条数"""
    if not username:
        return 0
    sql = ("SELECT COUNT(*) FROM dish_comments c JOIN dish_comments p ON p.id = c.parent_id "
           "WHERE c.status = 0 AND c.parent_id > 0 AND p.username = ? AND c.username <> ?")
    args = [username, username]
    seen = _seen_at(conn, username)
    if seen:
        sql += " AND c.created_at > ?"
        args.append(seen)
    try:
        return conn.execute(sql, args).fetchone()[0]
    except Exception:
        return 0


def _nick_of(conn, username, month):
    """取本月的匿名昵称；没有就分配一个（同月内不重名，先到先得）"""
    row = conn.execute("SELECT nick FROM dish_anon WHERE username=? AND month=?",
                       (username, month)).fetchone()
    if row and row['nick']:
        return row['nick']
    taken = {r['nick'] for r in conn.execute("SELECT nick FROM dish_anon WHERE month=?",
                                             (month,)).fetchall()}
    start = int(hashlib.md5(('%s|%s' % (username, month)).encode('utf-8')).hexdigest(), 16) % len(_ANON_POOL)
    nick = _ANON_POOL[start]
    for i in range(len(_ANON_POOL)):
        cand = _ANON_POOL[(start + i) % len(_ANON_POOL)]
        if cand not in taken:
            nick = cand
            break
    try:
        conn.execute("INSERT INTO dish_anon (username, month, nick) VALUES (?,?,?)",
                     (username, month, nick))
        conn.commit()
    except Exception:
        # 并发撞名：重新读一次表里已落库的那个
        conn.rollback()
        row = conn.execute("SELECT nick FROM dish_anon WHERE username=? AND month=?",
                           (username, month)).fetchone()
        if row and row['nick']:
            return row['nick']
    return nick


def _rand_nick():
    """现摇一个匿名昵称（2026.9.23 业务方：「进子页面 自动随机一个昵称」）

    不再落 dish_anon 表、不再按人按月固定——同一个人每次进页面拿到的名字都不同，
    所以同一个人发的多条便签就是好几个名字，谁也追不到谁。
    名字随便签一起落库（dish_comments.nick），所以便签上的名字永远不变、跟帖的 @ 也对得上。
    """
    return random.choice(_ANON_POOL)


def _months_available(conn, n=None):
    """有菜谱的月份，新的在前。2026.9.21 业务方「全部开放点评吧」→ 默认给全部月份（n 只在显式传时才截断）"""
    ms = set()
    for r in conn.execute("SELECT week_start, day_index FROM weekly_menu").fetchall():
        d = _menu_date(r)
        if d:
            ms.add(_month_of(d))
    out = sorted(ms, reverse=True)
    return out[:n] if n else out


def _build_month(conn, month_str, me, is_admin):
    """整月点评数据（只包含 <= 今天的、落在该月的菜谱）"""
    start, end = _month_bounds(month_str)
    today = date.today()
    this_month = _month_of(today)

    # 「菜谱周」= 业务方每周发的那一段（日期连着的一段），不是日历周
    blocks = _menu_blocks(_all_menu_dates(conn))
    block_key = {}
    for _b in blocks:
        for _d in _b:
            block_key[_d.isoformat()] = _b[0].isoformat()
    cur_key = _cur_block_key(blocks, today)

    rows = conn.execute(
        "SELECT * FROM weekly_menu WHERE week_start BETWEEN ? AND ? ORDER BY week_start, day_index",
        ((start - timedelta(days=7)).isoformat(), end.isoformat())).fetchall()

    days = []
    menu_ids = []
    for r in rows:
        d = _menu_date(r)
        if not d or d < start or d > end:
            continue
        if d > today:
            continue                      # 没吃到的菜不提前评
        dishes = [x for x in _menu_dish_list(r) if x['name'] != '水果']   # 库里 fruit 常写占位字"水果"，不是具体菜，不列
        if not dishes:
            continue
        menu_ids.append(r['id'])
        days.append({'row': r, 'd': d, 'dishes': dishes})

    if not menu_ids:
        return {'days': [], 'weeks': [], 'cur_week': cur_key,
                'total_comments': 0, 'people': 0}

    qs = ','.join('?' * len(menu_ids))

    # 旧打分（dish_reactions 原样沿用）
    reacts = {}
    for r in conn.execute(
            "SELECT menu_id, dish_field, dish_name, username, reaction FROM dish_reactions "
            "WHERE menu_id IN (%s)" % qs, menu_ids).fetchall():
        k = (r['menu_id'], r['dish_field'], r['dish_name'])
        e = reacts.setdefault(k, {'like': 0, 'dislike': 0, 'mine': ''})
        if r['reaction'] == 'like':
            e['like'] += 1
        else:
            e['dislike'] += 1
        if r['username'] == me:
            e['mine'] = r['reaction']

    # 便签（含被删的，留痕显示）
    raw = conn.execute(
        "SELECT c.*, COALESCE(u.display_name,'') AS dn FROM dish_comments c "
        "LEFT JOIN users u ON u.username=c.username "
        "WHERE c.menu_id IN (%s) ORDER BY c.id" % qs, menu_ids).fetchall()

    nick_cache = {}

    def _nick(c):
        """2026.9.23：便签挂它发布时存下的昵称（所以进页面换了名也不影响已发的便签）；
        老便签没存过（nick 为 NULL）→ 回退旧口径（dish_anon 按月固定），历史便签名字一个字不变"""
        try:
            n = (c['nick'] or '').strip()
        except (IndexError, KeyError):
            n = ''
        if n:
            return n
        u = c['username']
        if u not in nick_cache:
            nick_cache[u] = _nick_of(conn, u, month_str)
        return nick_cache[u]

    by_dish = {}
    for c in raw:
        k = (c['menu_id'], c['dish_field'], c['dish_name'])
        by_dish.setdefault(k, []).append(c)

    people = set()
    for c in raw:
        people.add(c['username'])

    out_days = []
    for grp in sorted(days, key=lambda x: x['d'], reverse=True):
        r, d = grp['row'], grp['d']
        dl = []
        for dish in grp['dishes']:
            k = (r['id'], dish['field'], dish['name'])
            e = reacts.get(k, {'like': 0, 'dislike': 0, 'mine': ''})
            cl = by_dish.get(k, [])
            tops, reps = [], {}
            for c in cl:
                if c['status'] != 0:
                    item = {'id': c['id'], 'nick': _nick(c), 'mine': c['username'] == me,
                            'deleted': True, 'content': '', 'tm': _ago(c['deleted_at'] or c['created_at']),
                            'parent_id': 0, 'can_del': False, 'replies': []}
                else:
                    item = {'id': c['id'], 'nick': _nick(c), 'mine': c['username'] == me,
                            'deleted': False, 'content': c['content'], 'tm': _ago(c['created_at']),
                            'parent_id': c['parent_id'],
                            'can_del': (c['username'] == me) or is_admin, 'replies': []}
                if c['parent_id']:
                    reps.setdefault(c['parent_id'], []).append(item)
                else:
                    tops.append(item)
            keep = []
            for t in tops:
                t['replies'] = reps.get(t['id'], [])
                # 2026.9.21 业务方：删掉的便签别赖在页面上。只有「底下还有人跟帖」的才留个占位，
                # 光杆便签连位置都不占（删除接口那边直接硬删，这里是老数据/并发兜底）。
                if t['deleted'] and not t['replies']:
                    continue
                keep.append(t)
            tops = keep
            dl.append({
                'menu_id': r['id'], 'field': dish['field'], 'name': dish['name'],
                'cat': _cat_of(dish['field']),
                'like': e['like'], 'dislike': e['dislike'], 'mine': e['mine'],
                'can_vote': dish['field'] != 'fruit',     # 水果不参与打分（2026.8.12 业务方定）
                'n_notes': len([x for x in cl if x['parent_id'] == 0 and x['status'] == 0]),
                'comments': tops,
            })
        out_days.append({
            'date': d.isoformat(), 'md': '%d月%d日' % (d.month, d.day),
            'wd': '周' + '一二三四五六日'[d.weekday()],
            'today': d == today, 'wk': block_key.get(d.isoformat(), d.isoformat()), 'dishes': dl,
        })

    return {
        'days': out_days,
        'weeks': _group_weeks(out_days, blocks, cur_key),
        'cur_week': cur_key,
        'total_comments': len([c for c in raw if c['status'] == 0]),
        'people': len(people),
        'readonly': False,   # 2026.9.21 业务方「全部开放点评吧」：往月也能评，只有还没吃到的菜不可评（未来的天根本不渲染）
    }


# ---------------------------------------------------------------- 页面
@app.route('/dish_review')
def dish_review():
    if not session.get('user_id'):
        return redirect(url_for('login'))
    me = session.get('username', '')
    is_admin = me in ADMINS
    try:
        _ensure_tables()
    except Exception:
        pass
    conn = get_db()
    try:
        months = _months_available(conn)
        month = request.args.get('m', '') or (months[0] if months else _month_of(date.today()))
        if month not in months:
            month = months[0] if months else _month_of(date.today())
        # 2026.9.23 业务方：「进子页面自动随机一个昵称 显示在 hero 昵称位置上」
        # 每次打开这个页面现摇一个塞进 session —— 发便签时用它落库，名字随那一条便签固定
        nick = _rand_nick()
        session['dish_nick'] = nick
        _mark_seen(conn, me)     # 进页面即算读过：首页卡片角标清空（2026.9.22 业务方定）
    finally:
        conn.close()
    resp = make_response(render_template('dish_review.html', night=is_night_now(), is_admin=is_admin,
                                         me_nick=nick, month0=month, months=months))
    # 「每次进页面随机」必须绕开 core.no_cache 的 5 分钟私有缓存，否则第二次进来还是老名字
    resp.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
    resp.headers['Pragma'] = 'no-cache'
    return resp


# ---------------------------------------------------------------- 接口
@app.route('/api/dish_review/unread')
def api_dish_review_unread():
    """首页「菜品点评」卡片角标（2026.9.22 业务方需求）：别人跟帖了我的便签、还没看过几条"""
    if not session.get('user_id'):
        return jsonify({'ok': False}), 401
    conn = get_db()
    try:
        _ensure_tables()
        n = _unread_count(conn, session.get('username', ''))
    finally:
        conn.close()
    return jsonify({'ok': True, 'unread': n})


@app.route('/api/dish_review/list')
def api_dish_review_list():
    if not session.get('user_id'):
        return jsonify({'ok': False}), 401
    me = session.get('username', '')
    is_admin = me in ADMINS
    conn = get_db()
    try:
        _ensure_tables()
        months = _months_available(conn)
        month = request.args.get('month', '') or (months[0] if months else _month_of(date.today()))
        if month not in months:
            month = months[0] if months else _month_of(date.today())
        data = _build_month(conn, month, me, is_admin)
        # 2026.9.23：本次进页面随机到的昵称（前端据此同步 hero 上的名字）
        nick = (session.get('dish_nick') or '').strip() or _rand_nick()
    finally:
        conn.close()
    data.update({'ok': True, 'month': month, 'months': months,
                 'me': {'nick': nick, 'is_admin': is_admin}})
    return jsonify(data)


@app.route('/api/dish_review/comment', methods=['POST'])
def api_dish_review_comment():
    if not session.get('user_id'):
        return jsonify({'ok': False}), 401
    me = session.get('username', '')
    data = request.get_json(silent=True) or {}
    try:
        menu_id = int(data.get('menu_id') or 0)
    except Exception:
        menu_id = 0
    field = (data.get('dish_field') or '').strip()
    name = (data.get('dish_name') or '').strip()
    content = (data.get('content') or '').strip()[:PAGE_SIZE_LIMIT]
    try:
        parent_id = int(data.get('parent_id') or 0)
    except Exception:
        parent_id = 0
    if not (menu_id and field and name and content):
        return jsonify({'ok': False, 'error': '内容不能为空'}), 400

    conn = get_db()
    try:
        _ensure_tables()
        row = conn.execute("SELECT * FROM weekly_menu WHERE id=?", (menu_id,)).fetchone()
        if not row:
            return jsonify({'ok': False, 'error': '菜谱不存在'}), 404
        d = _menu_date(row)
        today = date.today()
        # 2026.9.21 业务方「往日的菜最好也能点评 全部开放点评吧」：往月/往日一律可评，只有还没吃到的菜不能评
        if not d or d > today:
            return jsonify({'ok': False, 'error': '还没吃到的菜不能评'}), 400
        if name not in [x['name'] for x in _menu_dish_list(row) if x['field'] == field]:
            return jsonify({'ok': False, 'error': '菜品对不上'}), 400
        if parent_id:
            p = conn.execute("SELECT id, parent_id, status, username, nick FROM dish_comments WHERE id=?",
                             (parent_id,)).fetchone()
            if not p or p['status'] != 0:
                parent_id = 0
            elif p['parent_id']:
                # 2026.9.21 业务方选方案A：回复「跟帖」时挂回它所属的那条主贴（仍是一层小卡片，
                # 大卡片里套小卡片的形式不变），内容前自动带 @对方昵称；
                # 不再像以前那样把 parent_id 归零、凭空多出一条孤立新主贴。
                root = conn.execute("SELECT id, status FROM dish_comments WHERE id=?",
                                    (p['parent_id'],)).fetchone()
                if root and root['status'] == 0:
                    if not content.startswith('@'):
                        # 2026.9.23：@ 取「被回复那条便签自己的昵称」——名字存在便签上，永远对得上
                        try:
                            tn = (p['nick'] or '').strip()
                        except (IndexError, KeyError):
                            tn = ''
                        if not tn:
                            tn = _nick_of(conn, p['username'], _month_of(d))
                        content = ('@%s %s' % (tn, content))[:PAGE_SIZE_LIMIT]
                    parent_id = root['id']
                else:
                    parent_id = 0
        # 防手抖重复提交：同人同菜 20 秒内同样的内容只留一条
        dup = conn.execute(
            "SELECT id FROM dish_comments WHERE username=? AND menu_id=? AND dish_field=? AND dish_name=? "
            "AND content=? AND status=0 AND created_at > datetime('now','localtime','-20 seconds')",
            (me, menu_id, field, name, content)).fetchone()
        if dup:
            return jsonify({'ok': True, 'id': dup['id'], 'dup': True})
        # 2026.9.23：挂「本次进页面随机到的昵称」并存进这条便签（名字随签固定，重进/刷新都不变）
        my_nick = (session.get('dish_nick') or '').strip() or _rand_nick()
        cur = conn.execute(
            "INSERT INTO dish_comments (menu_id, dish_field, dish_name, username, content, parent_id, nick) "
            "VALUES (?,?,?,?,?,?,?)", (menu_id, field, name, me, content, parent_id, my_nick))
        cid = cur.lastrowid
        conn.commit()
        return jsonify({'ok': True, 'id': cid, 'nick': my_nick, 'parent_id': parent_id,
                        'content': content, 'tm': '刚刚', 'mine': True, 'can_del': True})
    finally:
        conn.close()


@app.route('/api/dish_review/delete', methods=['POST'])
def api_dish_review_delete():
    if not session.get('user_id'):
        return jsonify({'ok': False}), 401
    me = session.get('username', '')
    data = request.get_json(silent=True) or {}
    try:
        cid = int(data.get('id') or 0)
    except Exception:
        cid = 0
    if not cid:
        return jsonify({'ok': False, 'error': '参数错误'}), 400
    conn = get_db()
    try:
        _ensure_tables()
        row = conn.execute("SELECT id, username, status FROM dish_comments WHERE id=?",
                           (cid,)).fetchone()
        if not row or row['status'] != 0:
            return jsonify({'ok': True})
        if row['username'] != me and me not in ADMINS:
            return jsonify({'ok': False, 'error': '只能删自己的便签'}), 403
        # 2026.9.21 业务方：有跟帖的留个占位（跟帖不能跟着没），光杆便签直接删干净，别在页面上留
        # 「此便签已被删除」碍眼。跟帖是叶子节点，所以它自己也走硬删那条路。
        n_rep = conn.execute("SELECT COUNT(*) n FROM dish_comments WHERE parent_id=? AND status=0",
                             (cid,)).fetchone()['n']
        if n_rep:
            conn.execute("UPDATE dish_comments SET status=1, deleted_by=?, "
                         "deleted_at=datetime('now','localtime') WHERE id=?", (me, cid))
            mode = 'soft'
        else:
            conn.execute("DELETE FROM dish_comments WHERE id=?", (cid,))
            mode = 'hard'
        conn.commit()
        return jsonify({'ok': True, 'id': cid, 'mode': mode,
                        'by_admin': (me in ADMINS and row['username'] != me)})
    finally:
        conn.close()


# ---------------------------------------------------------------- 导出（仅管理员）
# 2026.9.21 业务方：管理员的「月评价记录」Excel，微信里点一下直接存到手机。
# 口径与页面一致＝整月所有菜都列（没人评的也在，计数 0）；点评人保持匿名昵称，
# 兑现页面「全程匿名，谁也看不到你是谁」的承诺，不导真名。
@app.route('/dish_review/export')
def dish_review_export():
    if not session.get('user_id') or session.get('username') not in ADMINS:
        return redirect(url_for('login'))
    try:
        _ensure_tables()
    except Exception:
        pass
    conn = get_db()
    try:
        months = _months_available(conn)
        month = request.args.get('m', '') or (months[0] if months else _month_of(date.today()))
        if month not in months:
            month = months[0] if months else _month_of(date.today())
        data = _build_month(conn, month, session.get('username', ''), True)
        # 明细要具体时间戳（页面上给的是「3天前」这种相对时间）
        tm_map = {r['id']: (r['created_at'] or '') for r in
                  conn.execute("SELECT id, created_at FROM dish_comments").fetchall()}
    finally:
        conn.close()

    import io
    from openpyxl import Workbook
    from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    hfont = Font(name='微软雅黑', bold=True, size=11, color='FFFFFF')
    hfill = PatternFill(start_color='8D6134', end_color='8D6134', fill_type='solid')
    halign = Alignment(horizontal='center', vertical='center')
    dfont = Font(name='微软雅黑', size=10)
    dalign = Alignment(vertical='center', wrap_text=True)
    calign = Alignment(horizontal='center', vertical='center')
    bd = Border(left=Side(style='thin'), right=Side(style='thin'),
                top=Side(style='thin'), bottom=Side(style='thin'))

    def _head(ws, headers, widths):
        for i, h in enumerate(headers, 1):
            c = ws.cell(row=1, column=i, value=h)
            c.font = hfont
            c.fill = hfill
            c.alignment = halign
            c.border = bd
        for i, w in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(i)].width = w
        ws.freeze_panes = 'A2'

    # ---- 表1「评价汇总」：整月每道菜一行，没人评的也列出来（计数 0）
    ws1 = wb.active
    ws1.title = '评价汇总'
    _head(ws1, ['日期', '星期', '类别', '菜名', '❤', '👎', '点评条数'],
          [12, 7, 8, 30, 6, 6, 10])
    ri = 2
    for d in sorted(data['days'], key=lambda x: x['date']):
        for dish in d['dishes']:
            cells = [d['md'], d['wd'], dish['cat'], dish['name'],
                     dish['like'], dish['dislike'], dish['n_notes']]
            for ci, v in enumerate(cells, 1):
                c = ws1.cell(row=ri, column=ci, value=v)
                c.font = dfont
                c.border = bd
                c.alignment = calign if ci != 4 else dalign
            ri += 1
    if ri == 2:
        ws1.cell(row=2, column=1, value='本月暂无菜谱数据').font = dfont

    # ---- 表2「点评明细」：一条点评一行（跟帖也算一行，备注列标明回复给谁）
    ws2 = wb.create_sheet('点评明细')
    _head(ws2, ['日期', '星期', '类别', '菜名', '点评人', '内容', '时间', '备注'],
          [12, 7, 8, 22, 12, 46, 18, 14])
    ri = 2
    for d in sorted(data['days'], key=lambda x: x['date']):
        for dish in d['dishes']:
            flat = []
            for c in dish['comments']:
                if c.get('deleted'):
                    continue
                flat.append((c, ''))
                for rp in (c.get('replies') or []):
                    if rp.get('deleted'):
                        continue
                    flat.append((rp, '回复 %s' % c['nick']))
            for c, note in flat:
                ts = (tm_map.get(c['id']) or '')[:16]
                cells = [d['md'], d['wd'], dish['cat'], dish['name'],
                         c['nick'], c['content'], ts, note]
                for ci, v in enumerate(cells, 1):
                    cc = ws2.cell(row=ri, column=ci, value=v)
                    cc.font = dfont
                    cc.border = bd
                    cc.alignment = dalign if ci in (4, 6, 8) else calign
                ri += 1
    if ri == 2:
        ws2.cell(row=2, column=1, value='本月暂无点评记录').font = dfont

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    from flask import send_file
    # as_attachment：微信里弹下载条、页面不跳转（与表格样表下载同款，站内已验证）
    return send_file(
        buf, as_attachment=True, download_name='菜品点评_%s.xlsx' % month,
        mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
