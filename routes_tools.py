# -*- coding: utf-8 -*-
"""tools模块路由 —— 由 app.py 蓝图化拆分生成（2026.8.14），勿手工编辑头部"""
import os, sys, json, time, re, threading, sqlite3, base64
from datetime import datetime, date, timedelta
from flask import request, session, redirect, url_for, jsonify, send_from_directory, abort, render_template
from werkzeug.utils import secure_filename
from PIL import Image, ImageDraw, ImageFont
from station_actions import confirm_action
from core import birthday_reminder_seen, UPLOAD_REPAIR, UPLOAD_SUPPLY, WATERMARK_DIR, _clean_dept, _get_wm_font, _weather_cache, _weather_lock, app, cleanup_old_flowers, conn, count, fetch_weather, get_db, get_ocr, get_perm_users, is_night_now, login, perm_repair, perm_supply, push_notify, push_notify_to, ADMINS

@app.route('/birthdays')
def birthdays():
    if not session.get('user_id'):
        return redirect(url_for('login'))
    cleanup_old_flowers()  # 月度清零：下月1号首次访问自动删掉上月送花记录
    conn = get_db()
    today = date.today()
    mm = today.strftime('%m')
    mmdd = today.strftime('%m-%d')
    month_cn = str(today.month) + '月'
    # 本月寿星 + 科室清洗（只留科室名）+ 花数
    import re as _re
    rows_all = conn.execute("SELECT username, display_name, dept, birthday FROM users WHERE birthday IS NOT NULL AND birthday != '' AND substr(birthday, 6, 2) = ? ORDER BY substr(birthday, 9, 2)", (mm,)).fetchall()
    unames = [r['username'] for r in rows_all]
    flower_map = {}
    if unames:
        ph = ','.join('?' * len(unames))
        frows = conn.execute(f"SELECT target_username, COUNT(*) AS cnt FROM birthday_flowers WHERE target_username IN ({ph}) AND strftime('%Y-%m', created_at) = strftime('%Y-%m', 'now', 'localtime') GROUP BY target_username", unames).fetchall()
        flower_map = {r['target_username']: r['cnt'] for r in frows}
    conn.close()
    bdays = []
    for r in rows_all:
        raw_dept = (r['dept'] or '').strip()
        m = _re.match(r'^[\u4e00-\u9fa5]{2,}', raw_dept)
        dept = m.group(0) if m else raw_dept
        bdays.append({
            'username': r['username'],
            'name': r['display_name'] or '',
            'dept': dept,
            'birthday': r['birthday'] or '',
            'is_today': (r['birthday'] or '')[5:10] == mmdd,
            'day': int((r['birthday'] or '')[8:10] or 0),
            'flowers': flower_map.get(r['username'], 0),
        })
    bdays.sort(key=lambda x: x['day'])
    return render_template('birthdays.html', bdays=bdays, month_cn=month_cn, birthday_date=today.isoformat())


@app.route('/api/birthdays/seen', methods=['GET', 'POST'])
def birthday_seen():
    user_id = session.get('user_id')
    if not user_id:
        return jsonify(ok=False), 401
    today = date.today().isoformat()
    if request.method == 'POST':
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict) or payload.get('date') != today:
            return jsonify(ok=False, date=today), 409
    conn = get_db()
    try:
        if request.method == 'POST':
            conn.execute('''INSERT INTO birthday_reminder_seen (user_id, seen_on) VALUES (?, ?)
                ON CONFLICT(user_id) DO UPDATE SET seen_on=excluded.seen_on
                WHERE birthday_reminder_seen.seen_on < excluded.seen_on''', (user_id, today))
            conn.commit()
        response = jsonify(ok=True, date=today, seen=birthday_reminder_seen(conn, today))
        response.cache_control.no_store = True
        return response
    finally:
        conn.close()

# ---- 我的假期（年假查询 2026.8.13 业务方Excel导入）----

