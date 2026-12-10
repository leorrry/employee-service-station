 
# -*- coding: utf-8 -*-
"""首页 AI 入口「问一句」（2026.11.23 v2 规则加固版）

设计原则：
  · 规则优先，命中即查库，全程 0 token；大模型只在真模糊时兜底（当前版本未接）
  · 只读 data.db，绝不写库
  · AI 挂了不影响小站任何核心功能（订饭/报人数/电话本都不经过它）

v2 修的问题（2026.11.23 业务方反馈「很多问答都不能生成」）：
  · 首页轮播提示语自己都答不上来：「合同台账怎么翻？」→ 死兜底
  · 问路意图词太窄：怎么翻/怎么办/怎么请/还剩几天 全不认
  · 合同只认「2024年合同」，今年/去年/最近/合同金额 全掉兜底
  · 「运维五队的合同」被科室座机快路截胡
  · 「某人是谁」「食堂菜谱」「作业票怎么办」全掉兜底
  · 兜底改成检索式：真没精确命中，也把站内相关的条目捧出来，不说「没太懂」

支持的问法：
  电话  —— 「李四的电话」「运维五队科长电话」「同事电话怎么查」
  菜谱  —— 「今天吃什么」「下周三菜谱」「食堂菜谱」
  物资  —— 「球墨铸铁管 DN150」「物资编码在哪看」
  合同  —— 「2024年合同」「今年的合同」「最近的合同」「合同台账怎么翻」
  问路  —— 「XX 在哪看 / 怎么用 / 怎么办」
"""
import os
import re
import sqlite3
import datetime

from flask import request, jsonify, session

from core import app, perm_contract

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data.db')

# 科室座机（来自公司电话表「部门」列，格式如「运维五队4人0000000 00000」：
# 7 位是座机、5 位是内部短号。导入电话本时这段曾按纯部门名处理丢掉，这里补回）
DEPT_PHONES = {
    '仓储部': [('0000000', '00000')],
    '综合部': [('0000000', '00000')],
    '安全部': [('0000000', '00000')],
    '运维一队': [('0000000', '00000')],
    '运维二队': [('0000000', '00000')],
    '运维三队': [('0000000', '00000')],
    '运维四队': [('0000000', '00000')],
    '运维五队': [('0000000', '00000')],
    '运维六队': [('0000000', '00000')],
    '维修部': [('0000000', '00000')],
    '财务部': [('0000000', '00000')],
    '车队': [('0000000', '00000')],
    '计划部': [('0000000', '00000')],
}


# 科室俗称 → 电话表里的正式科室名（「安全部」「预算」这类叫法很常见）
DEPT_ALIAS = {
    '安全部': '安全部', '安全': '安全部', '监管科': '安全部',
    '预算': '计划部', '财务': '财务部', '保管': '仓储部', '抢修': '维修部',
    '综合部': '综合部', '一科': '运维一队', '二科': '运维二队', '三科': '运维三队',
    '四科': '运维四队', '五科': '运维五队', '六科': '运维六队', '车队': '车队',
}


def q(sql, args=()):
    """只读查询，绝不写库。"""
    con = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, timeout=10)
    con.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in con.execute(sql, args).fetchall()]
    finally:
        con.close()


# ---------------------------------------------------------------- 菜谱
WEEKDAYS = {"周一": 0, "星期一": 0, "周二": 1, "星期二": 1, "周三": 2, "星期三": 2,
            "周四": 3, "星期四": 3, "周五": 4, "星期五": 4}


_CN_NUM = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_WD_CHAR = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6, "七": 6}
# 顺序要紧：长的放前面，「大前天」不能被「前天」先抢走
_DAY_WORDS = [
    (r"大前天", -3),
    (r"前天|前儿个?|前日", -2),
    (r"昨天|昨日|昨儿个?|昨个|昨晚|昨夜", -1),
    (r"今天|今日|今儿个?|今个|今早|今夜|现在|当天|这会儿", 0),
    (r"明天|明日|明儿个?|明个|明早|明晚", 1),
    (r"大后天", 3),
    (r"后天", 2),
]
# 说了时间但没解析出具体哪天的迹象（用来反问，不许拿今天顶）
_TIME_HINT_RE = re.compile(
    r"(昨|前天|前儿|今天|今日|今儿|明天|明日|明儿|后天|今早|明早|昨晚|周末|"
    r"周[一二三四五六日天]|星期[一二三四五六日天]|礼拜[一二三四五六日天]|"
    r"\d{1,2}\s*[月号日]|[一二三四五六七八九十]{1,3}\s*[月号日]|天前|天后)")


def _cn_num(s):
    """十二 / 二十三 / 5 这类都认。"""
    s = (s or "").strip()
    if not s:
        return 0
    if s.isdigit():
        return int(s)
    if s == "十":
        return 10
    if "十" in s:
        a, _, b = s.partition("十")
        return (_CN_NUM.get(a, 1) if a else 1) * 10 + (_CN_NUM.get(b, 0) if b else 0)
    return _CN_NUM.get(s, 0)


