# -*- coding: utf-8 -*-
"""games模块路由 —— 由 app.py 蓝图化拆分生成（2026.8.14），勿手工编辑头部"""
import os, sys, json, time, re, threading, sqlite3, base64
from datetime import datetime, date, timedelta
from flask import request, session, redirect, url_for, jsonify, send_from_directory, abort, render_template
from werkzeug.utils import secure_filename
from PIL import Image, ImageDraw, ImageFont
from core import GAME_LIST, app, conn, get_db, is_night_now, login

@app.route('/games')
def games():
    if not session.get('user_id'):
        return redirect(url_for('login'))
    username = session.get('username', '')
    conn = get_db()
    boards = {}
    for g in GAME_LIST:
        hist = [dict(r) for r in conn.execute(
            "SELECT display_name AS name, MAX(score) AS score FROM game_scores WHERE game=? GROUP BY username ORDER BY score DESC LIMIT 10", (g['key'],)).fetchall()]
        today = [dict(r) for r in conn.execute(
            "SELECT display_name AS name, MAX(score) AS score FROM game_scores WHERE game=? AND date(created_at)=date('now','localtime') GROUP BY username ORDER BY score DESC LIMIT 10", (g['key'],)).fetchall()]
        my = conn.execute("SELECT MAX(score) AS best FROM game_scores WHERE game=? AND username=?", (g['key'], username)).fetchone()
        boards[g['key']] = {'history': hist, 'today': today, 'my_best': my['best'] if my and my['best'] else 0}
    conn.close()
    return render_template('games.html', games=GAME_LIST, boards=boards, night=is_night_now())

@app.route('/games/2048')
def game_2048():
    if not session.get('user_id'):
        return redirect(url_for('login'))
    username = session.get('username', '')
    conn = get_db()
    my = conn.execute("SELECT MAX(score) AS best FROM game_scores WHERE game='2048' AND username=?", (username,)).fetchone()
    best = my['best'] if my and my['best'] else 0
    conn.close()
    return render_template('game_2048.html', night=is_night_now(), my_best=best)

@app.route('/games/match3')
def game_match3():
    if not session.get('user_id'):
        return redirect(url_for('login'))
    username = session.get('username', '')
    conn = get_db()
    my = conn.execute("SELECT MAX(score) AS best FROM game_scores WHERE game='match3' AND username=?", (username,)).fetchone()
    best = my['best'] if my and my['best'] else 0
    conn.close()
    return render_template('game_match3.html', night=is_night_now(), my_best=best)

@app.route('/games/brick')
def game_brick():
    if not session.get('user_id'):
        return redirect(url_for('login'))
    username = session.get('username', '')
    conn = get_db()
    my = conn.execute("SELECT MAX(score) AS best FROM game_scores WHERE game='brick' AND username=?", (username,)).fetchone()
    best = my['best'] if my and my['best'] else 0
    conn.close()
    return render_template('game_brick.html', night=is_night_now(), my_best=best)

@app.route('/games/snake')
def game_snake():
    if not session.get('user_id'):
        return redirect(url_for('login'))
    username = session.get('username', '')
    conn = get_db()
    my = conn.execute("SELECT MAX(score) AS best FROM game_scores WHERE game='snake' AND username=?", (username,)).fetchone()
    best = my['best'] if my and my['best'] else 0
    conn.close()
    return render_template('game_snake.html', night=is_night_now(), my_best=best)

@app.route('/games/hero')
def game_hero():
    if not session.get('user_id'):
        return redirect(url_for('login'))
    username = session.get('username', '')
    conn = get_db()
    my = conn.execute("SELECT MAX(score) AS best FROM game_scores WHERE game='hero' AND username=?", (username,)).fetchone()
    best = my['best'] if my and my['best'] else 0
    conn.close()
    return render_template('game_hero.html', night=is_night_now(), my_best=best)

@app.route('/api/games/score', methods=['POST'])
def game_score():
    if not session.get('user_id'):
        return jsonify({'ok': False, 'error': '未登录'}), 401
    username = session.get('username', '')
    try:
        data = request.get_json(silent=True) or {}
        game = str(data.get('game', '')).strip()[:20]
        score = int(data.get('score', 0))
    except Exception:
        return jsonify({'ok': False, 'error': '参数错误'}), 400
    if game not in {g['key'] for g in GAME_LIST} or score <= 0:
        return jsonify({'ok': False, 'error': '参数错误'}), 400
    conn = get_db()
    un = conn.execute("SELECT display_name FROM users WHERE username=?", (username,)).fetchone()
    dn = un['display_name'] if un else username
    conn.execute("INSERT INTO game_scores (game, username, display_name, score) VALUES (?,?,?,?)",
                 (game, username, dn, score))
    conn.commit()
    best = conn.execute("SELECT MAX(score) AS b FROM game_scores WHERE game=? AND username=?",
                        (game, username)).fetchone()['b']
    conn.close()
    return jsonify({'ok': True, 'best': best})

@app.route('/api/games/leaderboard')
def game_leaderboard():
    game = request.args.get('game', '2048')
    if game not in {g['key'] for g in GAME_LIST}:
        return jsonify({'ok': False, 'error': '未知游戏'}), 400
    conn = get_db()
    hist = [dict(r) for r in conn.execute(
        "SELECT display_name AS name, MAX(score) AS score FROM game_scores WHERE game=? GROUP BY username ORDER BY score DESC LIMIT 10", (game,)).fetchall()]
    today = [dict(r) for r in conn.execute(
        "SELECT display_name AS name, MAX(score) AS score FROM game_scores WHERE game=? AND date(created_at)=date('now','localtime') GROUP BY username ORDER BY score DESC LIMIT 10", (game,)).fetchall()]
    conn.close()
    return jsonify({'ok': True, 'history': hist, 'today': today})