@app.route('/vacation')
def vacation():
    if not session.get('user_id'):
        return redirect(url_for('login'))
    username = session.get('username', '')
    conn = get_db()
    # 优先取leave_info，没有则用users兜底（未录入年假数据的人员）
    row = conn.execute("SELECT display_name, dept, total_days, used_detail, remain_days, birthday_leave FROM leave_info WHERE username=?", (username,)).fetchone()
    import re as _re
    # 2026.12.09 没有个人年假数据时不再直接 return：全公司总览（vacation_all）还要往下渲染
    _row_real = row is not None
    if not _row_real:
        u = conn.execute("SELECT display_name, dept FROM users WHERE username=?", (username,)).fetchone()
        name = _re.sub(r'\s+', '', (u['display_name'] if u else username) or username)
        dept = (u['dept'] if u else '') or ''
        m = _re.match(r'^[\u4e00-\u9fa5]{2,}', dept)
        dept = m.group(0) if m else dept
        row = {'display_name': name, 'dept': dept, 'total_days': 0,
               'used_detail': '', 'remain_days': 0, 'birthday_leave': '未休'}
    raw_dept = (row['dept'] or '').strip()
    m = _re.match(r'^[\u4e00-\u9fa5]{2,}', raw_dept)
    dept = m.group(0) if m else raw_dept

    # 2026.11.19 科室年假总览（业务方需求·三科试点）：持有 vacation_lead 权限的账号
    # 可只读查看本科室全员年假，方便替不会用手机的同志查询。只读，页面不提供任何修改入口。
    def _vac_num(v):
        try:
            v = float(v or 0)
        except Exception:
            return '0'
        return str(int(v)) if v == int(v) else str(round(v, 1))

    team = None
    team_sum = None
    if username in get_perm_users('vacation_lead'):
        # 2026.12.09 设备部口径（业务方确认）：车队、汽修班、电焊班都归设备部，全科 19 人。
        # 其他科室仍按本部门单值匹配，不受影响。
        _DEPT_UNION = {'设备部': ('设备部', '车队')}
        _depts = _DEPT_UNION.get(dept, (dept,))
        _ph = ','.join('?' * len(_depts))
        try:
            trows = conn.execute(
                "SELECT username, display_name, total_days, used_detail, remain_days, birthday_leave "
                "FROM leave_info WHERE dept IN (%s) ORDER BY remain_days ASC, id ASC" % _ph, _depts).fetchall()
        except Exception:
            trows = []
        team = []
        for t in trows:
            try:
                _td = float(t['total_days'] or 0)
                _rd = float(t['remain_days'] or 0)
            except Exception:
                _td, _rd = 0.0, 0.0
            _ud = _td - _rd
            if _ud < 0:
                _ud = 0.0
            _bl = (t['birthday_leave'] or '').strip()
            if _bl and _bl != '未休':
                _m2 = _re.match(r'^(\d{1,2})\.(\d{1,2})$', _bl)
                if _m2:
                    _bl = '%d月%d日' % (int(_m2.group(1)), int(_m2.group(2)))
            team.append({
                'name': _re.sub(r'\s+', '', (t['display_name'] or t['username'] or '')),
                'total': _vac_num(_td),
                'used': _vac_num(_ud),
                'remain': _vac_num(_rd),
                'pct': round(_ud / _td * 100, 1) if _td else 0,
                'days': [x.strip() for x in (t['used_detail'] or '').split('/') if x.strip()],
                'birthday': _bl or '未休',
                'is_me': (t['username'] == username),
                'level': 'zero' if _rd <= 0 else ('warn' if _rd <= 3 else ''),
            })
        if team:
            _tot = len(team)
            _used_sum = sum(float(x['used']) for x in team)
            _rem_sum = sum(float(x['remain']) for x in team)
            team_sum = {'n': _tot, 'used': _vac_num(_used_sum),
                        'avg': _vac_num(round(_rem_sum / _tot, 1)) if _tot else '0'}

    # 2026.12.09 全公司年假总览（业务方、分管领导）：按科室分组，只读。车队并入设备部，与科室口径一致。
    all_teams = None
    all_sum = None
    if username in get_perm_users('vacation_all'):
        _ORDER = ['综合部', '财务部', '运维一队', '运维二队', '运维三队', '运维四队',
                  '运维五队', '运维六队', '计划部', '维修部', '设备部', '仓储部',
                  '安全部', '副经理', '安全总监', '食堂']
        _MERGE = {'车队': '设备部'}
        _NOTE = {'设备部': '含车队'}
        try:
            arows = conn.execute(
                "SELECT username, display_name, dept, total_days, used_detail, remain_days, birthday_leave "
                "FROM leave_info ORDER BY id ASC").fetchall()
        except Exception:
            arows = []
        _groups = {}
        _gk = []
        for t in arows:
            _raw = (t['dept'] or '').strip()
            _m3 = _re.match(r'^[\u4e00-\u9fa5]{2,}', _raw)
            _d = _MERGE.get(_m3.group(0) if _m3 else _raw, _m3.group(0) if _m3 else _raw)
            if _d not in _groups:
                _groups[_d] = []
                _gk.append(_d)
            try:
                _td = float(t['total_days'] or 0)
                _rd = float(t['remain_days'] or 0)
            except Exception:
                _td, _rd = 0.0, 0.0
            _ud = _td - _rd
            if _ud < 0:
                _ud = 0.0
            _bl = (t['birthday_leave'] or '').strip()
            if _bl and _bl != '未休':
                _m4 = _re.match(r'^(\d{1,2})\.(\d{1,2})$', _bl)
                if _m4:
                    _bl = '%d月%d日' % (int(_m4.group(1)), int(_m4.group(2)))
            _groups[_d].append({
                'name': _re.sub(r'\s+', '', (t['display_name'] or t['username'] or '')),
                'total': _vac_num(_td),
                'used': _vac_num(_ud),
                'remain': _vac_num(_rd),
                'pct': round(_ud / _td * 100, 1) if _td else 0,
                'days': [x.strip() for x in (t['used_detail'] or '').split('/') if x.strip()],
                'birthday': _bl or '未休',
                'is_me': (t['username'] == username),
                'level': 'zero' if _rd <= 0 else ('warn' if _rd <= 3 else ''),
            })

        def _ord(d):
            return _ORDER.index(d) if d in _ORDER else 99

        all_teams = []
        for _d in sorted(_gk, key=lambda x: (_ord(x), -len(_groups[x]))):
            _ms = _groups[_d]
            _n = len(_ms)
            all_teams.append({
                'dept': _d,
                'note': _NOTE.get(_d, ''),
                'n': _n,
                'used': _vac_num(sum(float(x['used']) for x in _ms)),
                'avg': _vac_num(round(sum(float(x['remain']) for x in _ms) / _n, 1)) if _n else '0',
                'members': _ms,
            })
        if all_teams:
            _tn = sum(g['n'] for g in all_teams)
            _tu = sum(float(g['used']) for g in all_teams)
            _tr = sum(float(m['remain']) for g in all_teams for m in g['members'])
            all_sum = {'n': _tn, 'depts': len(all_teams), 'used': _vac_num(_tu),
                       'avg': _vac_num(round(_tr / _tn, 1)) if _tn else '0'}

    conn.close()
    detail = (row['used_detail'] or '').strip()
    used_list = [x.strip() for x in detail.split('/') if x.strip()]
    # 生日假日期转中文（1.9 → 1月9日）
    bl_raw = (row['birthday_leave'] or '').strip()
    bl_disp = bl_raw
    if bl_raw and bl_raw != '未休':
        m2 = _re.match(r'^(\d{1,2})\.(\d{1,2})$', bl_raw)
        if m2:
            bl_disp = f'{int(m2.group(1))}月{int(m2.group(2))}日'
    # 2026.11.19 修复：leave_info 里存在占位行（total_days=0、remain_days='' 空串），
    # 直接进模板会触发 `'' % 1` 的 TypeError -> 整页 500。这里统一归一成 float。
    def _f_num(v):
        try:
            return float(v)
        except (TypeError, ValueError):
            return 0.0

    return render_template('vacation.html', has_data=_row_real,
        name=_re.sub(r'\s+', '', (row['display_name'] or username)),
        dept=dept,
        total_days=_f_num(row['total_days']),
        used_detail=detail,
        used_list=used_list,
        remain_days=_f_num(row['remain_days']),
        birthday_leave=bl_disp,
        team=team, team_sum=team_sum,
        all_teams=all_teams, all_sum=all_sum)

# ---- 午餐订饭 ----

@app.route('/api/birthday_flower', methods=['POST'])
def api_birthday_flower():
    if not session.get('user_id'):
        return jsonify({'ok': False, 'error': '未登录'}), 401
    cleanup_old_flowers()  # 月度清零：下月1号首次送花自动删掉上月记录
    data = request.get_json(silent=True) or {}
    target = (data.get('username') or '').strip()
    sender = session.get('username', '')
    if not target:
        return jsonify({'ok': False, 'error': '参数错误'}), 400
    if target == sender:
        return jsonify({'ok': False, 'error': '不能给自己送花哦'}), 400
    conn = get_db()
    # 校验目标存在且有生日
    u = conn.execute("SELECT username FROM users WHERE username=? AND birthday IS NOT NULL AND birthday != ''", (target,)).fetchone()
    if not u:
        conn.close()
        return jsonify({'ok': False, 'error': '该职工不存在'}), 404
    conn.execute("INSERT INTO birthday_flowers (target_username, sender_username) VALUES (?, ?)", (target, sender))
    conn.commit()
    cnt = conn.execute("SELECT COUNT(*) FROM birthday_flowers WHERE target_username=? AND strftime('%Y-%m', created_at) = strftime('%Y-%m', 'now', 'localtime')", (target,)).fetchone()[0]
    conn.close()
    return jsonify({'ok': True, 'flowers': cnt})