def _day_of(text, today=None):
    """把一句话里的时间说法解析成具体日期。

    人不会只说「今天明天」——昨儿、前儿、大前天、礼拜三、上周五、X月X号……
    一张词表全收，别再一个个往正则里加。
    返回 (date|None, kind)：kind = 'day' 某天 / 'week' 整周 / 'none' 没提时间。
    ⚠️ 认得出「提了时间」但解析不出日期时返回 (None,'day')，调用方必须反问，
    绝不许默认今天——「昨天中午吃什么」被打回今天就是这么来的。
    """
    today = today or datetime.date.today()
    t = (text or "").strip()
    if not t:
        return None, "none"
    mono = today - datetime.timedelta(days=today.weekday())

    # N 天前 / N 天后
    m = re.search(r"(\d{1,2}|[一二三四五六七八九十]{1,3})\s*天\s*(前|后)", t)
    if m:
        n = _cn_num(m.group(1))
        if n:
            return today + datetime.timedelta(days=(-n if m.group(2) == "前" else n)), "day"

    # 上个/下个月 X 号
    m = re.search(r"(上上|下下|上|下|这|本)\s*个?\s*月\s*(\d{1,2}|[一二三四五六七八九十]{1,3})\s*[号日]", t)
    if m:
        off = {"上": -1, "上上": -2, "下": 1, "下下": 2}.get(m.group(1), 0)
        y, mo = today.year, today.month + off
        while mo < 1:
            y, mo = y - 1, mo + 12
        while mo > 12:
            y, mo = y + 1, mo - 12
        try:
            return datetime.date(y, mo, _cn_num(m.group(2))), "day"
        except ValueError:
            return None, "day"

    # X月X号 / X月X日（默认今年；今年已过去半年多就当下一年）
    m = re.search(r"(\d{1,2}|[一二三四五六七八九十]{1,3})\s*月\s*(\d{1,2}|[一二三四五六七八九十]{1,3})\s*[号日]", t)
    if m:
        mo, d = _cn_num(m.group(1)), _cn_num(m.group(2))
        for y in (today.year, today.year + 1):
            try:
                dt = datetime.date(y, mo, d)
            except ValueError:
                continue
            if dt >= today - datetime.timedelta(days=180):
                return dt, "day"
        return None, "day"

    # 只说「X 号」：本月；本月这天已过就当下月
    m = re.search(r"(?<![月\d])(\d{1,2}|[一二三四五六七八九十]{1,3})\s*[号日]", t)
    if m:
        d = _cn_num(m.group(1))
        for off in (0, 1):
            y, mo = today.year, today.month + off
            if mo > 12:
                y, mo = y + 1, mo - 12
            try:
                dt = datetime.date(y, mo, d)
            except ValueError:
                continue
            if dt >= today - datetime.timedelta(days=15):
                return dt, "day"
        return None, "day"

    # 周X / 星期X / 礼拜X，可带 上/下/这/本/上上/下下
    m = re.search(r"(上上|下下|上|下|这|本)?\s*个?\s*(?:周|星期|礼拜)\s*([一二三四五六日天七])", t)
    if m:
        pre = m.group(1) or ""
        off = {"下": 1, "下下": 2, "上": -1, "上上": -2}.get(pre, 0)
        return mono + datetime.timedelta(days=7 * off + _WD_CHAR[m.group(2)]), "day"

    # 整周：这周 / 上周 / 下周
    m = re.search(r"(上上|下下|上|下|这|本)\s*个?\s*(?:周|星期|礼拜)", t)
    if m:
        off = {"下": 1, "下下": 2, "上": -1, "上上": -2}.get(m.group(1), 0)
        return mono + datetime.timedelta(days=7 * off), "week"

    for pat, delta in _DAY_WORDS:
        if re.search(pat, t):
            return today + datetime.timedelta(days=delta), "day"

    if _TIME_HINT_RE.search(t):
        return None, "day"
    return None, "none"


def _is_menu_ask(text):
    """问的是不是「吃什么」。别让「菠菜多少钱」这种物资查询掉进菜谱。"""
    t = text or ""
    if not re.search(r"(吃|菜谱|菜单|菜|饭|伙食|食堂|餐)", t):
        return False
    if re.search(r"(菜谱|菜单|吃什么|吃啥|吃点啥|有啥菜|什么菜)", t):
        return True
    return _day_of(t)[0] is not None or bool(_TIME_HINT_RE.search(t))


def ask_menu(text, today=None):
    today = today or datetime.date.today()
    tgt, kind = _day_of(text, today)
    if tgt is None and kind == "day":
        # 提了时间却没听懂 → 反问，绝不拿今天顶
        return {"type": "clarify", "tokens": 0, "src": "周菜谱库",
                "text": "您问的是哪天的菜谱？点一个，或者直接说「昨天」「上周三」。",
                "options": ["今天吃什么", "昨天吃什么", "明天吃什么", "本周菜谱"]}
    if tgt is None:
        tgt = today          # 光问「吃什么」就是问今天，这是唯一该默认今天的地方
    if tgt.weekday() >= 5:
        return {"type": "menu_stale", "tokens": 0, "src": "周菜谱库",
                "text": f"{tgt.month}月{tgt.day}日 星期{'一二三四五六日'[tgt.weekday()]}，食堂不供餐。",
                "sub": "菜谱只排周一到周五，周末没有；想看哪天直接说。"}
    # 精确取目标周的目标日，不拿旧数据顶包
    tgt_week = (tgt - datetime.timedelta(days=tgt.weekday())).isoformat()
    di = min(tgt.weekday(), 4)
    day = q("SELECT * FROM weekly_menu WHERE week_start=? AND CAST(day_index AS INT)=?",
            (tgt_week, di))
    if not day:
        latest = q("SELECT MAX(week_start) m FROM weekly_menu")
        lw = latest[0]["m"] if latest else None
        if lw:
            ld = datetime.date.fromisoformat(str(lw)[:10])
            return {"type": "menu_stale", "tokens": 0,
                    "text": f"{tgt.month}月{tgt.day}日（星期{'一二三四五六日'[tgt.weekday()]}）的菜谱还没有发布。",
                    "sub": f"最近一期菜谱是 {ld.month}月{ld.day}日 那周，之后暂未更新。",
                    "src": "周菜谱库"}
        return None
    d = day[0]
    dishes = [d.get("main_dish1"), d.get("main_dish2"), d.get("side_dish1"),
              d.get("side_dish2"), d.get("side_dish3")]
    dishes = [x for x in dishes if x]
    whole_week = bool(re.search(r"(下周|下星期|这周|本周|这星期|上星期|上个周)", text)) and \
        not re.search(r"周[一二三四五]|星期[一二三四五]|今天|明天|今日", text)
    sub = "想看哪一天，直接说「周X菜谱」" if whole_week else ""
    if re.search(r"(中午|午饭|午餐|早上|早饭|早餐|晚上|晚饭|晚餐)", text):
        sub = (sub + " · " if sub else "") + "菜谱一天一份，不分早中晚"
    return {"type": "menu", "tokens": 0,
            "title": f"{tgt.month}月{tgt.day}日 星期{'一二三四五六日'[tgt.weekday()]} 的菜谱",
            "sub": sub,
            "main": dishes,
            "staple": d.get("staple") or "",
            "soup": d.get("soup") or "",
            # 源数据里 fruit 大量写的就是「水果」两个字，原样回显会变成「水果 水果」
            "fruit": "" if (d.get("fruit") or "").strip() in ("", "水果") else d.get("fruit"),
            "src": "周菜谱库"}


