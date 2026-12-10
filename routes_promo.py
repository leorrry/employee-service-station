# -*- coding: utf-8 -*-
"""promo 模块路由 —— 休闲基地·企业 AI 宣传图（2026.11.12 业务方需求）

图片放 static/promo/，缩略图放 static/promo/thumb/（同名）。
页面自动读取，新增图片不用改代码；按文件名排序，改前缀即可调顺序（01_xxx.jpg）。
没有缩略图的，退回用原图。
"""
import os
from flask import session, redirect, url_for, render_template
from core import app, login  # noqa: F401

PROMO_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static', 'promo')
THUMB_DIR = os.path.join(PROMO_DIR, 'thumb')
EXTS = ('.jpg', '.jpeg', '.png', '.webp')
V = '20261204a'


def list_promos():
    """static/promo/ 下的图片 → [{thumb, full}]（按文件名排序）"""
    if not os.path.isdir(PROMO_DIR):
        return []
    files = sorted(f for f in os.listdir(PROMO_DIR) if f.lower().endswith(EXTS))
    out = []
    for f in files:
        has_thumb = os.path.exists(os.path.join(THUMB_DIR, f))
        out.append({
            'full': '/static/promo/' + f,
            'thumb': ('/static/promo/thumb/' if has_thumb else '/static/promo/') + f,
        })
    return out


@app.route('/ai-promo')
def ai_promo():
    if not session.get('user_id'):
        return redirect(url_for('login'))
    promos = list_promos()
    return render_template('ai_promo.html', promos=promos, v=V, total=len(promos))