@app.route('/dashboard')
def dashboard():
    if 'username' not in session:
        return redirect(url_for('login'))
    # 2026.8.31 业务方拍板：数据看板仅管理员可见（内容为管理视角统计，全员裸奔不合适）
    if session.get('username') not in ADMINS and session.get('username') != 'user4':  # 2026.11.27 张总与站长同级「可看」
        return render_template('no_access.html'), 403
    conn = get_db()
    cur = conn.execute('''SELECT
        (SELECT COUNT(*) FROM users),
        (SELECT COUNT(*) FROM study_notes),
        (SELECT COUNT(*) FROM form_templates),
        (SELECT COUNT(*) FROM materials),
        (SELECT COUNT(*) FROM group_contacts),
        (SELECT COUNT(*) FROM contracts),
        (SELECT COUNT(*) FROM suggestions WHERE is_deleted=0)
    ''').fetchone()
    # 判断是否有新建议（根据上次查看时间）
    sug_last = session.get('sug_last_view')
    if sug_last:
        sug_unread = conn.execute("SELECT COUNT(*) FROM suggestions WHERE is_deleted=0 AND created_at > ?", (sug_last,)).fetchone()[0]
    else:
        sug_unread = cur[6]  # 从未看过则全部算未读
    ho_pending = conn.execute("SELECT COUNT(*) FROM handover WHERE status='待交接'").fetchone()[0]
    supply_pending = conn.execute("SELECT COUNT(*) FROM office_supply_orders WHERE status='pending'").fetchone()[0]
    conn.close()
    return render_template('dashboard.html',
        phone_count=cur[0], note_count=cur[1],
        form_count=cur[2], mat_count=cur[3],
        gc_count=cur[4], ct_count=cur[5],
        sug_count=cur[6],
        ho_pending=ho_pending, supply_pending=supply_pending)