# ---------------------------------------------------------------- 找人
_DEPT_PEOPLE_RE = (r"(?:科长|主任|负责人|谁负责|负责|都有谁|都有什么人|都有哪些人|有几个人|几个人|多少人|哪些人|人员|名单|谁在)")

def clean_name(t):
    t = re.sub(r"(在哪个科室|在哪个部门|哪个科室|什么科室|哪个部门|是哪个科|在哪个科|"
               r"手机号|手机号码|电话|手机|号码|联系方式|是多少|多少|查一下|查查|帮我查|帮我找|请问|谁|的|"
               r"这个人|他是|她是|是)", "", t)
    return t.strip(" 　?？。,.，")


def ask_person(text):
    raw = clean_name(text)
    raw = raw.replace(" ", "").replace("　", "")
    if not raw or len(raw) > 8:
        return None

    def _num_lines(phones):
        """号码按形态自动标注：1 开头 11 位是手机，其余按座机（办公）。
        也接受 (标签, 号码) 元组，用于「科室座机」这类带上下文的号码。"""
        out, seen = [], set()
        for it in phones:
            lab, v = it if isinstance(it, (tuple, list)) else ("", it)
            v = (v or "").strip()
            if not v or v in seen:
                continue
            seen.add(v)
            if not lab:
                lab = "手机" if re.fullmatch(r"1\d{10}", v) else "办公"
            out.append([lab, v.replace("\xa0", " ").strip()])
        return out

    # 通讯录建索引（同名可用来补座机/职位）
    gidx = {}
    for g in q("SELECT name,dept,position,office_phone,mobile FROM group_contacts"):
        gidx.setdefault(g["name"].replace(" ", "").replace("　", ""), g)

    # 1) 本公司电话本（含 is_leader / leader_title，之前漏读导致查不出职务）
    rows = q("SELECT name,dept,phone,is_leader,leader_title FROM phonebook")
    for r in rows:
        nm = r["name"].replace(" ", "").replace("　", "")
        if nm == raw:
            g = gidx.get(nm)
            phones = [r["phone"]]
            if g and g.get("office_phone"):
                phones.append(g["office_phone"])
            if g and g.get("mobile"):
                phones.append(g["mobile"])
            for land, short in DEPT_PHONES.get((r.get("dept") or "").strip(), []):
                phones.append(("科室座机", land + (f"（{short}）" if short else "")))
            sub = ""
            if r.get("is_leader") and r.get("leader_title"):
                sub = (r.get("leader_title") or "").strip()
            elif g and g.get("position"):
                sub = g["position"]
            return {"type": "person", "tokens": 0,
                    "title": f"{nm} · {r['dept']}", "sub": sub,
                    "lines": _num_lines(phones), "src": "本公司电话本"}
    # 2) 通讯录
    rows = q("SELECT name,dept,position,office_phone,mobile FROM group_contacts")
    for r in rows:
        nm = r["name"].replace(" ", "").replace("　", "")
        if nm == raw:
            return {"type": "person", "tokens": 0,
                    "title": f"{nm} · {r['dept']}", "sub": r.get("position") or "",
                    "lines": _num_lines([r.get("office_phone"), r.get("mobile")]),
                    "src": "通讯录"}
    # 2.5) 直接问某个科室的座机（「运维五队电话」）；
    #      问「科长/主任/负责人」的不能在这里截胡，往下走第 3 条给人名
    #      v2：问「合同」的也不能在这里截胡（「运维五队的合同」）
    if "合同" not in text and not re.search(_DEPT_PEOPLE_RE, text):
        alias_hit = None
        for k, v in DEPT_ALIAS.items():
            if k in text and v in DEPT_PHONES:
                alias_hit = v
                break
        for dept, lst in DEPT_PHONES.items():
            if dept in raw or dept in text or dept == alias_hit:
                return {"type": "person", "tokens": 0,
                        "title": f"{dept} · 科室座机", "src": "公司电话表",
                        "lines": [["科室座机", land + (f"（{short}）" if short else "")]
                                  for land, short in lst]}
    # 3) 科室负责人
    m = re.search(r"(.+?(?:科|部|室|办)).*?(" + _DEPT_PEOPLE_RE + r")", text)
    if m:
        dept_kw = m.group(1)
        rows = q("SELECT name,dept,phone FROM phonebook WHERE dept LIKE ?", (f"%{dept_kw}%",))
        if rows:
            lines = [[re.sub(r"[\s　]+", "", r["name"]) + f"（{r['dept']}）", r["phone"]]
                     for r in rows[:6]]
            for land, short in DEPT_PHONES.get((rows[0]["dept"] or "").strip(), []):
                lines.append(["科室座机", land + (f"（{short}）" if short else "")])
            return {"type": "person", "tokens": 0,
                    "title": f"{dept_kw} · 联系方式", "src": "本公司电话本",
                    "lines": lines}
    # 4) 模糊匹配
    hits = [r for r in rows if raw in r["name"].replace(" ", "").replace("　", "")]
    if hits:
        return {"type": "person", "tokens": 0,
                "title": f"找到 {len(hits)} 个相近的", "src": "通讯录",
                "lines": [[re.sub(r'[\s　]+', '', r['name']) + f" {r['dept']}",
                           str(r.get("mobile") or r.get("office_phone") or "")] for r in hits[:5]]}
    return None


