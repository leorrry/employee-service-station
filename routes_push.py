# -*- coding: utf-8 -*-
"""push模块路由 —— 由 app.py 蓝图化拆分生成（2026.8.14），勿手工编辑头部"""
import os, sys, json, time, re, threading, sqlite3, base64
from datetime import datetime, date, timedelta
from flask import request, session, redirect, url_for, jsonify, send_from_directory, abort, render_template
from werkzeug.utils import secure_filename
from PIL import Image, ImageDraw, ImageFont
from core import VAPID_PUB, app, conn, get_db

@app.route('/sw.js')
def sw_js():
    """Service Worker（必须根路径注册才能控制全站；强制no-cache防更新不生效）"""
    resp = app.send_static_file('sw.js')
    resp.headers['Content-Type'] = 'application/javascript; charset=utf-8'
    resp.headers['Cache-Control'] = 'no-cache'
    resp.headers['Service-Worker-Allowed'] = '/'
    return resp

@app.route('/api/push/vapid_key', methods=['GET'])
def push_vapid_key():
    return jsonify({'key': VAPID_PUB})

@app.route('/api/push/subscribe', methods=['POST'])
def push_subscribe():
    """前端订阅后保存（同endpoint覆盖）"""
    data = request.get_json(silent=True) or {}
    endpoint = (data.get('endpoint') or '').strip()
    keys = data.get('keys') or {}
    p256dh = (keys.get('p256dh') or '').strip()
    auth = (keys.get('auth') or '').strip()
    if not endpoint or not p256dh or not auth:
        return jsonify({'ok': False, 'error': '参数不完整'}), 400
    conn = get_db()
    conn.execute('DELETE FROM push_subscriptions WHERE endpoint=?', (endpoint,))
    conn.execute('INSERT INTO push_subscriptions (endpoint, p256dh, auth, username) VALUES (?,?,?,?)',
                 (endpoint, p256dh, auth, session.get('username', '')))
    conn.commit()
    conn.close()
    return jsonify({'ok': True})

@app.route('/api/push/unsubscribe', methods=['POST'])
def push_unsubscribe():
    data = request.get_json(silent=True) or {}
    endpoint = (data.get('endpoint') or '').strip()
    if endpoint:
        try:
            conn = get_db()
            conn.execute('DELETE FROM push_subscriptions WHERE endpoint=?', (endpoint,))
            conn.commit()
            conn.close()
        except Exception:
            pass
    return jsonify({'ok': True})

@app.route('/api/push/diag', methods=['POST'])
def push_diag():
    """推送诊断上报（仅排查用）：记录手机端SW/订阅状态到日志文件"""
    try:
        data = request.get_json(silent=True) or {}
        line = json.dumps({'ts': datetime.now().strftime('%Y-%m-%d %H:%M:%S'), **data}, ensure_ascii=False)
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'push_diag.log'), 'a', encoding='utf-8') as f:
            f.write(line + '\n')
        return jsonify({'ok': True})
    except Exception:
        return jsonify({'ok': False})

# ==================== 大桶水申领（2026.8.4 业务方需求：每周三各科室领用大桶水）====================
# 科室归并铁律（2026.8.4业务方定）：设备部/车队/汽修班/电焊班 统称"设备部"
# 2026.8.11业务方追加：副经理/安全总监不是科室，平时综合部代领，归并到"综合部"
