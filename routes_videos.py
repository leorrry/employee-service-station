# -*- coding: utf-8 -*-
"""videos 模块路由 —— 休闲基地·小站影像（2026.11.12 业务方需求）

视频文件放 static/video/，页面 templates/videos.html。
换视频：替换 static/video/ 下同名文件 + 改这里的 v（版本串），页面自动跟着变。
"""
from flask import session, redirect, url_for, render_template, send_from_directory
from core import app, login  # noqa: F401

VIDEOS = [
    {
        'id': 'vguardian', 'icon': 'ri-heart-3-line', 'title': '守望者 · 从麦田到工装', 'dur': '2 分 48 秒',
        'desc': '打碎一只碗的孩子，长大穿上了藏青色的工装。麦田、教室、夜路、值班室，一路走到今天。',
        'ai': 'AI 生成',
        'src': '/static/video/guardian_station.mp4', 'poster': '/static/video/guardian_station.jpg', 'v': '20261209a',
    },
    {
        'id': 'vwan3', 'icon': 'ri-sparkling-2-fill', 'title': '等它沉下去 · 一段慢镜头', 'dur': '30 秒',
        'desc': 'AI 生成，非实拍。光影里的颗粒慢慢落定，两人沿长廊走向深处，一镜到底 30 秒。',
        'ai': 'AI 生成 · Wan 3.0',
        'src': '/static/video/wan3_sedimentation.mp4', 'poster': '/static/video/wan3_sedimentation.jpg', 'v': '20261209b',
    },
    {
        'id': 'vepic', 'icon': 'ri-play-circle-line', 'title': '一段转场 · 跨越山海', 'dur': '28 秒',
        'desc': '28 秒连轴转场，从生产端到使用端，七次物理转场卡在拍点上。',
        'link': '/videos/water-epic', 'poster': '/static/video/water_epic.jpg', 'v': '20261203c',
    },
    {
        'id': 'vjourney', 'icon': 'ri-drop-fill', 'title': '一滴水的旅程 · 净厂区工艺', 'dur': '互动',
        'desc': '从生产端到使用端，八道工序一步步走，八道工序一步步走，可切全景、跟随水滴、看泥水回用。',
        'link': '/videos/water-journey', 'poster': '/static/video/water_journey.jpg', 'v': '20261203b',
    },
    {
        'id': 'vwater', 'icon': 'ri-drop-fill', 'title': '穿过一座城', 'dur': '1 分 16 秒',
        'desc': '从一条线看一座城——城市地下管线的建设与运维。',
        'src': '/static/video/intro_city.mp4', 'poster': '/static/video/intro_city.jpg', 'v': '20261209c',
    },

    {
        'id': 'v20', 'icon': 'ri-flashlight-fill', 'title': '二十秒速览', 'dur': '20 秒',
        'desc': '从开机到落板，二十秒看完这个小站到底做了些什么。',
        'src': '/static/video/station_20s.mp4', 'poster': '/static/video/station_20s.jpg', 'v': '20261209b',
    },
    {
        'id': 'vfull', 'icon': 'ri-play-circle-line', 'title': '完整版', 'dur': '35 秒',
        'desc': '一个入口，综合部那些事全在这儿——电话本、制度、表格、订餐。',
        'src': '/static/video/station_full.mp4', 'poster': '/static/video/station_full.jpg', 'v': '20261209b',
    },
    {
        'id': 'vcold', 'icon': 'ri-snowflake-line', 'title': '寒潮来了，护好家里的水', 'dur': '1 分 21 秒',
        'desc': '一镜到底，从寒潮预警讲到夜里关窗、水管解冻，冬天怎么护好家里的水。',
        'src': '/static/video/hanchao.mp4', 'poster': '/static/video/hanchao.jpg', 'v': '20261123a',
    },
    {
        'id': 'vpelican', 'icon': 'ri-airplay-fill', 'title': '海岸日落 · 鹈鹕单车漫游', 'dur': '互动',
        'desc': '纯代码画的电影级 SVG 动画，能调速度、齿比、画风，还能按车铃、颠簸路面。',
        'link': '/videos/pelican', 'poster': '/static/video/pelican.jpg', 'v': '20261203a',
    },
]


@app.route('/videos')
def videos():
    if not session.get('user_id'):
        return redirect(url_for('login'))
    return render_template('videos.html', videos=VIDEOS)


@app.route('/videos/pelican')
def videos_pelican():
    if not session.get('user_id'):
        return redirect(url_for('login'))
    return send_from_directory(app.static_folder + '/videos', 'pelican.html', max_age=0)


@app.route('/videos/water-journey')
def videos_water_journey():
    if not session.get('user_id'):
        return redirect(url_for('login'))
    return send_from_directory(app.static_folder + '/videos', 'water_journey.html', max_age=0)


@app.route('/videos/water-epic')
def videos_water_epic():
    if not session.get('user_id'):
        return redirect(url_for('login'))
    return send_from_directory(app.static_folder + '/videos', 'water_epic.html', max_age=0)


# 2026.12.09 /videos 页面不缓存：改完模板手机上还看到旧版，全是 HTML 缓存闹的。
# 只对这一个页面生效，不动全站缓存策略。
@app.after_request
def _videos_no_cache(resp):
    from flask import request as _rq
    if _rq.path == '/videos' and resp.mimetype == 'text/html':
        resp.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
        resp.headers['Pragma'] = 'no-cache'
    return resp