# ---------------------------------------------------------------- 物资
def ask_material(text):
    # 规格号直查：「DN100的管子」「DN200 球墨管」
    mm = re.search(r"[Dd][Nn]\s*(\d{2,4})", text)
    if mm:
        rows = q("SELECT code,name,spec,unit FROM materials WHERE spec LIKE ? OR name LIKE ? "
                 "LIMIT 8", (f"%DN{mm.group(1)}%", f"%DN{mm.group(1)}%"))
        if rows:
            return {"type": "material", "tokens": 0,
                    "title": f"规格 DN{mm.group(1)} 匹配 {len(rows)} 条", "src": "物资编码库",
                    "lines": [[f"{r['code']} {r['name']} {r['spec'] or ''}", r["unit"] or ""]
                              for r in rows]}
    kw = re.sub(r"(物资|材料|编码|规格|查一下|查查|帮我查|多少钱|是多少|多少|价格|价钱|"
                r"有没有|什么|怎么查|在哪看|在哪|的)", "", text).strip(" 　?？。,")
    if len(kw) < 2:
        return None
    # 名称+规格连着问（「球墨铸铁管 DN150」）时，按空格拆词分别检索再求交
    words = [w for w in re.split(r"[\s　]+", kw) if w]
    rows = []
    if len(words) > 1:
        base = max(words, key=len)
        cand = q("SELECT code,name,category,spec,unit FROM materials "
                 "WHERE name LIKE ? OR category LIKE ? OR spec LIKE ? LIMIT 80",
                 (f"%{base}%", f"%{base}%", f"%{base}%"))
        rest = [w for w in words if w != base]
        rows = [r for r in cand
                if all(w.lower() in f"{r.get('name','')}{r.get('category','')}{r.get('spec','')}".lower()
                       for w in rest)][:8]
        if not rows:
            rows = cand[:8]
    if not rows:
        rows = q("SELECT code,name,category,spec,unit FROM materials "
                 "WHERE name LIKE ? OR category LIKE ? LIMIT 8", (f"%{kw}%", f"%{kw}%"))
    if not rows:
        return None
    return {"type": "material", "tokens": 0,
            "title": f"物资「{kw}」匹配 {len(rows)} 条", "src": "物资编码库",
            "lines": [[f"{r['code']} {r['name']}", r["unit"] or ""] for r in rows]}


# ---------------------------------------------------------------- 合同
def ask_contract(text):
    if "合同" not in text:
        return None
    if session.get('username') not in perm_contract():
        return {"type": "contract", "tokens": 0,
                "title": "当前账号没有合同查询权限",
                "text": "合同台账只对综合部等授权账号开放，需要查询请联系综合部。",
                "lines": []}
    today = datetime.date.today()
    ym = re.search(r"(20\d{2})", text)
    year = ym.group(1) if ym else None
    if not year:
        if re.search(r"(今年|本年|这年)", text):
            year = str(today.year)
        elif re.search(r"(去年|上年)", text):
            year = str(today.year - 1)
        elif re.search(r"(前年)", text):
            year = str(today.year - 2)
    kw = re.sub(r"(20\d{2}|今年|本年|这年|去年|上年|前年|最近|最新|近期|这个月|本月|上个月|年|合同|台账|"
                r"有哪些|哪些|多少钱|多少份|多少|金额|总价|造价|价款|价格|查一下|查查|帮我查|帮我看|"
                r"看一下|看看|的|了)",
                "", text).strip(" 　?？。,.，")
    kw = re.sub(r"[？?。，,！!的呢啊呀吧了吗]+$", "", kw)
    if len(kw) < 2:
        kw = ""
    sql = "SELECT name,sign_date,price,dept,party FROM contracts WHERE 1=1"
    args = []
    if year:
        sql += " AND sign_date LIKE ?"
        args.append(f"{year}%")
    if kw:
        sql += " AND (name LIKE ? OR dept LIKE ? OR party LIKE ?)"
        args += [f"%{kw}%", f"%{kw}%", f"%{kw}%"]
    sql += " ORDER BY sign_date DESC LIMIT 6"
    rows = q(sql, tuple(args))
    scope = (year + "年" if year else "") + (f"含「{kw}」的" if kw else "") + "合同"
    note = ""
    if not rows and (year or kw):
        # 精确条件没命中：别一口回「没有」，把最近的真实记录摆出来并说清楚条件
        miss = (f"{year}年" if year else "") + (f"含「{kw}」" if kw else "")
        note = f"台账里没检索到{miss}的记录，下面是最近的 6 份。"
        rows = q("SELECT name,sign_date,price,dept,party FROM contracts "
                 "ORDER BY sign_date DESC LIMIT 6")
        scope = "合同"
    if not rows:
        return None
    if re.search(r"(金额|多少钱|总价|造价|价款|价格)", text) and not note:
        note = "金额以台账页每条记录的合同价为准（部分合同存的是报价表）。"
    return {"type": "contract", "tokens": 0,
            "title": f"{scope}，最近 {len(rows)} 份",
            "sub": note,
            "src": "合同台账",
            "lines": [[f"{r['sign_date']} {(r['name'] or '')[:26]}", f"{r['price'] or '—'}"]
                      for r in rows]}