@app.route('/watermark', methods=['GET', 'POST'])
def watermark_page():
    if not session.get('user_id'):
        return redirect(url_for('login'))
    result = None
    error = None
    if request.method == 'POST':
        img_file = request.files.get('image')
        text = request.form.get('text', '').strip()
        font_size = request.form.get('font_size', 48, type=int)
        opacity = request.form.get('opacity', 50, type=int)
        if not img_file or img_file.filename == '':
            error = '请选择图片'
        elif not text:
            error = '请输入水印文字'
        else:
            from PIL import Image, ImageDraw
            import uuid, math
            try:
                img_rgb = Image.open(img_file).convert('RGB')
                img_w, img_h = img_rgb.size
                fs = max(int(min(img_w, img_h) * 0.04), min(font_size, int(min(img_w, img_h) * 0.12)))
                font = _get_wm_font(fs)
                draw_temp = ImageDraw.Draw(Image.new('RGB', (1, 1)))
                bbox = draw_temp.textbbox((0, 0), text, font=font)
                tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
                alpha_val = int(255 * opacity / 100)

                # 斜45度平铺水印
                diag = int(math.sqrt(img_w**2 + img_h**2)) + fs * 4
                # 白色文字图
                txt_img = Image.new('RGB', (tw + fs, th + fs), (0, 0, 0))
                txt_draw = ImageDraw.Draw(txt_img)
                txt_draw.text((fs // 2, fs // 2), text, font=font, fill=(255, 255, 255))
                txt_rot = txt_img.rotate(45, expand=True, resample=Image.BICUBIC)
                rw, rh = txt_rot.size
                sp = max(tw, th) * 2.2
                rows = int(diag / sp) + 3

                # 白色水图层
                white_layer = Image.new('RGB', (diag, diag), (0, 0, 0))
                for row in range(-1, rows):
                    for col in range(-1, rows):
                        white_layer.paste(txt_rot,
                                          (int(col * sp - rw), int(row * sp - rh)))

                # 文字 mask
                txt_mask = Image.new('L', (tw + fs, th + fs), 0)
                tm_draw = ImageDraw.Draw(txt_mask)
                tm_draw.text((fs // 2, fs // 2), text, font=font, fill=255)
                txt_mask_rot = txt_mask.rotate(45, expand=True, resample=Image.BICUBIC)
                mask_full = Image.new('L', (diag, diag), 0)
                tile_alpha = int(alpha_val * 0.65)
                for row in range(-1, rows):
                    for col in range(-1, rows):
                        mask_full.paste(txt_mask_rot,
                                        (int(col * sp - rw), int(row * sp - rh)))

                mask_full = mask_full.point(lambda p: min(255, int(p * tile_alpha / 255)))

                cx, cy = (diag - img_w) // 2, (diag - img_h) // 2
                white_crop = white_layer.crop((cx, cy, cx + img_w, cy + img_h))
                mask_crop = mask_full.crop((cx, cy, cx + img_w, cy + img_h))

                watermarked = Image.composite(white_crop, img_rgb, mask_crop)

                out_name = f'wm_{uuid.uuid4().hex[:8]}.jpg'
                out_path = os.path.join(WATERMARK_DIR, out_name)
                watermarked.save(out_path, 'JPEG', quality=92)
                result = {
                    'image': url_for('static', filename=f'watermarks/{out_name}'),
                    'download': url_for('wm_download', filename=out_name),
                }
            except Exception as e:
                error = f'处理失败: {str(e)}'
    return render_template('watermark.html', result=result, error=error)

@app.route('/wm_download/<filename>')
def wm_download(filename):
    if not session.get('user_id'):
        return redirect(url_for('login'))
    return send_from_directory(WATERMARK_DIR, filename, as_attachment=True)

# ---- OCR文字识别 ----
@app.route('/ocr', methods=['GET', 'POST'])
def ocr_page():
    if not session.get('user_id'):
        return redirect(url_for('login'))
    result_text = ''
    filename = ''
    error = ''
    if request.method == 'POST':
        if 'image' not in request.files:
            error = '请选择图片'
        else:
            f = request.files['image']
            if f.filename == '':
                error = '请选择图片'
            else:
                from werkzeug.utils import secure_filename
                import uuid
                ext = f.filename.rsplit('.', 1)[-1].lower() if '.' in f.filename else 'jpg'
                save_name = f'ocr_{uuid.uuid4().hex[:8]}.jpg'
                save_path = os.path.join(app.config['UPLOAD_FOLDER'], save_name)
                from PIL import Image
                img = Image.open(f)
                w, h = img.size
                if w > 1000 or h > 1000:
                    ratio = 1000 / max(w, h)
                    img = img.resize((int(w*ratio), int(h*ratio)), Image.LANCZOS)
                img.save(save_path, 'JPEG', quality=70)
                filename = save_name
                try:
                    engine = get_ocr()
                    result, elapse = engine(save_path)
                    if result:
                        lines = [item[1] for item in result]
                        # 智能合并断行：如果上一行末尾没有句号且下一行不是编号开头，合并
                        merged = []
                        for line in lines:
                            line = line.strip()
                            if not line:
                                continue
                            if merged and not merged[-1][-1] in '。！？）】' and not (line and line[0].isdigit()):
                                merged[-1] += line
                            else:
                                merged.append(line)
                        result_text = '\n'.join(merged)
                    else:
                        error = '未识别到文字，请换一张清晰的图片试试'
                except Exception as e:
                    error = f'识别失败: {str(e)}'
                finally:
                    import threading
                    def delayed_clean(p):
                        import time, os
                        time.sleep(3600)
                        if os.path.exists(p):
                            os.remove(p)
                    threading.Thread(target=delayed_clean, args=(save_path,), daemon=True).start()
    return render_template('ocr.html', result_text=result_text, filename=filename, error=error)

# ---- 更新日志 ----
@app.route('/changelog')
def changelog():
    if not session.get('user_id'):
        return redirect(url_for('login'))
    conn = get_db()
    rows = conn.execute("SELECT * FROM changelog ORDER BY date DESC, id DESC").fetchall()
    conn.close()
    return render_template('changelog.html', logs=rows)

@app.route('/weather')
def weather():
    global _weather_cache
    import time as _time
    now = _time.time()
    fresh = _weather_cache['data'] and (now - _weather_cache['ts'] <= 1800)
    if not fresh:
        # 缓存过期/无缓存：尝试抢锁拉取；抢不到=别人在拉，直接用旧数据兜底（绝不阻塞页面）
        if _weather_lock.acquire(blocking=False):
            try:
                _weather_cache['data'] = fetch_weather()
                _weather_cache['ts'] = _time.time()
            finally:
                _weather_lock.release()
    cities = _weather_cache['data']
    if not cities:
        # 完全没有数据（首次且抢锁失败）：同步拉一次
        cities = fetch_weather()
        _weather_cache['data'] = cities
        _weather_cache['ts'] = _time.time()
    wd_cn2 = ['周一', '周二', '周三', '周四', '周五', '周六', '周日'][date.today().weekday()]
    today_cn = f"{date.today().month}月{date.today().day}日 · {wd_cn2}"
    updated_at = cities[0]['time'] if cities and cities[0].get('time') else ''
    return render_template('weather.html', cities=cities, today_cn=today_cn, updated_at=updated_at, night=is_night_now())

@app.route('/api/weather_refresh', methods=['POST'])
def weather_refresh():
    """手动刷新天气（默认30分钟缓存，工地急用可手动拉最新）"""
    global _weather_cache
    if not session.get('user_id'):
        return jsonify({'ok': False, 'error': '未登录'}), 401
    import time as _time
    _weather_cache['data'] = fetch_weather()
    _weather_cache['ts'] = _time.time()
    return jsonify({'ok': True})

# ---- 恶劣天气预警推送（2026.8.6上线：中央气象台示例市预警→全员推送+首页红条）----
# 数据源：中央气象台 nmc.cn 免费接口（无需key），与工地天气同源体系
# 安全设计：后台daemon线程轮询+异常全静默+本地SQLite去重+异步推送，绝不影响首页速度
@app.route('/alerts')
def alerts():
    """示例市气象预警列表页（2026.8.12：红条点击进本地页，不再跳nmc.cn外链避免404白屏）"""
    if not session.get('user_id'):
        return redirect(url_for('login'))
    import re as _re
    _ALERT_ICONS = {'雷电': '⚡', '暴雨': '🌧', '大风': '🌪', '大雾': '🌫', '高温': '🔥',
                    '寒潮': '❄️', '暴雪': '🌨', '冰雹': '🧊', '台风': '🌀', '霾': '😷'}
    _LEVEL_COLORS = {'蓝': '#3b82f6', '黄': '#f59e0b', '橙': '#f97316', '红': '#ef4444'}
    conn = get_db()
    rows = conn.execute('SELECT title, issuetime, url FROM weather_alerts ORDER BY issuetime DESC, alertid DESC LIMIT 30').fetchall()
    conn.close()
    out = []
    for r in rows:
        t = r['title']
        m = _re.search(r'[蓝黄橙红]色预警', t)
        level = m.group(0)[0] if m else '黄'
        icon = '⚠️'
        for k, v in _ALERT_ICONS.items():
            if k in t:
                icon = v
                break
        out.append({'title': t, 'issuetime': r['issuetime'], 'url': r['url'],
                    'level': level, 'color': _LEVEL_COLORS.get(level, '#f59e0b'), 'icon': icon})
    return render_template('alerts.html', rows=out, count=len(out))

@app.route('/repair', methods=['GET', 'POST'])
def repair():
    if not session.get('user_id'):
        return redirect(url_for('login'))
    username = session.get('username', '')
    is_admin = username in perm_repair()
    conn = get_db()
    if request.method == 'POST':
        rtype = (request.form.get('rtype') or '').strip()
        desc = (request.form.get('desc') or '').strip()
        if not rtype or not desc:
            conn.close()
            return jsonify({'ok': False, 'error': '请填写报修类型和描述'}), 400
        photo_path = None
        import uuid
        if 'photo' in request.files:
            f = request.files['photo']
            if f and f.filename:
                ext = f.filename.rsplit('.', 1)[-1].lower() if '.' in f.filename else 'jpg'
                if ext not in ('jpg', 'jpeg', 'png', 'gif', 'webp'):
                    ext = 'jpg'
                save_name = f'repair_{uuid.uuid4().hex[:12]}.jpg'
                save_full = os.path.join(UPLOAD_REPAIR, save_name)
                try:
                    # 压缩：最长边1200px/JPEG80，2MB原图→约200KB，卡片秒开（2026.8.12业务方反馈卡片像半成品）
                    from PIL import Image as _RImg
                    _img = _RImg.open(f)
                    if _img.mode not in ('RGB', 'L'):
                        _img = _img.convert('RGB')
                    _w, _h = _img.size
                    if _w > 1200 or _h > 1200:
                        _ratio = 1200 / max(_w, _h)
                        _img = _img.resize((int(_w * _ratio), int(_h * _ratio)), _RImg.LANCZOS)
                    _img.save(save_full, 'JPEG', quality=80)
                except Exception:
                    f.seek(0)
                    f.save(save_full)
                photo_path = f'uploads/repair_photos/{save_name}'
        u = conn.execute("SELECT display_name, dept FROM users WHERE username=?", (username,)).fetchone()
        display_name = u['display_name'] if u else username
        dept = _clean_dept(u['dept'] if u else '')
        conn.execute("INSERT INTO repairs (username, display_name, dept, repair_type, description, photo_path) VALUES (?,?,?,?,?,?)",
                     (username, display_name, dept, rtype, desc, photo_path))
        conn.commit()
        rid = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        conn.close()
        push_notify('repair', '🔧 新报修', f'{display_name}：{desc[:30]}', '/repair')
        return jsonify({'ok': True, 'id': rid, 'rtype': rtype, 'desc': desc, 'photo': photo_path or '', 'ct': __import__('datetime').datetime.now().strftime('%Y-%m-%d %H:%M')})
    # GET
    my_rows = []
    admin_rows = []
    if is_admin:
        admin_rows = conn.execute("SELECT r.*, substr(r.created_at, 1, 16) AS ct FROM repairs r ORDER BY CASE r.status WHEN 'pending' THEN 0 WHEN 'doing' THEN 1 ELSE 2 END, r.created_at DESC LIMIT 200").fetchall()
    else:
        my_rows = conn.execute("SELECT r.*, substr(r.created_at, 1, 16) AS ct FROM repairs r WHERE r.username=? ORDER BY r.created_at DESC LIMIT 50", (username,)).fetchall()
    u = conn.execute("SELECT display_name, dept FROM users WHERE username=?", (username,)).fetchone()
    my_name = u['display_name'] if u else username
    my_dept = _clean_dept(u['dept'] if u else '')
    conn.close()
    return render_template('repair.html', is_admin=is_admin, my_rows=my_rows, admin_rows=admin_rows, my_name=my_name, my_dept=my_dept, night=is_night_now())

@app.route('/api/repair_status', methods=['POST'])
def repair_status():
    """管理员更新报修状态：pending→doing→done"""
    if not session.get('user_id') or session.get('username') not in perm_repair():
        return jsonify({'ok': False, 'error': '无权限'}), 403
    data = request.get_json(silent=True) or {}
    rid = data.get('id')
    status = (data.get('status') or '').strip()
    if not rid or status not in ('pending', 'doing', 'done'):
        return jsonify({'ok': False, 'error': '参数错误'}), 400
    conn = get_db()
    conn.execute("UPDATE repairs SET status=?, handled_at=datetime('now','localtime') WHERE id=?", (status, rid))
    conn.commit()
    row = conn.execute("SELECT username, display_name, repair_type FROM repairs WHERE id=?", (rid,)).fetchone()
    pending = conn.execute("SELECT COUNT(*) FROM repairs WHERE status='pending'").fetchone()[0]
    conn.close()
    # 状态变更回执→提交职工（2026.8.12业务方需求：提交人实时收到工单进度，用Web Push定向推送）
    if row:
        _st_txt = {'doing': '处理中', 'done': '已完成'}.get(status, '')
        if _st_txt:
            push_notify_to(row['username'], 'repair_status', '🛠 工单进度更新',
                           f"您报修的『{row['repair_type']}』已更新为：{_st_txt}", '/repair')
    return jsonify({'ok': True, 'pending': pending})

@app.route('/office_supply')
def office_supply():
    if not session.get('user_id'):
        return redirect(url_for('login'))
    return render_template('office_supply.html')

@app.route('/api/me')
def api_me():
    if not session.get('user_id'):
        return jsonify({'error': '未登录'}), 401
    conn = get_db()
    user = conn.execute("SELECT dept FROM users WHERE username=?", (session['username'],)).fetchone()
    conn.close()
    raw = user['dept'] if user and user['dept'] else ''
    import re
    m = re.match(r'^(.+?)\d+人', raw)
    dept = m.group(1).strip() if m else raw.strip()
    return jsonify({
        'username': session['username'],
        'display_name': session['display_name'],
        'dept': dept
    })

@app.route('/api/office_supply/submit', methods=['POST'])
def office_supply_submit():
    if not session.get('user_id'):
        return jsonify({'ok': False, 'error': '未登录'}), 401
    items_json = request.form.get('items', '[]')
    remark = request.form.get('remark', '').strip()
    import json as json_i
    items_list = json_i.loads(items_json)
    if not items_list or not isinstance(items_list, list):
        return jsonify({'ok': False, 'error': '请填写申领物品'}), 400
    # 校验数据
    for it in items_list:
        if not it.get('name', '').strip():
            return jsonify({'ok': False, 'error': '物品名称不能为空'}), 400
    photo_path = None
    if 'photo' in request.files:
        f = request.files['photo']
        if f and f.filename:
            import uuid
            ext = f.filename.rsplit('.', 1)[-1].lower() if '.' in f.filename else 'jpg'
            save_name = f'supply_{uuid.uuid4().hex[:12]}.{ext}'
            save_path = os.path.join(UPLOAD_SUPPLY, save_name)
            f.save(save_path)
            photo_path = f'uploads/supply_photos/{save_name}'
    conn = get_db()
    # 从数据库取科室（去掉后面的人数电话）
    user = conn.execute("SELECT dept FROM users WHERE username=?", (session['username'],)).fetchone()
    raw = user['dept'] if user and user['dept'] else ''
    import re
    m = re.match(r'^(.+?)\d+人', raw)
    dept = m.group(1).strip() if m else raw.strip()
    # 写入主表
    items_text = '、'.join([f"{it['name']}{it.get('qty','')}{it.get('unit','')}" for it in items_list])
    cur = conn.execute('''INSERT INTO office_supply_orders 
        (username, display_name, dept, items_text, photo_path, remark, created_at)
        VALUES (?, ?, ?, ?, ?, ?, datetime('now', 'localtime'))''',
        (session['username'], session['display_name'], dept, items_text, photo_path, remark))
    order_id = cur.lastrowid
    # 写入明细表
    for it in items_list:
        qty = float(it.get('qty', 1)) if it.get('qty') else 1
        conn.execute('''INSERT INTO supply_items (order_id, item_name, quantity, unit) VALUES (?, ?, ?, ?)''',
                     (order_id, it['name'].strip(), qty, it.get('unit', '').strip()))
    conn.commit()
    conn.close()
    push_notify('supply', '📦 新用品申领', f"{session.get('display_name', '')}：{items_text[:40]}", '/office_supply')
    return jsonify({'ok': True, 'message': '申领成功，等待审核'})

@app.route('/api/office_supply/pending_count')
def office_supply_pending_count():
    if not session.get('user_id'):
        return jsonify({'count': 0})
    SUPPLY_USERS = perm_supply()
    if session.get('username') not in SUPPLY_USERS:
        return jsonify({'count': 0})
    conn = get_db()
    c = conn.execute("SELECT COUNT(*) FROM office_supply_orders WHERE status='pending'").fetchone()[0]
    conn.close()
    return jsonify({'count': c})

@app.route('/admin/office_supply')
def admin_office_supply():
    if not session.get('user_id'):
        return redirect(url_for('login'))
    SUPPLY_USERS = perm_supply()
    if session.get('username') not in SUPPLY_USERS:
        return render_template('no_access.html'), 403
    page = request.args.get('page', 1, type=int)
    per_page = 20
    offset = (page - 1) * per_page
    status_filter = request.args.get('status', 'all')
    conn = get_db()
    where = ''
    params = []
    if status_filter == 'pending':
        where = "WHERE status='pending'"
    elif status_filter == 'approved':
        where = "WHERE status='approved'"
    elif status_filter == 'rejected':
        where = "WHERE status='rejected'"
    total = conn.execute(f"SELECT COUNT(*) FROM office_supply_orders {where}").fetchone()[0]
    # 各状态总数（用于标签页显示）
    cnt_all = conn.execute("SELECT COUNT(*) FROM office_supply_orders").fetchone()[0]
    cnt_pending = conn.execute("SELECT COUNT(*) FROM office_supply_orders WHERE status='pending'").fetchone()[0]
    cnt_approved = conn.execute("SELECT COUNT(*) FROM office_supply_orders WHERE status='approved'").fetchone()[0]
    cnt_rejected = conn.execute("SELECT COUNT(*) FROM office_supply_orders WHERE status='rejected'").fetchone()[0]
    rows = conn.execute(f"SELECT * FROM office_supply_orders {where} ORDER BY created_at DESC LIMIT ? OFFSET ?", 
                       (per_page, offset)).fetchall()
    # 获取每单的明细
    items_map = {}
    for r in rows:
        items_map[r['id']] = conn.execute("SELECT * FROM supply_items WHERE order_id=? ORDER BY id", (r['id'],)).fetchall()
    total_pages = max(1, (total + per_page - 1) // per_page)
    conn.close()
    return render_template('admin_supply.html', orders=rows, items_map=items_map, page=page, total_pages=total_pages,
                          status=status_filter, total=total,
                          cnt_all=cnt_all, cnt_pending=cnt_pending, cnt_approved=cnt_approved, cnt_rejected=cnt_rejected)

@app.route('/admin/office_supply/approve/<int:id>', methods=['GET', 'POST'])
def admin_office_supply_approve(id):
    SUPPLY_USERS = perm_supply()
    if not session.get('user_id') or session.get('username') not in SUPPLY_USERS:
        return redirect(url_for('login'))
    confirmation = confirm_action('通过这条用品申领？', url_for('admin_office_supply'))
    if confirmation is not None:
        return confirmation
    conn = get_db()
    conn.execute("UPDATE office_supply_orders SET status='approved' WHERE id=? AND status='pending'", (id,))
    conn.commit()
    conn.close()
    return redirect(url_for('admin_office_supply'))

@app.route('/admin/office_supply/reject/<int:id>', methods=['GET', 'POST'])
def admin_office_supply_reject(id):
    SUPPLY_USERS = perm_supply()
    if not session.get('user_id') or session.get('username') not in SUPPLY_USERS:
        return redirect(url_for('login'))
    confirmation = confirm_action('驳回这条用品申领？', url_for('admin_office_supply'))
    if confirmation is not None:
        return confirmation
    conn = get_db()
    conn.execute("UPDATE office_supply_orders SET status='rejected' WHERE id=? AND status='pending'", (id,))
    conn.commit()
    conn.close()
    return redirect(url_for('admin_office_supply'))

@app.route('/admin/office_supply/delete/<int:id>', methods=['GET', 'POST'])
def admin_office_supply_delete(id):
    SUPPLY_USERS = perm_supply()
    if not session.get('user_id') or session.get('username') not in SUPPLY_USERS:
        return redirect(url_for('login'))
    confirmation = confirm_action('删除这条用品申领？', url_for('admin_office_supply'))
    if confirmation is not None:
        return confirmation
    conn = get_db()
    conn.execute("DELETE FROM supply_items WHERE order_id=?", (id,))
    conn.execute("DELETE FROM office_supply_orders WHERE id=?", (id,))
    conn.commit()
    conn.close()
    return redirect(url_for('admin_office_supply'))

@app.route('/admin/office_supply/export')
def admin_office_supply_export():
    SUPPLY_USERS = perm_supply()
    if not session.get('user_id') or session.get('username') not in SUPPLY_USERS:
        return redirect(url_for('login'))
    from openpyxl import Workbook
    from openpyxl.styles import Font, Alignment, Border, Side, PatternFill
    from datetime import datetime
    import io
    conn = get_db()
    all_orders = conn.execute("SELECT * FROM office_supply_orders WHERE status='approved' ORDER BY dept, display_name, created_at").fetchall()
    # 获取所有明细
    all_items = {}
    for o in all_orders:
        all_items[o['id']] = conn.execute("SELECT * FROM supply_items WHERE order_id=? ORDER BY id", (o['id'],)).fetchall()
    conn.close()
    
    wb = Workbook()
    ws = wb.active
    ws.title = '办公用品领用统计'
    
    ws.merge_cells('A1:I1')
    ws['A1'] = '办公用品领用统计表'
    ws['A1'].font = Font(name='黑体', size=14, bold=True)
    ws['A1'].alignment = Alignment(horizontal='center')
    ws.row_dimensions[1].height = 35
    
    headers = ['序号', '科室', '姓名', '品名', '数量', '单位', '申领日期', '购入', '领用']
    for i, h in enumerate(headers, 1):
        c = ws.cell(row=2, column=i, value=h)
        c.font = Font(name='黑体', size=10, bold=True)
        c.alignment = Alignment(horizontal='center', vertical='center')
        c.border = Border(left=Side(style='thin'), right=Side(style='thin'), top=Side(style='thin'), bottom=Side(style='thin'))
        c.fill = PatternFill(start_color='D9E2F3', end_color='D9E2F3', fill_type='solid')
    
    from collections import OrderedDict
    dept_data = OrderedDict()
    for o in all_orders:
        d = o['dept'] or '未填写科室'
        if d not in dept_data:
            dept_data[d] = []
        dept_data[d].append(o)
    
    ws.column_dimensions['A'].width = 6
    ws.column_dimensions['B'].width = 14
    ws.column_dimensions['C'].width = 10
    ws.column_dimensions['D'].width = 16
    ws.column_dimensions['E'].width = 8
    ws.column_dimensions['F'].width = 8
    ws.column_dimensions['G'].width = 14
    ws.column_dimensions['H'].width = 10
    ws.column_dimensions['I'].width = 10
    
    row = 3
    seq = 1
    bf = Font(name='仿宋_GB2312', size=10)
    ca = Alignment(horizontal='center', vertical='center')
    
    for dept, orders in dept_data.items():
        # 科室标题行
        ws.merge_cells(f'A{row}:I{row}')
        c = ws.cell(row=row, column=1, value=f'【{dept}】')
        c.font = Font(name='黑体', size=10, bold=True)
        c.fill = PatternFill(start_color='E8F0FE', end_color='E8F0FE', fill_type='solid')
        for col in range(1, 10):
            ws.cell(row=row, column=col).border = Border(bottom=Side(style='thin'))
        row += 1
        total_items = 0
        for o in orders:
            items = all_items.get(o['id'], [])
            n = len(items) if items else 1
            start_row = row
            end_row = row + n - 1
            
            for i_idx in range(n):
                if items and i_idx < len(items):
                    it = items[i_idx]
                    item_name = it['item_name']
                    qty = str(int(it['quantity']) if it['quantity'] == int(it['quantity']) else it['quantity'])
                    unit = it['unit'] or ''
                elif not items and i_idx == 0:
                    item_name = o['items_text']
                    qty = ''
                    unit = ''
                else:
                    item_name = ''
                    qty = ''
                    unit = ''
                
                for col, val in [(1, seq), (4, item_name), (5, qty), (6, unit), (7, o['created_at'][:10]), (8, ''), (9, '')]:
                    cl = ws.cell(row=row, column=col, value=val)
                    cl.font = bf; cl.alignment = ca if col != 4 else ca
                    cl.border = Border(left=Side(style='thin'), right=Side(style='thin'), top=Side(style='thin'), bottom=Side(style='thin'))
                # 科室、姓名列画框
                for col in [2, 3]:
                    cl = ws.cell(row=row, column=col)
                    cl.border = Border(left=Side(style='thin'), right=Side(style='thin'), top=Side(style='thin'), bottom=Side(style='thin'))
                row += 1
                total_items += 1
            
            # 合并单元格
            if n > 1:
                ws.merge_cells(f'A{start_row}:A{end_row}')
                ws.merge_cells(f'B{start_row}:B{end_row}')
                ws.merge_cells(f'C{start_row}:C{end_row}')
                ws.merge_cells(f'G{start_row}:G{end_row}')
            
            # 填入合并后的值（只在第一行）
            ws.cell(row=start_row, column=1, value=seq).font = bf
            ws.cell(row=start_row, column=1).alignment = ca
            ws.cell(row=start_row, column=2, value=dept).font = bf
            ws.cell(row=start_row, column=2).alignment = ca
            ws.cell(row=start_row, column=3, value=o['display_name']).font = bf
            ws.cell(row=start_row, column=3).alignment = ca
            
            seq += 1
        
        # 科室小计
        ws.merge_cells(f'A{row}:F{row}')
        ws.cell(row=row, column=1, value=f'小计：{total_items}件物品').font = Font(name='仿宋_GB2312', size=10, bold=True)
        for col in range(1, 10):
            ws.cell(row=row, column=col).border = Border(bottom=Side(style='thin'))
        row += 1
    
    output = io.BytesIO()
    wb.save(output)
    output.seek(0)
    
    from flask import send_file
    return send_file(output, mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                     as_attachment=True, download_name=f'办公用品领用统计_{datetime.now().strftime("%Y%m%d")}.xlsx')

# ---- OCR AJAX ----
@app.route('/ocr_ajax', methods=['POST'])
def ocr_ajax():
    if not session.get('user_id'):
        return jsonify({'ok': False, 'error': '未登录'})
    if 'image' not in request.files:
        return jsonify({'ok': False, 'error': '请选择图片'})
    f = request.files['image']
    if f.filename == '':
        return jsonify({'ok': False, 'error': '请选择图片'})
    import uuid
    ext = f.filename.rsplit('.', 1)[-1].lower() if '.' in f.filename else 'jpg'
    save_name = f'ocr_{uuid.uuid4().hex[:8]}.jpg'
    save_path = os.path.join(app.config['UPLOAD_FOLDER'], save_name)
    # 缩小图片再保存（手机照片太大，OCR慢）
    from PIL import Image
    img = Image.open(f)
    w, h = img.size
    max_side = 800 if request.args.get('crop') == 'top' else 1000
    if w > max_side or h > max_side:
        ratio = max_side / max(w, h)
        img = img.resize((int(w*ratio), int(h*ratio)), Image.LANCZOS)
    # 如果是手填页调用（?crop=top），只识别上半部分（编号通常在右上角）
    if request.args.get('crop') == 'top':
        cw, ch = img.size
        img = img.crop((0, 0, cw, ch//2))
    img.save(save_path, 'JPEG', quality=70)
    try:
        engine = get_ocr()
        result, elapse = engine(save_path)
        if result:
            lines = [item[1] for item in result]
            # 智能合并断行
            merged = []
            for line in lines:
                line = line.strip()
                if not line:
                    continue
                if merged and not merged[-1][-1] in '。！？）】' and not (line and line[0].isdigit()):
                    merged[-1] += line
                else:
                    merged.append(line)
            return jsonify({'ok': True, 'text': '\n'.join(merged)})
        else:
            return jsonify({'ok': False, 'error': '未识别到文字'})
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)})
    finally:
        # 识别完1小时后自动删除临时图片
        import threading
        def delayed_clean(p):
            import time, os
            time.sleep(3600)
            if os.path.exists(p):
                os.remove(p)
        threading.Thread(target=delayed_clean, args=(save_path,), daemon=True).start()

@app.route('/ocr_verify', methods=['POST'])
def ocr_verify():
    """OCR识别编号校正：在合同库中匹配最接近的正式编号（2026.8.11补：handover.html前端调用但路由缺失）"""
    if not session.get('user_id'):
        return jsonify({'ok': False}), 401
    import re as _re
    code = (request.form.get('code') or '').strip()
    if not code:
        return jsonify({'ok': False, 'error': '参数错误'}), 400
    # 规范化：去空格、统一横线、转大写
    norm = _re.sub(r'\s+', '', code).replace('—', '-').replace('–', '-').upper()
    conn = get_db()
    # 精确匹配优先
    row = conn.execute("SELECT code, seq FROM contracts WHERE code=? OR seq=? LIMIT 1", (norm, norm)).fetchone()
    if row:
        best = (row['code'] or row['seq'] or norm)
        conn.close()
        return jsonify({'ok': True, 'best': best, 'msg': '编号已确认'})
    # 模糊匹配：处理OCR漏字符/误识别（只匹配前缀长度足够的片段，避免噪音）
    if len(norm) >= 6:
        like = '%' + norm + '%'
        rows = conn.execute("SELECT code, seq FROM contracts WHERE code LIKE ? OR seq LIKE ? LIMIT 5", (like, like)).fetchall()
        conn.close()
        if rows:
            best = (rows[0]['code'] or rows[0]['seq'] or norm)
            return jsonify({'ok': True, 'best': best, 'msg': '已匹配相似编号'})
    conn.close()
    return jsonify({'ok': True, 'msg': '合同库中未找到该编号，请手动确认'})

# ---- 工单速回（安全监管 · 2026.08.21：抄朋友网页功能，按小站规范重做UI）----
@app.route('/ticket-reply')
def ticket_reply():
    if not session.get('user_id'):
        return redirect(url_for('login'))
    u = session.get('username', '')
    conn = get_db()
    row = conn.execute("SELECT display_name, dept FROM users WHERE username=?", (u,)).fetchone()
    conn.close()
    disp = (row['display_name'] if row and row['display_name'] else session.get('display_name') or u)
    # 本科施工员名单：清洗登录人科室，取本科室所有人员（2026.8.24 施工员弹窗）
    my_dept = _clean_dept(row['dept']) if row else ''
    dept_list = []
    if my_dept:
        conn = get_db()
        rows = conn.execute(
            "SELECT display_name, dept FROM users WHERE username != ? AND dept IS NOT NULL AND dept != ''",
            (u,)).fetchall()
        conn.close()
        for r in rows:
            if _clean_dept(r['dept']) == my_dept:
                dept_list.append(r['display_name'])
    return render_template('ticket_reply.html', disp=disp, night=is_night_now(),
                           my_dept=my_dept, dept_list=dept_list)

@app.route('/ticket-reply/export', methods=['POST'])
def ticket_reply_export():
    if not session.get('user_id'):
        return jsonify({'ok': False, 'error': '未登录'}), 401
    from io import BytesIO
    from docx import Document
    from docx.shared import Pt
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn
    text = (request.form.get('text') or '').strip()
    if not text:
        try:
            j = request.get_json(silent=True) or {}
            text = (j.get('text') or '').strip()
        except Exception:
            pass
    if not text:
        return jsonify({'ok': False, 'error': '无可导出内容'}), 400
    # 兼容部分客户端把换行传成字面量 \n（双反斜杠）
    if chr(92)+'n' in text and chr(10) not in text:
        text = text.replace(chr(92)+'n', chr(10))
    doc = Document()
    try:
        sec = doc.sections[0]
        from docx.shared import Cm
        sec.top_margin = Cm(1.2); sec.bottom_margin = Cm(1.0)
        sec.left_margin = Cm(2.0); sec.right_margin = Cm(2.0)
    except Exception:
        pass
    # 标题
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run('工单回复记录')
    r.bold = True; r.font.size = Pt(14)
    try:
        r._element.rPr.rFonts.set(qn('w:eastAsia'), '方正小标宋_GBK')
    except Exception:
        pass
    p.paragraph_format.space_after = Pt(6)
    # 日期行
    p2 = doc.add_paragraph()
    p2.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    r2 = p2.add_run(datetime.now().strftime('%Y年%m月%d日'))
    r2.font.size = Pt(11)
    try:
        r2._element.rPr.rFonts.set(qn('w:eastAsia'), '仿宋_GB2312')
    except Exception:
        pass
    p2.paragraph_format.space_after = Pt(10)
    # 正文：每行一段
    for line in text.split('\n'):
        p3 = doc.add_paragraph()
        # 仿宋_GB2312 三号 30磅行距 首行0
        pf = p3.paragraph_format
        try:
            pf.line_spacing = Pt(30)
            pf.space_before = Pt(0); pf.space_after = Pt(0)
            pf.first_line_indent = Pt(0)
        except Exception:
            pass
        rr = p3.add_run(line if line else ' ')
        rr.font.size = Pt(16)
        try:
            rr._element.rPr.rFonts.set(qn('w:eastAsia'), '仿宋_GB2312')
        except Exception:
            pass
    bio = BytesIO()
    doc.save(bio); bio.seek(0)
    from flask import send_file
    fn = '工单回复记录_%s.docx' % datetime.now().strftime('%Y%m%d_%H%M')
    # 兼容部分旧版 send_file 不接受 download_name
    try:
        return send_file(bio, as_attachment=True, download_name=fn, mimetype='application/vnd.openxmlformats-officedocument.wordprocessingml.document')
    except TypeError:
        return send_file(bio, as_attachment=True, attachment_filename=fn, mimetype='application/vnd.openxmlformats-officedocument.wordprocessingml.document')

@app.route('/my')
def my_page():
    if not session.get('user_id'):
        return redirect(url_for('login'))
    conn = get_db()
    user = conn.execute('SELECT username,display_name,dept FROM users WHERE username=?', (session['username'],)).fetchone()
    conn.close()
    return render_template('my.html', user=user)

@app.route('/api/pending_counts')
def pending_counts():
    if not session.get('user_id'):
        return jsonify({'total': 0})
    conn = get_db()
    total = 0
    # 用品待审核（权限走数据库，2026.8.11修复：原来硬编码列表与权限表不同步）
    if session.get('username') in perm_supply():
        c = conn.execute("SELECT COUNT(*) FROM office_supply_orders WHERE status='pending'").fetchone()[0]
        total += c
    # 合同交接待确认（2026.8.11修复：原表名 handover_records 不存在，真实表是 handover）
    if session.get('username') in ADMINS:
        c = conn.execute("SELECT COUNT(*) FROM handover WHERE status='待交接'").fetchone()[0]
        total += c
    conn.close()
    return jsonify({'total': total})