# ---------------------------------------------------------------- 功能导航
# 业务方 2026.11.3：「物资编码在哪看」答不上来太弱智。
# 职工问得最多的往往不是数据，而是「这东西在哪儿」——先告诉人家门在哪。
# 这张表手工维护：小站加一个功能就记一条。查表不花钱。
NAV = [
    ("电话本",       ["电话本", "同事电话", "公司电话", "内部电话", "本公司电话", "同事电话本", "找人"],
     "/phonebook",    "查本公司同事的手机、科室座机和职务"),
    ("通讯录",   ["通讯录", "公司电话", "兄弟单位", "外单位电话", "兄弟单位电话"],
     "/group_contacts", "查公司各兄弟单位的联系人和办公电话"),
    ("物料查询",     ["物料查询", "物资查询", "材料查询", "物资编码", "物料编码",
                      "材料编码", "物料表", "物资表"],
     "/materials",    "按名称或规格查物料编码、规格、单位"),
    ("合同查询",     ["合同查询", "合同台账", "合同目录", "合同档案", "合同记录"],
     "/contracts",    "历年工程合同台账，可按年份翻"),
    ("合同交接",     ["合同交接", "交接确认"],
     "/handover",     "合同归档交接确认"),
    ("每日菜谱",     ["每日菜谱", "菜谱", "菜单", "每周菜谱"],
     "/menu",         "本周职工餐菜谱，一天一卡"),
    ("用餐上报",     ["用餐上报", "报餐", "报人数", "报饭", "吃不吃", "报伙"],
     "/meal_report",  "按科室勾选每天吃不吃、几个人"),
    ("午餐快送",     ["午餐快送", "午餐", "订午餐", "午饭"],
     "/lunch",        "全站范围午餐配送"),
    ("菜品点评",     ["菜品点评", "点评", "评价菜品", "菜品评分", "给菜打分", "菜怎么样"],
     "/dish_review",  "给吃过的菜打分、留言"),
    ("办公用品申领", ["办公用品", "申领", "领用品", "领东西", "领办公用品"],
     "/office_supply", "申领办公用品，走审批"),
    ("大桶水",       ["大桶水", "桶装水", "订水", "送水", "要水", "矿泉水"],
     "/water",        "科室大桶水订购记录"),
    ("我的假期",     ["我的假期", "假期", "休假", "请假", "年假", "调休", "假期余额", "剩几天"],
     "/vacation",     "查看本人假期余额和休假记录"),
    ("工地天气",     ["工地天气", "天气", "天气预报"],
     "/weather",      "工地天气预报"),
    ("预警提醒",     ["预警", "恶劣天气", "预警提醒"],
     "/alerts",       "恶劣天气和各类预警信息"),
    ("作业票",       ["作业票", "动火", "密闭空间", "挖掘", "动火作业", "受限空间"],
     "/hotwork",      "动火、密闭空间、挖掘作业票办理"),
    ("工单速回",     ["工单", "工单速回", "回复工单", "派单"],
     "/ticket-reply", "快速回复派来的工单"),
    ("报修平台",     ["报修", "报修平台", "维修", "坏了", "修理"],
     "/repair",       "设备设施报修"),
    ("生日提醒",     ["生日", "生日提醒", "谁过生日", "过生日"],
     "/birthdays",    "本月职工生日一览"),
    ("学习笔记",     ["学习笔记", "笔记", "学习资料", "学习材料"],
     "/notes",        "学习笔记和学习资料"),
    ("表格样表",     ["表格样表", "样表", "表格", "模板", "下载表格", "空白表"],
     "/templates",    "常用表格样表下载"),
    ("图片转文字",   ["图片转文字", "文字识别", "提取文字", "识别图片", "ocr", "OCR"],
     "/ocr",          "把图片里的字提取出来"),
    ("匿名建议",     ["匿名建议", "建议", "提意见", "意见", "意见建议"],
     "/suggestions",  "匿名提意见建议"),
    ("职工相册",     ["职工相册", "相册", "照片", "活动照片"],
     "/album",        "单位活动照片"),
    ("职工娱乐",     ["职工娱乐", "游戏", "娱乐", "小游戏"],
     "/games",        "休闲小游戏"),
    ("每日一签",     ["每日一签", "抽签", "签到抽签"],
     "/daily_sign",   "每天抽一句话"),
    ("更新日志",     ["更新日志", "更新记录", "新功能", "更新公告"],
     "/changelog",    "小站更新记录"),
    ("数据看板",     ["数据看板", "看板", "统计看板", "访问统计"],
     "/dashboard",    "小站访问量和报表数据"),
    ("施工日志",     ["施工日志", "工程日志", "日志上传"],
     "/sitelog",      "工程台账和施工员日志"),
    ("报表中心",     ["报表中心", "科室报表", "报表收发"],
     "/reports",      "各科室报表收发归档"),
    ("视频中心",     ["视频中心", "AI视频", "宣传片"],
     "/videos",       "小站的宣传视频"),
    ("水印工具",     ["水印工具", "加水印", "照片水印"],
     "/watermark",    "给照片批量加水印"),
    ("个人中心",     ["个人中心", "我的", "修改密码", "改密码", "个人信息", "我的账号"],
     "/my",           "个人信息、修改密码"),
]

# 指路口气：出现这些说明在问「在哪儿」，而不是在问某条具体数据
NAV_INTENT = ("在哪看", "在哪儿看", "在哪里看", "在什么地方", "在什么位置",
              "在哪找", "在哪", "在哪儿", "在哪里", "哪儿", "哪里",
              "怎么查", "怎么用", "怎么看", "怎么进", "怎么弄", "怎么翻",
              "怎么申请", "怎么订", "怎么填", "怎么报", "怎么请", "怎么走",
              "怎么办", "如何办", "如何查", "如何用", "如何申请",
              "怎么提交", "怎么上传", "怎么下载", "在哪下载", "在哪填", "在哪领", "找谁",
              "入口", "找不到", "去哪", "去哪里", "上哪", "还剩", "剩多少", "剩几天", "怎么", "找谁")

# 剥壳时按长度从长到短替换，别让短的先把长的切碎
_STRIP_WORDS = sorted([
    "在什么地方", "在什么位置", "在哪儿看", "在哪里看", "怎么申请", "怎么提交",
    "怎么上传", "怎么下载", "在哪下载", "怎么订", "怎么填", "怎么报", "怎么请",
    "怎么走", "怎么办", "如何办", "如何申请", "还剩几天", "还剩多少", "还有多少", "还有几天",
    "有多少天", "剩几天", "怎么",
    "在哪儿", "在哪里", "在哪找", "在哪看", "怎么查", "怎么用", "怎么看",
    "怎么进", "怎么弄", "怎么翻", "如何查", "如何用", "在哪填", "在哪领",
    "入口", "找不到", "去哪里", "去哪", "上哪", "哪儿", "哪里", "在哪", "还剩",
], key=len, reverse=True)


def _norm(t):
    return re.sub(r"[\s　]+", "", t or "")


def _has_nav_intent(t):
    return any(w in t for w in NAV_INTENT)


def _strip_intent(t):
    """剥掉问路口气，留下业务词：「物资编码在哪看」→「物资编码」"""
    s = t
    for w in _STRIP_WORDS:
        s = s.replace(w, "")
    s = re.sub(r"[？?。，,！!的呢啊呀吧了吗]+$", "", s.strip())
    return s.strip()


def _nav_payload(name, path, desc):
    return {"type": "nav", "tokens": 0, "src": "小站功能导航",
            "title": name, "path": path, "text": desc,
            "sub": "点一下就打开"}


def ask_nav(text):
    """问「在哪看」→ 指到对应功能页。查表，0 token。"""
    raw = _norm(text)
    if not raw:
        return None
    core = _strip_intent(raw)
    intent = _has_nav_intent(raw)
    hit, best = None, 0
    for name, keys, path, desc in NAV:
        for k in [name] + list(keys):
            if not k:
                continue
            # 有问路口气：核心词里出现功能名就算
            # 没口气：必须整句就是这个功能名，防止乱指路
            ok = (k in core) if intent else (core == k or raw == k)
            if ok and len(k) > best:
                best, hit = len(k), (name, path, desc)
    if not hit:
        return None
    name, path, desc = hit
    return _nav_payload(name, path, desc)


def _nav_core(text):
    """v2：剥壳后核心词正好等于功能名 → 直接指路，且排在查数据之前。
    「合同台账怎么翻」剥成「合同台账」；带实体的（「运维五队电话在哪看」）不拦。"""
    core = _strip_intent(_norm(text))
    if not core:
        return None
    core = re.sub(r"[？?。，,！!的呢啊呀吧了吗]+$", "", core)
    for name, keys, path, desc in NAV:
        if core == name or core in keys:
            return _nav_payload(name, path, desc)
    # 短功能词 + 问路口气（「合同怎么查」「菜谱怎么用」）
    for k, v in (("合同", "合同查询"), ("菜谱", "每日菜谱"), ("菜单", "每日菜谱"),
                 ("物资", "物料查询"), ("材料", "物料查询"), ("电话", "电话本")):
        if core == k:
            for name, keys, path, desc in NAV:
                if name == v:
                    return _nav_payload(name, path, desc)
    # 剥完只剩一两个字（「怎么请假」→「假」）或剥不干净时：
    # 只要原句里出现了明确的功能别名（≥2 字），就带路
    raw = _norm(text)
    for name, keys, path, desc in NAV:
        for k in keys:
            if len(k) >= 2 and k in raw:
                return _nav_payload(name, path, desc)
    return None


def _nav_exact(text):
    """整句话就是个小站功能名 → 直接带路。
    别把「电话本」当人名去模糊查成「找到 2 个相近的」。"""
    core = _norm(text)
    core = re.sub(r"[？?。，,！!的呢啊呀吧了吗]+$", "", core)
    for name, keys, path, desc in NAV:
        if core == name or core in keys:
            return _nav_payload(name, path, desc)
    return None


def _catalog():
    """「我能查什么」——把家底亮出来，别让人猜。"""
    return {"type": "nav", "tokens": 0, "src": "小站功能导航",
            "title": "这些我都能帮您找", "path": "",
            "text": "直接说人名、科室、物资名就能查；问「XX 在哪看」我带您过去。",
            "sub": "常用的几个，点一下试试",
            "options": ["电话本", "每日菜谱", "合同查询", "物料查询",
                        "用餐上报", "报修平台", "我的假期", "表格样表"]}


# ---------------------------------------------------------------- 检索兜底（0 token）
def _search_all(text, limit=5):
    """真没有精确命中时，也别张口就说「没懂」：把站内相关的条目捞出来。
    只搜有把握的数据源，命中几条就回几条；权限不够的源直接跳过。"""
    kw = _strip_intent(_norm(text))
    kw = re.sub(r"[？?。，,！!的呢啊呀吧了吗]+$", "", kw)
    if len(kw) < 2:
        return None
    if len(kw) > 12:
        kw = kw[:12]
    items = []

    def push(label, left, right, src=""):
        if len(items) < limit:
            items.append([left, right])

    # 电话本（人名/科室）
    for r in q("SELECT name,dept,phone FROM phonebook WHERE REPLACE(REPLACE(name,' ',''),'　','') "
               "LIKE ? OR dept LIKE ? LIMIT 3", (f"%{kw}%", f"%{kw}%")):
        push("person", re.sub(r"[\s　]+", "", r["name"]) + f"（{r['dept']}）", r["phone"] or "")
    for r in q("SELECT name,dept,position,mobile,office_phone FROM group_contacts "
               "WHERE name LIKE ? OR dept LIKE ? LIMIT 3", (f"%{kw}%", f"%{kw}%")):
        push("person", f"{r['name']}（{r['dept'] or ''}）{r['position'] or ''}",
             r["mobile"] or r["office_phone"] or "")
    # 物资
    for r in q("SELECT code,name,unit FROM materials WHERE name LIKE ? OR category LIKE ? LIMIT 3",
               (f"%{kw}%", f"%{kw}%")):
        push("material", f"{r['code']} {r['name']}", r["unit"] or "")
    # 合同（有权限才搜）
    if session.get('username') in perm_contract():
        for r in q("SELECT name,sign_date,price FROM contracts WHERE name LIKE ? OR party LIKE ? "
                   "OR dept LIKE ? LIMIT 3", (f"%{kw}%", f"%{kw}%", f"%{kw}%")):
            push("contract", f"{r['sign_date']} {(r['name'] or '')[:24]}", f"{r['price'] or ''}")
    if not items:
        return None
    return {"type": "search", "tokens": 0, "src": "站内检索",
            "title": f"没找到「{kw}」的精确结果，这些相关",
            "sub": "要更准，可以说人名、科室、物资名或年份",
            "lines": items,
            "options": ["我能查什么"]}


def _fallback(text):
    """真没命中：不说「答不上来」，给出路让人接着点。"""
    return {"type": "fallback", "tokens": 0, "src": "",
            "text": "这句话我还没学会。",
            "sub": "我擅长这些：查同事电话、科室座机、每日菜谱、物资编码、合同台账，"
                   "或者告诉您某个功能在哪。",
            "options": ["我能查什么", "今天吃什么", "科室电话", "合同台账", "物资编码在哪看"]}


def _special(text):
    """站里没有对应数据、但能给出实质答复的几类。"""
    t = _norm(text)
    # 报销/工资/社保这类业务归财务部
    if re.search(r"(报销|工资|社保|公积金|发票|财务)", t) and not re.search(r"(电话|号码|座机|在哪|怎么查)", t):
        lst = DEPT_PHONES.get("财务部", [])
        return {"type": "person", "tokens": 0, "src": "公司电话表",
                "title": "财务部", "sub": "报销、工资、社保、发票这类业务找财务部",
                "lines": [["科室座机", a + (f"（{b}）" if b else "")] for a, b in lst]}
    # 开饭时间没有结构化数据，别硬编时间，指到菜谱页
    if re.search(r"(几点开饭|开饭时间|几点吃饭|几点开餐|食堂时间)", t):
        return {"type": "nav", "tokens": 0, "src": "小站功能导航",
                "title": "每日菜谱", "path": "/menu",
                "text": "开饭时间请以食堂通知为准，菜谱每天更新在菜谱页。",
                "sub": "点一下看今天吃什么"}
    if re.search(r"(通知|公告)", t) and re.search(r"(在哪|怎么看|有没有|看)", t):
        return {"type": "hint", "tokens": 0, "src": "",
                "text": "小站没有单独的通知板块。",
                "sub": "站点更新看「更新日志」，恶劣天气看「预警提醒」；公司通知以微信群和 OA 为准。",
                "options": ["更新日志", "预警提醒", "我能查什么"]}
    if re.search(r"(谢谢|多谢|感谢|辛苦了|收到)", t):
        return {"type": "hint", "tokens": 0, "src": "",
                "text": "不客气，还有要查的直接说。",
                "options": ["我能查什么", "今天吃什么", "科室电话"]}
    if re.search(r"(小站怎么用|怎么用小站|你会什么|你能干什么|你的功能)", t):
        return _catalog()
    return None


def _greet(text):
    if re.fullmatch(r"(你好|您好|在吗|在不在|嗨|hi|hello|哈喽|老黑|你是谁|你叫什么).{0,4}", _norm(text),
                    re.I):
        return {"type": "hint", "tokens": 0, "src": "",
                "text": "您好，我是小站问答。",
                "sub": "说个名字、科室、菜名或物资名，我直接帮您查；问「在哪看」我带您过去。",
                "options": ["我能查什么", "今天吃什么", "科室电话", "合同台账"]}
    return None


# ---------------------------------------------------------------- 路由主函数
# 反问澄清用的科室清单（顺序按公司习惯排）
DEPT_LIST = ["综合部", "运维一队", "运维二队", "运维三队", "运维四队", "运维五队",
             "运维六队", "维修部", "计划部", "财务部", "仓储部", "安全部", "车队"]


def _clarify(text, kind=None):
    """意义不明的问法 → 不硬猜，反问一句并给可点选项。
    业务方要求：「别人搜了科室电话这种意义不明的，可以回复您说的是哪个科室呢」"""
    t = _norm(text)
    has_dept = any(d in t for d in DEPT_PHONES)

    # 1) 只问「科室 / 部门」的电话，没说哪个科室
    if not has_dept and re.search(r"(科室|部门|各科)", t) and \
            re.search(r"(电话|号码|座机|联系方式|分机)", t):
        return {"type": "clarify", "tokens": 0, "src": "公司电话表",
                "text": "您想查哪个科室的电话？点一个，或者直接说科室名。",
                "options": DEPT_LIST}

    # 2) 只问「电话 / 通讯录」，没说人也没说科室
    if re.fullmatch(r"(帮我)?(查|找|要)?(个|一个)?(电话|号码|联系方式|通讯录|查电话|查号码|查个人|找人|人)", t):
        return {"type": "clarify", "tokens": 0, "src": "本公司电话本",
                "text": "您要查谁？直接说姓名就行；想问科室座机，就点下面一个。",
                "options": ["综合部", "运维五队", "维修部", "财务部"]}

    # 3) 只问「合同 / 合同台账」，没说年份也没说关键词
    if re.fullmatch(r"(合同|查合同|合同怎么查|合同有哪些)",
                    t.replace("？", "").replace("?", "")):
        return {"type": "clarify", "tokens": 0, "src": "合同台账",
                "text": "您想看哪一年的合同？",
                "options": ["2025年合同", "2024年合同", "2023年合同"]}

    # 4) 只问「物资 / 编码」，没说具体物资
    if re.fullmatch(r"(物资|材料|物资编码|材料编码|编码|物资库|材料库)", t):
        return {"type": "clarify", "tokens": 0, "src": "物资编码库",
                "text": "您想查哪种物资？说个名字或规格，比如「球墨铸铁管 DN150」。",
                "options": ["管材", "阀门", "计量表", "井盖"]}

    # 5) 只问「菜谱 / 吃什么」，没说哪天
    if re.fullmatch(r"(菜谱|菜单|吃什么|今天吃啥|菜)", t):
        return {"type": "clarify", "tokens": 0, "src": "周菜谱库",
                "text": "您想看哪天的菜谱？",
                "options": ["今天吃什么", "明天吃什么", "本周菜谱"]}

    return None


# ---------------------------------------------------------------- 主路由
def route(text):
    t = text.strip()
    if not t:
        return {"type": "hint", "tokens": 0, "text": "您想问点什么？"}
    # 打招呼先接住
    g = _greet(t)
    if g:
        return g
    # 「我能查什么」先接住：这是用户不知道能问啥时的救命入口
    if re.fullmatch(r"(我能查|我能问|你会|能查|可以查)(什么|啥|哪些)?",
                    re.sub(r"[\s　?？。！!]+", "", t)):
        return _catalog()
    # 首页提示语「直接说个名字试试」这种引导句，别当查询
    if re.search(r"(说个名字|试试|举个例子|怎么用你|你能干啥|你会啥)", t):
        return _catalog()
    if re.search(r"(新功能|更新了什么|更新了啥|有啥更新)", t):
        return _nav_payload("更新日志", "/changelog", "小站更新记录")
    # 整句就是个功能名（「电话本」「报修」「表格样表」）→ 直接带路，别当人名查
    ne = _nav_exact(t)
    if ne:
        return ne
    # 有问路口气、剥壳后正好是功能名（「合同台账怎么翻」）→ 指路，排在查数据前
    if _has_nav_intent(_norm(t)):
        nc = _nav_core(t)
        if nc:
            return nc
    # 带「在哪/怎么查」的是问路，不是问数据 —— 别让澄清反问拦在这儿
    if not _has_nav_intent(_norm(t)):
        c = _clarify(t)
        if c:
            return c
    # 合同优先于电话：否则「运维五队的合同」会被科室座机截胡
    if "合同" in t:
        r = ask_contract(t)
        if r:
            return r
    if _is_menu_ask(t):
        r = ask_menu(t)
        if r:
            return r
    if re.search(r"(电话|手机|号码|联系方式|科长|主任|谁)", t):
        r = ask_person(t)
        if r:
            return r
    if re.search(r"(物资|材料|编码|管|阀|阀门|计量表|井盖)", t):
        r = ask_material(t)
        if r:
            return r
    # 什么关键词都没带、就是个名字（「某人」「张三」）→ 直接按人查
    if 2 <= len(t) <= 8 and not re.search(r"[0-9A-Za-z]", t):
        r = ask_person(t)
        if r:
            return r
    # 短句里明确提到功能名（「我想请假」「我要报修」）→ 带路
    # 放在查数据之后，避免把「食堂菜谱」这类本该查数据的抢走
    if len(_norm(t)) <= 12:
        raw = _norm(t)
        for name, keys, path, desc in NAV:
            if any(len(k) >= 2 and k in raw for k in keys):
                return _nav_payload(name, path, desc)
    # 具体数据查不到 → 是不是在问「这东西在哪儿」？
    r = ask_nav(t)
    if r:
        return r
    # 剥壳后剩个人名（「某人在哪」）→ 还是把人给他
    core = _strip_intent(_norm(t))
    if core and core != _norm(t) and 2 <= len(core) <= 8 \
            and not re.search(r"[0-9A-Za-z]", core):
        r = ask_person(core)
        if r:
            return r
    # 站里没有数据、但能给实质答复的（财务/开饭时间/致谢）
    r = _special(t)
    if r:
        return r
    # 最后一层：站内检索兜底，把相关条目捧出来
    r = _search_all(t)
    if r:
        return r
    return _fallback(t)


# ---------------------------------------------------------------- 接口
@app.route('/api/ai/suggest', methods=['GET'])
def api_ai_suggest():
    """边打字边联想：人名 / 物资 / 合同 / 功能，全部查库，0 token。"""
    if not session.get('username'):
        return jsonify({"ok": False, "err": "未登录"}), 401
    kw = (request.args.get('q') or '').strip()[:20]
    if not kw:
        return jsonify({"ok": True, "items": []})
    items, seen = [], set()

    def push(t, k, d, q):
        k = (k or '').strip()
        if not k or (t, k) in seen:
            return
        seen.add((t, k))
        items.append({"t": t, "k": k, "d": d or "", "q": q})

    # 人名：本公司电话本优先，再补通讯录
    # 库里 106 人中有 33 人存成「张三」（名字中间带空格），必须去空格再比
    kwn = re.sub(r"[\s　]+", "", kw)
    for r in q("SELECT name,dept FROM phonebook "
               "WHERE REPLACE(REPLACE(name,' ',''),'　','') LIKE ? LIMIT 4", (f"%{kwn}%",)):
        nm = re.sub(r"[\s　]+", "", r["name"])
        push("person", nm, r["dept"], nm)
    for r in q("SELECT name,dept,position FROM group_contacts "
               "WHERE REPLACE(REPLACE(name,' ',''),'　','') LIKE ? LIMIT 6", (f"%{kwn}%",)):
        nm = re.sub(r"[\s　]+", "", r["name"])
        push("person", nm, r["dept"] or r["position"], nm)
    # 功能（v2：打「合同」「菜谱」时先把入口顶出来）
    for name, keys, path, desc in NAV:
        if kw in name or any(kw in k for k in keys) or any(k.startswith(kw) for k in keys if k):
            push("nav", name, desc[:16], name)
    # 物资编码
    if len(kw) >= 2:
        for r in q("SELECT code,name FROM materials WHERE name LIKE ? LIMIT 4", (f"%{kw}%",)):
            push("material", r["name"], r["code"], r["name"])
    # 合同建议沿用合同台账的查看权限
    if len(kw) >= 2 and session.get('username') in perm_contract():
        for r in q("SELECT name,sign_date FROM contracts WHERE name LIKE ? LIMIT 3",
                   (f"%{kw}%",)):
            push("contract", (r["name"] or "")[:24], str(r["sign_date"] or "")[:7],
                 (r["name"] or "")[:24])
    return jsonify({"ok": True, "items": items[:8]})


@app.route('/api/ai/ask', methods=['POST'])
def api_ai_ask():
    if not session.get('username'):
        return jsonify({"ok": False, "err": "未登录"}), 401
    data = request.get_json(silent=True) or {}
    text = (data.get('q') or '').strip()[:80]
    if not text:
        return jsonify({"ok": False, "err": "空问题"}), 400
    try:
        r = route(text)
    except Exception as e:
        return jsonify({"ok": False, "err": f"查询出错：{e}"}), 500
    r['ok'] = True
    return jsonify(r)
