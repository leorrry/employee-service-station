# -*- coding: utf-8 -*-
"""小站核心模块（2026.8.14 蓝图化拆分）：Flask实例/配置/DB/权限/登录/首页/公共API。
入口 app.py 为薄壳；功能路由见 routes_*.py。"""

import os
import json
import os, sys, time
import queue
import threading
import tempfile

# 设置中国时区
os.environ['TZ'] = 'Asia/Shanghai'
try:
    time.tzset()
except:
    pass

from flask import Flask, render_template, request, session, redirect, url_for, jsonify, send_from_directory, abort, make_response, g
from werkzeug.utils import secure_filename
from werkzeug.security import check_password_hash, generate_password_hash
from itsdangerous import URLSafeTimedSerializer
from waitress import serve
from flask_compress import Compress
import sqlite3
from datetime import datetime, date, timedelta
from PIL import ImageDraw, ImageFont

# ---- 极简 .env 加载（无需 python-dotenv，本地放一个 .env 即可）----
def _load_dotenv(path=None):
    path = path or os.path.join(os.path.dirname(os.path.abspath(__file__)), '.env')
    if not os.path.exists(path):
        return
    try:
        with open(path, encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith('#') or '=' not in line:
                    continue
                k, v = line.split('=', 1)
                k, v = k.strip(), v.strip().strip('"').strip("'")
                if k and k not in os.environ:
                    os.environ[k] = v
    except Exception:
        pass

_load_dotenv()

app = Flask(__name__)
app.secret_key = os.environ.get('STATION_SECRET_KEY', 'dev-only-change-me-before-deploy')
# 管理员名单（环境变量 STATION_ADMINS，逗号分隔；默认 admin）
ADMIN_USERS = {u.strip() for u in os.environ.get('STATION_ADMINS', 'admin').split(',') if u.strip()}

def is_admin(username=None):
    return (username or session.get('username')) in ADMIN_USERS
app.permanent_session_lifetime = timedelta(days=30)
# Gzip压缩 - 大数据页面传输更快
app.config['COMPRESS_REGISTER'] = True
app.config['COMPRESS_ALGORITHM'] = 'gzip'
app.config['COMPRESS_LEVEL'] = 6
app.config['COMPRESS_MIN_SIZE'] = 500
app.config['SEND_FILE_MAX_AGE_DEFAULT'] = 31536000  # 静态文件缓存1年

# 2026.12.9 全站请求体总上限（500MB）。
# 报表批量上传的 40MB 是「单文件」校验，那是在 body 已经读进内存/临时盘之后才查；
# 这里让 Werkzeug 在读取阶段就按 Content-Length 掐断，防止一个超大 POST 把内存吃满。
app.config['MAX_CONTENT_LENGTH'] = 500 * 1024 * 1024


@app.errorhandler(413)
def _too_large(e):
    from flask import Response
    return Response('文件太大：单次上传合计不能超过 500MB，请分批上传。',
                    status=413, mimetype='text/plain; charset=utf-8')
Compress(app)
app.config['TEMPLATES_AUTO_RELOAD'] = True
app.config['UPLOAD_FOLDER'] = os.path.join(os.path.dirname(__file__), 'uploads')

# 缓存策略：登录用户的HTML页面走5分钟私有缓存（配合点击预加载实现秒进）；
# 未登录/API/登出请求保持 no-cache。Vary:Cookie 已由Flask自动带，登出后cookie变化不会命中旧缓存。
@app.after_request
def no_cache(response):
    if response.content_type and 'text/html' in response.content_type and not response.cache_control.no_store:
        if request.path.startswith('/dish_review'):
            # 2026.9.23 菜品点评「每次进页面随机昵称」：这一页绝不能缓存，
            # 否则被 core 的 5 分钟私有缓存吃掉，第二次进来还是老名字（「每次随机」就是假的）
            response.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
            response.headers['Pragma'] = 'no-cache'
        elif request.path == '/ai-promo':
            # AI宣传页加图/调序要立刻生效：no-cache 每次校验，内容未变走 304 不重传
            response.headers['Cache-Control'] = 'private, no-cache, must-revalidate, max-age=0'
            if request.method == 'GET' and response.status_code == 200:
                import hashlib
                _etag = '"' + hashlib.md5(response.get_data()).hexdigest() + '"'
                response.headers['ETag'] = _etag
                if request.headers.get('If-None-Match') == _etag:
                    response.status_code = 304
                    response.set_data(b'')
        elif request.path == '/birthdays' or request.path == '/reports' or request.path.startswith('/reports/'):
            # 报表页改动要立刻生效：不强缓存，靠 ETag 走 304，不重复下载
            response.headers['Cache-Control'] = 'private, no-cache, must-revalidate, max-age=0'
        elif request.path == '/vacation' or request.path.startswith('/admin'):
            # 2026.12.09 业务方反馈：后台录完休假、回到假期页看到的还是旧数据，全部退出重登才对。
            # 根因=下面那条 5 分钟私有缓存。假期总览和后台管理都是「改完立刻要看结果」的页面，
            # 一律 no-cache 每次回源校验（数据没变只是多一次几十毫秒的往返，不能忍的是看到旧数据）。
            response.headers['Cache-Control'] = 'private, no-cache, must-revalidate, max-age=0'
            response.headers['Pragma'] = 'no-cache'
        elif session.get('user_id') and request.method == 'GET' and not request.path.startswith('/api/') and request.path != '/logout' and request.path != '/templates' and not request.path.startswith('/hotwork'):
            response.headers['Cache-Control'] = 'private, max-age=300'
        else:
            response.headers['Cache-Control'] = 'private, no-cache, must-revalidate, max-age=0'
            response.headers['Pragma'] = 'no-cache'
    # 临时访问日志（排查预加载缓存问题）
    import sys
    print(f"[REQ] {request.method} {request.path} -> {response.status_code}", flush=True)
    return response
os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)

DB_PATH = os.path.join(os.path.dirname(__file__), 'data.db')

def is_night_now():
    """服务端夜间判断：手动设置优先（cookie由前端setDarkMode写入、带日期，当天有效），未设置按18:00-6:00强制夜间
    用于html标签内联背景——第一帧颜色必须与用户实际看到的模式一致，否则Safari/X5在iframe内导航时先画错色再改=闪白"""
    try:
        dm = request.cookies.get('dark_mode', '')
        if ':' in dm:
            dstr, val = dm.split(':', 1)
            today = datetime.now().strftime('%Y-%m-%d')
            if dstr == today and val in ('0', '1'):
                return val == '1'
    except Exception:
        pass
    h = datetime.now().hour
    return h >= 18 or h < 6

# ---------------------------------------------------------------- 数据库连接池
# 2026.11.27 性能根治：data.db 在 ZFS 机械盘上，每次新建连接都要重新读页，
# 实测同一页面每请求 5 次建连 ≈ 900ms；连接常驻后同页 2ms（实测 450 倍）。
# 池化后 close() 只归还不断开；归还前回滚未提交事务，库文件被替换则丢弃旧连接。
_DB_POOL = queue.LifoQueue(maxsize=16)

class _PooledConn(sqlite3.Connection):
    _pool_ret = False
    _pool_ino = 0

    def close(self):
        if self._pool_ret:
            return
        try:
            if self.in_transaction:
                self.rollback()
        except Exception:
            pass
        self._pool_ret = True
        try:
            _DB_POOL.put_nowait(self)
        except Exception:
            try:
                sqlite3.Connection.close(self)
            except Exception:
                pass

def _db_new():
    conn = sqlite3.connect(DB_PATH, timeout=10, factory=_PooledConn, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    # WAL是库文件持久属性，设一次永久生效
    conn.execute('PRAGMA synchronous=NORMAL')
    # mmap内存映射：ZFS盘上普通read调用拉2344行要~1s，映射后33ms
    conn.execute('PRAGMA mmap_size=268435456')
    conn.execute('PRAGMA cache_size=-8000')
    conn.execute('PRAGMA temp_store=MEMORY')
    try:
        conn._pool_ino = os.stat(DB_PATH).st_ino
    except OSError:
        conn._pool_ino = 0
    return conn

def get_db():
    while True:
        try:
            conn = _DB_POOL.get_nowait()
        except queue.Empty:
            return _db_new()
        try:
            ino = os.stat(DB_PATH).st_ino
        except OSError:
            ino = -1
        if ino == conn._pool_ino:
            conn._pool_ret = False
            return conn
        try:
            sqlite3.Connection.close(conn)
        except Exception:
            pass

_PERM_CACHE = {}          # perm_group -> (取用时间, [username,...])
_PERM_CACHE_TTL = 300     # 权限名单缓存5分钟：名单极少变动，避免每请求反复查库
_PERM_CACHE_LOCK = threading.Lock()

def get_perm_users(perm_group):
    """从数据库读取某权限组的成员列表（2026.8.3起权限统一走数据库，不再硬编码）
    2026.8.21 性能优化：进程内缓存5分钟，省去每请求10+次连库查询"""
    now = time.time()
    with _PERM_CACHE_LOCK:
        hit = _PERM_CACHE.get(perm_group)
        if hit and now - hit[0] < _PERM_CACHE_TTL:
            return list(hit[1])
    try:
        conn = get_db()
        rows = conn.execute('SELECT username FROM permissions WHERE perm_group=?', (perm_group,)).fetchall()
        conn.close()
        users = [r['username'] for r in rows]
        with _PERM_CACHE_LOCK:
            _PERM_CACHE[perm_group] = (now, users)
        return list(users)
    except Exception:
        return []

# 权限组辅助：模块级读取一次，供各处复用（数据库变更后新请求会重新读）
def perm_contract():
    return get_perm_users('contract')
def perm_supply():
    return get_perm_users('supply')
def perm_lunch():
    return get_perm_users('lunch')
def perm_repair():
    return get_perm_users('repair')
def perm_sug_readonly():
    """建议箱只读账号（2026.9.18 业务方定）：能看大家的建议，不能发。
    名单存 permissions 表 perm_group='sug_readonly'。"""
    return get_perm_users('sug_readonly')

def perm_device_lock():
    """需要设备锁的账号（2026.9.18 业务方定）：名单存 permissions 表 perm_group='device_lock'。
    被锁账号的手机绑定后，该手机只能登录被绑定的那个账号。"""
    return get_perm_users('device_lock')


# 2026.9.18 业务方定：**全员设备锁**（除管理员外，所有账号第一次登录即绑死本机）。
# 业务方原话：「和张三李四分管领导一样，登录一次锁死账号，无法更改，只有我豁免」
# 改回 False 即退回"只有 perm_device_lock() 名单里的人受锁"的旧行为。
DEVICE_LOCK_ALL = True


def device_lock_targets():
    """受设备锁约束的账号集合；返回 None 表示"除管理员外全部"。"""
    if DEVICE_LOCK_ALL:
        return None
    return perm_device_lock()


def device_lock_public_list():
    """可以对外（/api/device_info）报的锁定名单。全员锁时不再对外报具体名单。"""
    return [] if DEVICE_LOCK_ALL else sorted(perm_device_lock())

# ---- 食堂受限账号（2026.9.18 业务方定）----
# 厂区/外协/物业/外协单位等**非本单位**单位：只开「每日菜谱」+「用餐上报」两个功能，
# 其余页面与接口一律在服务端拦回首页（不是把卡片藏起来那种假限制）。
_CANTEEN_CACHE = {'ts': 0, 'users': set()}
_CANTEEN_CACHE_TTL = 60

def canteen_only_users():
    """食堂受限账号集合（表不存在时返回空集，绝不影响主站启动）"""
    now = time.time()
    with _PERM_CACHE_LOCK:
        if _CANTEEN_CACHE['ts'] and now - _CANTEEN_CACHE['ts'] < _CANTEEN_CACHE_TTL:
            return set(_CANTEEN_CACHE['users'])
    try:
        conn = get_db()
        rows = conn.execute('SELECT username FROM canteen_users').fetchall()
        conn.close()
        users = {r['username'] for r in rows}
    except Exception:
        users = set()
    with _PERM_CACHE_LOCK:
        _CANTEEN_CACHE['users'] = users
        _CANTEEN_CACHE['ts'] = now
    return set(users)

def is_canteen_only(username=None):
    u = username or session.get('username') or ''
    return bool(u) and u in canteen_only_users()

# 受限账号可用端点：首页 / 每日菜谱 / 用餐上报（含其接口）+ 改密码/退出/登录/静态资源
CANTEEN_ALLOWED_ENDPOINTS = {
    'index', 'menu', 'meal_report',
    'meal_report_save', 'meal_member_add', 'meal_report_data', 'meal_unit_info',
    'dish_react', 'change_password', 'logout', 'login', 'static', 'favicon', 'apple_touch_icon',
    # 2026.9.21：新增「菜品点评」（打分从每日菜谱挪出、独立卡片）——受限账号照样吃职工餐，照样能评
    'dish_review', 'api_dish_review_list', 'api_dish_review_comment', 'api_dish_review_delete',
    # 2026.9.22：菜品点评「有人跟帖」角标接口 —— 受限账号首页也要看到角标，必须放行
    'api_dish_review_unread',
    'sw_js', 'auto_login', 'api_online', 'api_unread', 'push_vapid_key', 'push_subscribe', 'push_unsubscribe',
    # 2026.9.18：/my（我的）原本不在白名单 → 底部 tab 点「我的」被 302 打回首页（业务方报"不好用"）。
    # ⚠️ endpoint = 视图函数名：/my → my_page（不是 my！）。my.html 内容对受限账号都安全
    # （改密码/退出/用户名科室/推送开关），push_diag 是其推送诊断上报。
    'my_page', 'push_diag',
}

# 每周免密登录 - before_request hook（2026.8.5业务方要求：周一~周日免密，周一0点重置）
REMEMBER_TOKENS = {}  # token -> {'username': str, 'date': str}
TOKEN_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'remember_tokens.json')
_REMEMBER_LOCK = threading.RLock()

def _week_key(d=None):
    """本周免密周期标识 = 本周周一日期（周一为一周开始；周一0点进入新周期，旧token全部失效）"""
    d = d or date.today()
    return (d - timedelta(days=d.weekday())).isoformat()

def load_tokens():
    """从文件加载remember tokens，只保留本周（周一到周日）的token"""
    global REMEMBER_TOKENS
    try:
        if os.path.exists(TOKEN_FILE):
            with open(TOKEN_FILE, 'r', encoding='utf-8') as f:
                data = json.load(f)
            wk = _week_key()
            REMEMBER_TOKENS = {k: v for k, v in data.items() if v.get('date') == wk}
            if len(REMEMBER_TOKENS) != len(data):
                save_tokens()  # 清理过期token
    except Exception:
        REMEMBER_TOKENS = {}

def save_tokens():
    """保存remember tokens到文件"""
    with _REMEMBER_LOCK:
        pending = None
        try:
            with tempfile.NamedTemporaryFile(dir=os.path.dirname(TOKEN_FILE), prefix='.remember-',
                                             mode='w', encoding='utf-8', delete=False) as f:
                pending = f.name
                json.dump(REMEMBER_TOKENS, f, ensure_ascii=False)
            os.replace(pending, TOKEN_FILE)
            pending = None
        except (OSError, ValueError):
            app.logger.exception('Could not persist remembered logins')
        finally:
            if pending:
                try:
                    os.unlink(pending)
                except OSError:
                    pass


def revoke_remember_tokens(username, token=None):
    with _REMEMBER_LOCK:
        keys = [key for key, item in REMEMBER_TOKENS.items()
                if item.get('username') == username and (token is None or key == token)]
        for key in keys:
            REMEMBER_TOKENS.pop(key, None)
        if keys:
            save_tokens()

# 启动时加载已保存的token
load_tokens()

# 在线用户追踪
ONLINE_USERS = {}  # username -> timestamp
from datetime import datetime, timedelta

@app.before_request
def check_login():
    # ---- 静态敏感目录鉴权（2026.8.11 安全修复：合同PDF/交接记录/交接照片/相册原图此前可无登录直链下载）----
    _p = request.path
    # 一键救援反代放行（2026.9.20）：救援场景本身就是主系统异常，不能要求登录
    if _p == '/rescue' or _p.startswith('/rescue/'):
        return None
    # 合同PDF与缩略图：需合同权限组
    if _p.startswith('/static/contracts/') or _p.startswith('/static/thumbs/'):
        if not session.get('user_id'):
            return redirect(url_for('login'))
        if session.get('username') not in perm_contract():
            return render_template('no_access.html'), 403
        return None
    # 交接导出Excel与交接照片：仅管理员（已登录非管理员→403，未登录→跳登录）
    if _p.startswith('/static/exports/') or _p.startswith('/static/uploads/handover/'):
        if not session.get('user_id'):
            return redirect(url_for('login'))
        if session.get('username') not in ADMINS:
            return render_template('no_access.html'), 403
        return None
    # 相册原图/压缩图/水印图：需登录
    if _p.startswith('/static/album') or _p.startswith('/static/watermarks/'):
        if not session.get('user_id'):
            return redirect(url_for('login'))
        return None
    if request.endpoint in ('login', 'static', 'favicon', 'apple_touch_icon', 'auto_login', 'api_device_info', 'api_contracts_year', 'view_pdf', 'menu', 'api_online', 'api_unread', 'preview_pdf', 'office_supply_pending_count', 'office_supply_submit', 'sw_js', 'push_vapid_key', 'push_subscribe', 'push_unsubscribe'):
        # 即使不需要登录的页面，也记录在线状态（已登录用户）
        if session.get('username'):
            ONLINE_USERS[session['username']] = datetime.now()
        return None
    # 检查是否已登录且当天已认证
    if not session.get('user_id'):
        return redirect(url_for('login'))
    if session.get('login_date') != _week_key():
        session.clear()
        return redirect(url_for('login'))
    auth_db = get_db()
    try:
        active = auth_db.execute('SELECT auth_version FROM users WHERE id=? AND username=?',
                                 (session['user_id'], session.get('username'))).fetchone()
    finally:
        auth_db.close()
    if not active or active['auth_version'] != session.get('auth_version', 0):
        session.clear()
        if _p.startswith('/api/'):
            return jsonify(ok=False, error='登录已失效，请重新登录'), 401
        return redirect(url_for('login'))
    # 记录在线
    if session.get('username'):
        ONLINE_USERS[session['username']] = datetime.now()
    # 食堂受限账号（2026.9.18业务方定）：只放行「每日菜谱+用餐上报」，其余路径一律回首页
    if is_canteen_only(session.get('username')):
        if (request.endpoint or '') not in CANTEEN_ALLOWED_ENDPOINTS and not request.path.startswith('/static/'):
            return redirect(url_for('index'))

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# ==================== Web Push 消息推送（2026.8.4 业务方要求）====================
# 职工提交订饭/报修/匿名建议/用品申领/交接班 → 推送给已订阅者（业务方iPhone桌面版PWA）
# 技术说明：Web Push标准(RFC8291 aes128gcm加密+VAPID签名)，宿主机已有cryptography+requests无需装包。
# 安卓Chrome的FCM推送服务被墙收不到，仅iOS Safari添加到主屏幕的PWA(16.4+)可用。
VAPID_SUB = os.environ.get('VAPID_SUB', 'mailto:admin@example.com')
VAPID_PUB = os.environ.get('VAPID_PUB', '')
VAPID_PRIV = os.environ.get('VAPID_PRIV', '')

def _b64url_encode(b):
    import base64
    return base64.urlsafe_b64encode(b).rstrip(b'=').decode()

def _b64url_decode(s):
    import base64
    pad = '=' * (-len(s) % 4)
    return base64.urlsafe_b64decode(s + pad)

def _vapid_jwt(endpoint):
    """生成VAPID JWT（ES256签名），aud取推送服务origin（苹果/FCM动态适配）"""
    import time
    from urllib.parse import urlparse
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.serialization import load_der_private_key
    priv = load_der_private_key(_b64url_decode(VAPID_PRIV), password=None)
    aud = urlparse(endpoint)
    aud = f'{aud.scheme}://{aud.netloc}'
    header = _b64url_encode(b'{"typ":"JWT","alg":"ES256"}')
    payload = _b64url_encode(json.dumps({'aud': aud, 'exp': int(time.time()) + 12 * 3600, 'sub': VAPID_SUB}, separators=(',', ':')).encode())
    sig = priv.sign((header + '.' + payload).encode(), ec.ECDSA(hashes.SHA256()))
    return header + '.' + payload + '.' + _b64url_encode(sig)

def _webpush_encrypt(sub, raw):
    """RFC 8291/8188 aes128gcm 加密推送payload（与http_ece标准实现逐字节一致）
    2026.8.4最终修复（实证：pywebpush发的iPhone能收到，逐项对照http_ece源码定位）：
    ① auth_info必须带\\x00结尾："WebPush: info\\x00"（此前缺\\x00导致iPhone解不开密）
    ② CEK/NONCE派生用HKDF(salt=salt)，不能用HKDFExpand
    ③ 明文末尾必须加记录分隔符0x02
    """
    import os
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    ua_public = _b64url_decode(sub['p256dh'])
    ua_auth = _b64url_decode(sub['auth'])
    ecdh_priv = ec.generate_private_key(ec.SECP256R1())
    ua_pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_public)
    shared = ecdh_priv.exchange(ec.ECDH(), ua_pub)
    as_public = ecdh_priv.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    # PRK = Extract(salt=auth_secret, IKM=ecdh) + Expand("WebPush: info\\x00"||ua_pub||as_pub, 32)
    prk = HKDF(algorithm=hashes.SHA256(), length=32, salt=ua_auth, info=b'WebPush: info\x00' + ua_public + as_public).derive(shared)
    salt = os.urandom(16)
    # CEK/NONCE = Extract(salt=消息salt, IKM=PRK) + Expand("Content-Encoding: xxx\\x00", L)
    cek = HKDF(algorithm=hashes.SHA256(), length=16, salt=salt, info=b'Content-Encoding: aes128gcm\x00').derive(prk)
    nonce = HKDF(algorithm=hashes.SHA256(), length=12, salt=salt, info=b'Content-Encoding: nonce\x00').derive(prk)
    plain = raw + b'\x02'  # 最后记录分隔符（RFC 8188）
    header = salt + (4096).to_bytes(4, 'big') + bytes([len(as_public)]) + as_public
    ct = AESGCM(cek).encrypt(nonce, plain, None)
    return header + ct

def _send_webpush(sub, title, body, url, tag):
    """发送一条推送，返回HTTP状态码；订阅失效(404/410)自动删除"""
    import requests as _req
    endpoint = sub['endpoint']
    raw = json.dumps({'title': title, 'body': body, 'url': url, 'tag': tag}, ensure_ascii=False).encode('utf-8')
    token = _vapid_jwt(endpoint)
    headers = {
        'Authorization': 'vapid t=%s, k=%s' % (token, VAPID_PUB),
        'TTL': '60',
        'Content-Encoding': 'aes128gcm',
        'Content-Type': 'application/octet-stream',
    }
    try:
        r = _req.post(endpoint, data=_webpush_encrypt(sub, raw), headers=headers, timeout=10)
        if r.status_code in (404, 410):
            # 订阅已失效（用户删了PWA/拒绝通知），自动清理
            try:
                conn = get_db()
                conn.execute('DELETE FROM push_subscriptions WHERE endpoint=?', (endpoint,))
                conn.commit()
                conn.close()
            except Exception:
                pass
        return r.status_code
    except Exception:
        return 0

def push_notify(kind, title, body, url):
    """向所有订阅者异步推送（线程发送，不阻塞业务请求）"""
    try:
        conn = get_db()
        subs = conn.execute('SELECT endpoint, p256dh, auth FROM push_subscriptions').fetchall()
        conn.close()
        if not subs:
            return
        def _worker():
            for s in subs:
                _send_webpush(dict(s), title, body, url, kind)
        threading.Thread(target=_worker, daemon=True).start()
    except Exception:
        pass

def push_notify_to(username, kind, title, body, url):
    """定向推送给指定用户（按订阅表username；2026.8.4订饭确认回执用）"""
    try:
        conn = get_db()
        subs = conn.execute("SELECT endpoint, p256dh, auth FROM push_subscriptions WHERE username=?", (username,)).fetchall()
        conn.close()
        if not subs:
            return
        def _worker():
            for s in subs:
                _send_webpush(dict(s), title, body, url, kind)
        threading.Thread(target=_worker, daemon=True).start()
    except Exception:
        pass

# ---- 推送相关路由 ----
DEPT_MERGE = {'设备部': '设备部', '车队': '设备部', '汽修班': '设备部', '电焊班': '设备部',
                    '副经理': '综合部', '安全总监': '综合部',
                    '公司副总经理': '综合部', '公司副总': '综合部', '副总经理': '综合部'}
# 大桶水科室展示固定顺序（2026.8.11业务方定）：汇总表/未领名单/导出Excel统一按此排；不在列表的排最后
DEPT_ORDER = ['运维一队', '运维二队', '运维三队', '运维四队', '运维五队', '运维六队',
                    '综合部', '财务部', '安全部', '仓储部', '计划部', '维修部', '设备部']
DEPT_RANK = {d: i for i, d in enumerate(DEPT_ORDER)}

def _water_dept(d):
    """科室归并：设备部系4个班统一为设备部"""
    return DEPT_MERGE.get(d, d)

def this_week_wed():
    """当前周周期基准日=本周三（2026.8.4修正：周四凌晨归档切换下周三）：
    周一~周三→本周三（周二报数报本周三）；周四~周日→下周三（新周期已开始）"""
    today = date.today()
    delta = (2 - today.weekday()) % 7
    return today + timedelta(days=delta)

def current_water_week():
    """当前活动周期：从本周三起跳过已归档周（归档后自动进下一周；2026.8.4业务方：归档=结束本周开始新周期）"""
    wd = this_week_wed()
    try:
        conn = get_db()
        for _ in range(5):
            r = conn.execute("SELECT COALESCE(MAX(archived),0) FROM water_orders WHERE water_date=?", (wd.isoformat(),)).fetchone()
            if not (r and r[0]):
                break
            wd = wd + timedelta(days=7)
        conn.close()
    except Exception:
        pass
    return wd

def _water_period_range(period, ref_date=None):
    """返回周期日期范围(start, end, label)：week本周三(可指定ref_date看历史周) / quarter季度(可指定季度内任意日期选第几季) / half半年 / year全年
    2026.8.12业务方需求：季度/半年/全年标签带日期范围，且季度/半年可切换查看"""
    today = date.today()
    if period == 'week':
        if ref_date:
            wd = ref_date
        else:
            wd = this_week_wed()
        return wd, wd, f'本周（{wd.month}月{wd.day}日 周三）' if not ref_date else f'{wd.month}月{wd.day}日 周三'
    if period == 'quarter':
        base = ref_date or today
        q = (base.month - 1) // 3
        start = date(base.year, q * 3 + 1, 1)
        end = date(base.year, q * 3 + 4, 1) - timedelta(days=1) if q < 3 else date(base.year, 12, 31)
        return start, end, f'{base.year}年第{q + 1}季度（{start.month}月-{end.month}月）'
    if period == 'half':
        base = ref_date or today
        if base.month <= 6:
            return date(base.year, 1, 1), date(base.year, 6, 30), f'{base.year}年上半年（1-6月）'
        return date(base.year, 7, 1), date(base.year, 12, 31), f'{base.year}年下半年（7-12月）'
    return date(today.year, 1, 1), date(today.year, 12, 31), f'{today.year}年（1-12月）'

@app.route('/favicon.ico')
def favicon():
    return send_from_directory(BASE_DIR, 'favicon.ico', mimetype='image/vnd.microsoft.icon')

@app.route('/apple-touch-icon.png')
@app.route('/apple-touch-icon-precomposed.png')
def apple_touch_icon():
    return send_from_directory(BASE_DIR, 'apple-touch-icon.png', mimetype='image/png')

def init_db():
    conn = get_db()
    c = conn.cursor()
    # 电话本
    c.execute('''CREATE TABLE IF NOT EXISTS phonebook (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        dept TEXT, name TEXT, phone TEXT
    )''')
    # 学习笔记
    c.execute('''CREATE TABLE IF NOT EXISTS study_notes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT, month TEXT, content TEXT, file_path TEXT, file_type TEXT, created_at TEXT
    )''')
    # 表格样表
    c.execute('''CREATE TABLE IF NOT EXISTS form_templates (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT, description TEXT, file_path TEXT, created_at TEXT
    )''')
    # 物料表
    c.execute('''CREATE TABLE IF NOT EXISTS materials (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        code TEXT, name TEXT, category TEXT, spec TEXT, unit TEXT
    )''')
    # 建议箱（like_count = 点赞数；2026.9.20 起改为纯匿名计数：只存一个数字，不记是谁赞的）
    c.execute('''CREATE TABLE IF NOT EXISTS suggestions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        content TEXT NOT NULL,
        created_at TEXT NOT NULL,
        is_deleted INTEGER DEFAULT 0,
        like_count INTEGER DEFAULT 0
    )''')
    # ⚠️ 2026.9.20 业务方定：点赞取消「一人一票」，可以反复点、只记数 ——
    #    所以不再建 suggestion_likes 表（旧表存过 user_id，已由迁移脚本删除）。
    #    别再加回任何记录「谁赞的 / 什么时候赞的 / 从哪台设备赞的」的字段或表：
    #    点赞的全部内容就是 suggestions.like_count 这个整数。
    # 办公用品申领
    c.execute('''CREATE TABLE IF NOT EXISTS office_supply_orders (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT NOT NULL,
        display_name TEXT NOT NULL,
        dept TEXT NOT NULL,
        items_text TEXT NOT NULL,
        photo_path TEXT,
        remark TEXT,
        status TEXT DEFAULT 'pending',
        created_at TEXT NOT NULL
    )''')
    # 办公用品申领明细
    c.execute('''CREATE TABLE IF NOT EXISTS supply_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        order_id INTEGER NOT NULL,
        item_name TEXT NOT NULL,
        quantity REAL DEFAULT 1,
        unit TEXT DEFAULT ''
    )''')
    
    # 午餐订饭（当天每用户一条，重复提交更新人数）
    c.execute('''CREATE TABLE IF NOT EXISTS lunch_orders (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT NOT NULL,
        dept TEXT,
        people_count INTEGER NOT NULL DEFAULT 1,
        remark TEXT DEFAULT '',
        confirmed INTEGER DEFAULT 0,
        confirmed_at TEXT,
        created_at TEXT DEFAULT (datetime('now','localtime'))
    )''')
    # 备注字段（老库升级补列，已存在则忽略）
    try:
        _cols = [r[1] for r in c.execute("PRAGMA table_info(lunch_orders)").fetchall()]
        if 'remark' not in _cols:
            c.execute("ALTER TABLE lunch_orders ADD COLUMN remark TEXT DEFAULT ''")
            print('[init] lunch_orders 已补 remark 列')
        if 'confirmed' not in _cols:
            c.execute("ALTER TABLE lunch_orders ADD COLUMN confirmed INTEGER DEFAULT 0")
            c.execute("ALTER TABLE lunch_orders ADD COLUMN confirmed_at TEXT")
            print('[init] lunch_orders 已补 confirmed 列')
    except Exception:
        pass
    
    # 报修平台
    c.execute('''CREATE TABLE IF NOT EXISTS repairs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT NOT NULL,
        display_name TEXT,
        dept TEXT,
        repair_type TEXT NOT NULL,
        description TEXT NOT NULL,
        photo_path TEXT,
        status TEXT DEFAULT 'pending',
        created_at TEXT DEFAULT (datetime('now','localtime')),
        handled_at TEXT
    )''')
    
    # 职工娱乐-游戏成绩（2026.8.9新增）：game + username 保存历史最高分，排行榜显示姓名
    c.execute('''CREATE TABLE IF NOT EXISTS game_scores (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        game TEXT NOT NULL,
        username TEXT NOT NULL,
        display_name TEXT,
        score INTEGER NOT NULL,
        created_at TEXT DEFAULT (datetime('now','localtime'))
    )''')
    c.execute('CREATE INDEX IF NOT EXISTS idx_game_scores ON game_scores(game, score DESC)')

    # ---- 缺失表补齐（2026.8.11修复：以下表原为历史遗留创建，init_db没建过，data.db丢失重建会崩）----
    c.execute('''CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE,
        password_hash TEXT,
        display_name TEXT,
        dept TEXT,
        birthday TEXT
    )''')
    # 年假信息（2026.8.13 业务方Excel导入：总天数/已休详情/剩余天数/生日假状态）
    c.execute('''CREATE TABLE IF NOT EXISTS leave_info (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT,
        display_name TEXT,
        dept TEXT,
        total_days REAL,
        used_detail TEXT,
        remain_days REAL,
        birthday_leave TEXT
    )''')
    c.execute('''CREATE TABLE IF NOT EXISTS contracts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        seq TEXT, category TEXT, name TEXT, sign_date TEXT, content TEXT,
        procurement TEXT, budget TEXT, price TEXT, party TEXT, dept TEXT,
        type TEXT, remark TEXT, code TEXT DEFAULT '', source TEXT DEFAULT '', created_at TEXT DEFAULT "", has_pdf INTEGER DEFAULT 0
    )''')
    c.execute('''CREATE TABLE IF NOT EXISTS weekly_menu (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        week_start TEXT, day_index INTEGER,
        main_dish1 TEXT, side_dish1 TEXT, side_dish2 TEXT, side_dish3 TEXT,
        staple TEXT, soup TEXT, fruit TEXT, created_at TEXT, main_dish2 TEXT
    )''')
    c.execute('''CREATE TABLE IF NOT EXISTS group_contacts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT, dept TEXT, position TEXT, office_phone TEXT, mobile TEXT
    )''')
    c.execute('''CREATE TABLE IF NOT EXISTS handover (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        person TEXT, dept TEXT, contract_name TEXT, photo_path TEXT,
        status TEXT DEFAULT '待交接', note TEXT, created_at TEXT, done_at TEXT
    )''')
    c.execute('''CREATE TABLE IF NOT EXISTS changelog (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        date TEXT NOT NULL,
        content TEXT NOT NULL,
        created_at TEXT
    )''')
    c.execute('''CREATE TABLE IF NOT EXISTS birthday_flowers (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        target_username TEXT NOT NULL,
        sender_username TEXT NOT NULL,
        created_at TEXT DEFAULT (datetime('now', 'localtime'))
    )''')
    c.execute('''CREATE TABLE IF NOT EXISTS birthday_reminder_seen (
        user_id INTEGER PRIMARY KEY,
        seen_on TEXT NOT NULL
    )''')
    # 遗留后勤物料表（无代码引用但历史库存在，重建时保持结构一致）
    c.execute('''CREATE TABLE IF NOT EXISTS req_warehouses (
        id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, location TEXT
    )''')
    c.execute('''CREATE TABLE IF NOT EXISTS req_materials (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL, unit TEXT DEFAULT '个', category TEXT, warehouse_id INTEGER,
        order_threshold REAL DEFAULT 0, is_order_only INTEGER DEFAULT 0, created_at TEXT
    )''')
    c.execute('''CREATE TABLE IF NOT EXISTS req_orders (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        req_number TEXT, applicant TEXT, project TEXT, status TEXT DEFAULT '待审核',
        created_at TEXT, created_by TEXT, has_read INTEGER DEFAULT 0
    )''')
    c.execute('''CREATE TABLE IF NOT EXISTS req_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        order_id INTEGER, material_name TEXT, quantity REAL, unit TEXT,
        source TEXT DEFAULT 'manual', item_type TEXT, warehouse_name TEXT, note TEXT
    )''')

    # 权限管理表（2026.8.3新增）：perm_group + username
    # perm_group 取值: contract(合同查询/通讯录) / supply(用品审核) / lunch(订饭管理) / repair(报修管理)
    c.execute('''CREATE TABLE IF NOT EXISTS permissions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        perm_group TEXT NOT NULL,
        username TEXT NOT NULL,
        UNIQUE(perm_group, username)
    )''')

    # 设备绑定表（2026.9.18新增·设备锁）：一台手机只能登被绑定的那个账号
    # device_id 唯一 → 一台设备只对应一个账号；username 不唯一 → 一个账号可绑多台设备
    # （换手机/清微信缓存后自己重登一次即可重新绑上，不用管理员出手）
    c.execute('''CREATE TABLE IF NOT EXISTS device_bindings (
        device_id TEXT PRIMARY KEY,
        username TEXT NOT NULL,
        bound_at TEXT DEFAULT (datetime('now','localtime')),
        last_seen TEXT
    )''')

    # 食堂受限账号表（2026.9.18新增）：厂区/外协/物业/外协单位等只开「每日菜谱+用餐上报」的账号
    c.execute('''CREATE TABLE IF NOT EXISTS canteen_users (
        username TEXT PRIMARY KEY,
        created_at TEXT DEFAULT (datetime('now','localtime'))
    )''')
    
    # 消息推送订阅表（2026.8.4新增：订饭/报修/建议/申领/交接班 → 业务方iPhone桌面版推送）
    c.execute('''CREATE TABLE IF NOT EXISTS push_subscriptions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        endpoint TEXT NOT NULL,
        p256dh TEXT NOT NULL,
        auth TEXT NOT NULL,
        username TEXT DEFAULT '',
        created_at TEXT DEFAULT (datetime('now','localtime'))
    )''')
    
    # 大桶水申领表（2026.8.4新增：每周三各科室领用；每用户每周一条，重复提交更新数量）
    c.execute('''CREATE TABLE IF NOT EXISTS water_orders (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT NOT NULL,
        display_name TEXT NOT NULL,
        dept TEXT NOT NULL,
        qty INTEGER NOT NULL DEFAULT 1,
        water_date TEXT NOT NULL,
        picker TEXT DEFAULT '',
        archived INTEGER DEFAULT 0,
        created_at TEXT DEFAULT (datetime('now','localtime'))
    )''')
    # 归档字段兼容老表（2026.8.4：业务方手动归档本周）
    try:
        _wcols = [r[1] for r in c.execute("PRAGMA table_info(water_orders)").fetchall()]
        if 'archived' not in _wcols:
            c.execute("ALTER TABLE water_orders ADD COLUMN archived INTEGER DEFAULT 0")
            print('[init] water_orders 已补 archived 列')
    except Exception:
        pass
    # 定时订大桶水（2026.8.25业务方需求：职工选是否定时订水、定数量，每周二早8点自动订当周水）
    c.execute('''CREATE TABLE IF NOT EXISTS water_auto (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT NOT NULL UNIQUE,
        display_name TEXT DEFAULT '',
        dept TEXT DEFAULT '',
        qty INTEGER NOT NULL DEFAULT 1,
        enabled INTEGER NOT NULL DEFAULT 0,
        last_auto TEXT DEFAULT '',
        created_at TEXT DEFAULT (datetime('now','localtime')),
        updated_at TEXT DEFAULT (datetime('now','localtime'))
    )''')
    c.execute('''CREATE TABLE IF NOT EXISTS water_cancellations (
        username TEXT NOT NULL,
        water_date TEXT NOT NULL,
        PRIMARY KEY (username, water_date)
    )''')
    c.execute('''CREATE TABLE IF NOT EXISTS weather_alerts (
        alertid TEXT PRIMARY KEY,
        title TEXT,
        issuetime TEXT,
        url TEXT,
        created_at TEXT DEFAULT (datetime('now', 'localtime'))
    )''')
    try:
        _wacols = [r[1] for r in c.execute("PRAGMA table_info(water_auto)").fetchall()]
        if 'last_auto' not in _wacols:
            c.execute("ALTER TABLE water_auto ADD COLUMN last_auto TEXT DEFAULT ''")
    except Exception:
        pass
    
    # 菜品喜好投票（2026.8.12 业务方需求：菜谱每道菜后❤喜欢/👎讨厌，按月/季/年导出）
    c.execute('''CREATE TABLE IF NOT EXISTS dish_reactions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        menu_id INTEGER NOT NULL,
        dish_field TEXT NOT NULL,
        dish_name TEXT NOT NULL,
        username TEXT NOT NULL,
        reaction TEXT NOT NULL,
        created_at TEXT DEFAULT (datetime('now','localtime')),
        UNIQUE(menu_id, dish_field, dish_name, username)
    )''')
    
    # 初始化默认权限（若表为空则从原代码默认值导入）
    _cnt = c.execute('SELECT COUNT(*) FROM permissions').fetchone()[0]
    if _cnt == 0:
        _defaults = {
            'contract': ['admin', 'user1', 'user2', 'user3'],
            'supply': ['admin', 'user4', 'user5'],
            'lunch': ['admin', 'user4', 'zhangsan'],
            'repair': ['admin', 'user4', 'user5'],
            # 建议箱只读（能看不能发）：2026.9.18 业务方指定
            'sug_readonly': ['user4', 'user4', 'user5'],
            # 设备锁（手机绑定账号后只能登这个号）：2026.9.18 业务方指定
            'device_lock': ['user4', 'user4', 'user5'],
        }
        for _g, _users in _defaults.items():
            for _u in _users:
                c.execute('INSERT OR IGNORE INTO permissions (perm_group, username) VALUES (?,?)', (_g, _u))
    
    # 常用查询索引
    for idx_sql in [
        'CREATE INDEX IF NOT EXISTS idx_phonebook_dept ON phonebook(dept)',
        'CREATE INDEX IF NOT EXISTS idx_phonebook_name ON phonebook(name)',
        'CREATE INDEX IF NOT EXISTS idx_materials_code ON materials(code)',
        'CREATE INDEX IF NOT EXISTS idx_materials_name ON materials(name)',
        'CREATE INDEX IF NOT EXISTS idx_suggestions_status ON suggestions(is_deleted, created_at)',
        'CREATE INDEX IF NOT EXISTS idx_orders_status ON office_supply_orders(status)',
        'CREATE INDEX IF NOT EXISTS idx_orders_username ON office_supply_orders(username)',
        'CREATE INDEX IF NOT EXISTS idx_supply_orderid ON supply_items(order_id)',
        'CREATE INDEX IF NOT EXISTS idx_contracts_seq ON contracts(seq)',
        'CREATE INDEX IF NOT EXISTS idx_contracts_dept ON contracts(dept)',
        'CREATE INDEX IF NOT EXISTS idx_handover_status ON handover(status)',
        'CREATE INDEX IF NOT EXISTS idx_group_dept ON group_contacts(dept)',
        'CREATE INDEX IF NOT EXISTS idx_notes_month ON study_notes(month)',
        'CREATE INDEX IF NOT EXISTS idx_dish_reactions_menu ON dish_reactions(menu_id, dish_field, dish_name)',
    ]:
        try:
            c.execute(idx_sql)
        except Exception:
            pass
    
    conn.commit()
    conn.close()

# 初始化数据库 & 导入电话本
init_db()

# 确保张三（厨师）账号存在：zhangsan / 密码123456 / 科室食堂
try:
    _conn = get_db()
    _u = _conn.execute("SELECT id FROM users WHERE username='zhangsan'").fetchone()
    if not _u:
        _conn.execute("INSERT INTO users (username, password_hash, display_name, dept) VALUES (?, ?, ?, ?)",
                      ('zhangsan', generate_password_hash('123456'), '张三', '食堂'))
        _conn.commit()
        print('[init] 已创建张三账号')
    _conn.close()
except Exception as _e:
    print('[init] 张三账号检查跳过:', _e)

# 检查电话本是否已有数据
conn = get_db()
count = conn.execute('SELECT COUNT(*) FROM phonebook').fetchone()[0]
if count == 0:
    phone_path = r'D:\knowledge-base\05-工作流程\电话表.json'
    if os.path.exists(phone_path):
        with open(phone_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        for item in data:
            conn.execute('INSERT INTO phonebook (dept, name, phone) VALUES (?, ?, ?)',
                         (item.get('部门',''), item.get('姓名',''), item.get('电话','')))
        conn.commit()
        print(f"已导入电话本{len(data)}条")
conn.close()

# ---- 路由 ----

@app.route('/')
def index():
    return _render_index('index.html')

@app.route('/preview')
def preview():
    """v3 合并版预览（测试验收用，渲染 index_v3_merged.html，主站 / 不受影响）"""
    return _render_index('index.html')

def birthday_reminder_seen(conn, day):
    return conn.execute(
        'SELECT 1 FROM birthday_reminder_seen WHERE user_id=? AND seen_on=?',
        (session.get('user_id'), day),
    ).fetchone() is not None


def _render_index(template_name):
    if not session.get('user_id'):
        return redirect(url_for('login'))
    conn = get_db()
    # 合并查询减少数据库连接
    cur = conn.execute('''SELECT 
        (SELECT COUNT(*) FROM phonebook),
        (SELECT COUNT(*) FROM study_notes),
        (SELECT COUNT(*) FROM form_templates),
        (SELECT COUNT(*) FROM materials),
        (SELECT COUNT(*) FROM group_contacts),
        (SELECT COUNT(*) FROM contracts),
        (SELECT COUNT(*) FROM suggestions WHERE is_deleted=0)
    ''').fetchone()
    # 判断新建议：按天统计（每天0点自然重置，展示当天新增）
    from datetime import date
    today_str = date.today().strftime('%Y-%m-%d')
    sug_unread = conn.execute("SELECT COUNT(*) FROM suggestions WHERE is_deleted=0 AND created_at LIKE ?", (today_str + '%',)).fetchone()[0]
    wd_cn = ['周一', '周二', '周三', '周四', '周五', '周六', '周日'][date.today().weekday()]
    ho_pending = conn.execute("SELECT COUNT(*) FROM handover WHERE status='待交接'").fetchone()[0]
    latest_update = conn.execute("SELECT date, content FROM changelog ORDER BY date DESC, id DESC LIMIT 1").fetchone()
    latest_alert = get_latest_alert(conn)
    supply_pending = conn.execute("SELECT COUNT(*) FROM office_supply_orders WHERE status='pending'").fetchone()[0]
    # 今日寿星 + 本月寿星数
    mmdd = date.today().strftime('%m-%d')
    mm = date.today().strftime('%m')
    today_bdays = conn.execute("SELECT display_name, dept, birthday FROM users WHERE birthday IS NOT NULL AND birthday != '' AND substr(birthday, 6) = ? ORDER BY display_name", (mmdd,)).fetchall()
    birthday_date = today_str
    birthday_unread = len(today_bdays) if today_bdays and not birthday_reminder_seen(conn, birthday_date) else 0
    month_bdays = conn.execute("SELECT COUNT(*) FROM users WHERE birthday IS NOT NULL AND birthday != '' AND substr(birthday, 6, 2) = ?", (mm,)).fetchone()[0]
    # 2026.11.02：主连接不再提前关闭，后面角标查询全部复用它（原来首页要连6次库，每次40-100ms）
    # 相册照片计数
    album_total = 0
    album_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static', 'album')
    if os.path.exists(album_dir):
        for f in os.listdir(album_dir):
            fpath = os.path.join(album_dir, f)
            if os.path.isdir(fpath) and f != 'thumbs':
                album_total += len([x for x in os.listdir(fpath) if x.lower().endswith(('.jpg', '.jpeg', '.png', '.gif', '.webp'))])
    CONTRACT_USERS = perm_contract()
    SUPPLY_USERS = perm_supply()
    LUNCH_ADMINS = perm_lunch()
    can_view_ct = session.get('username') in CONTRACT_USERS
    can_view_supply = session.get('username') in SUPPLY_USERS
    # 午餐订饭：管理员显示今日订饭人数角标（conn已关闭，用独立连接）
    is_lunch_admin = session.get('username') in perm_lunch()
    lunch_count = 0
    lunch_unconfirmed = 0
    if is_lunch_admin:
        try:
            _c2 = conn
            lunch_count = _c2.execute("SELECT COALESCE(SUM(people_count),0) FROM lunch_orders WHERE date(created_at)=?", (today_str,)).fetchone()[0]
            lunch_unconfirmed = _c2.execute("SELECT COALESCE(SUM(people_count),0) FROM lunch_orders WHERE date(created_at)=? AND confirmed=0", (today_str,)).fetchone()[0]
        except Exception:
            pass
    # 报修：管理员显示待处理角标
    is_repair_admin = session.get('username') in perm_repair()
    repair_pending = 0
    if is_repair_admin:
        try:
            _c3 = conn
            repair_pending = _c3.execute("SELECT COUNT(*) FROM repairs WHERE status='pending'").fetchone()[0]
        except Exception:
            pass
    # 动火作业票：待审批角标（安监/分管领导可见，2026.8.20）
    hotwork_pending = 0
    _u_hw = session.get('username','')
    try:
        _c4 = conn
        if _u_hw in ['user7', 'user8'] + list(ADMINS):
            hotwork_pending += _c4.execute("SELECT COUNT(*) FROM hotwork_tickets WHERE status='pending'").fetchone()[0]
        if _u_hw in list(get_perm_users('leader_theme')) + list(ADMINS):
            hotwork_pending += _c4.execute("SELECT COUNT(*) FROM hotwork_tickets WHERE status='safety_passed'").fetchone()[0]
        pass
    except Exception:
        pass
    # 菜品点评角标：别人跟帖了我发的便签、还没看过几条（2026.9.22 业务方需求）
    dish_unread = 0
    try:
        import routes_dish as _rd_dish
        _c5 = conn
        dish_unread = _rd_dish._unread_count(_c5, session.get('username', ''))
        pass
    except Exception:
        dish_unread = 0
    show_guide = not session.get('guide_shown', False)
    if show_guide:
        session['guide_shown'] = True
    try:
        conn.close()
    except Exception:
        pass
    return render_template(template_name,
        canteen_only=is_canteen_only(),
        show_guide=show_guide, 
        phone_count=cur[0],
        note_count=cur[1],
        form_count=cur[2], mat_count=cur[3],
        gc_count=cur[4], ct_count=cur[5],
        can_view_ct=can_view_ct,
        can_view_supply=can_view_supply,
        weekday_cn=wd_cn,
        ho_pending=ho_pending,
        supply_pending=supply_pending,
        sug_count=sug_unread,
        sug_total=cur[6],
        album_total=album_total,
        latest_update=latest_update,
        latest_alert=latest_alert,
        today_bdays=today_bdays,
        birthday_date=birthday_date,
        birthday_unread=birthday_unread,
        month_bdays=month_bdays,
        dish_unread=dish_unread,
        is_lunch_admin=is_lunch_admin,
        lunch_count=lunch_count,
        lunch_unconfirmed=lunch_unconfirmed,
        is_repair_admin=is_repair_admin,
        repair_pending=repair_pending,
        hotwork_pending=hotwork_pending,
        local_weather=_local_weather_summary())

def _local_weather_summary():
    """首页天气卡数据：读内存缓存（示例市第一条），缓存里没有就返回 None（首页绝不阻塞拉外网API）。
    返回 {weather,temp,wind,icon} 或 None。"""
    try:
        import time as _t
        cache = globals().get('_weather_cache')
        if not cache or not cache.get('data'):
            return None
        # 缓存过期时间校验：>30分钟视为旧，但仍可显示（不阻塞首页）
        cities = cache['data']
        if not cities or not cities[0].get('weather'):
            return None
        c = cities[0]
        return {'weather': c.get('weather',''), 'temp': c.get('temp','--'),
                'wind': c.get('wind',''), 'icon': c.get('icon','ri-sun-cloudy-fill')}
    except Exception:
        return None

def cleanup_old_flowers():
    """月度清零：删除上月及更早的送花记录（下月1号首次访问/送花时自动执行，只保留本月数据）"""
    try:
        conn = get_db()
        conn.execute("DELETE FROM birthday_flowers WHERE strftime('%Y-%m', created_at) < strftime('%Y-%m', 'now', 'localtime')")
        conn.commit()
        conn.close()
    except Exception:
        pass

def _clean_dept(d):
    """清洗科室名：去掉混入的电话/人数等杂质（如'运维六队11人0000000' → '运维六队'）"""
    if not d:
        return ''
    s = str(d).strip().split('\n')[0]
    m = __import__('re').match(r'^[\u4e00-\u9fa5]{2,}', s)
    return m.group(0) if m else s

GAME_LIST = [
    {'key': '2048', 'name': '2048', 'desc': '合并数字，冲击2048', 'emoji': '🔢'},
    {'key': 'match3', 'name': '消消乐', 'desc': '三连消除，连锁爆分', 'emoji': '💎'},
    {'key': 'brick', 'name': '打砖块', 'desc': '接球反弹，砖块全碎', 'emoji': '🧱'},
    {'key': 'snake', 'name': '贪吃蛇', 'desc': '滑动转向，吃出最长', 'emoji': '🐍'},
    {'key': 'hero', 'name': '水滴勇者', 'desc': '弹幕求生，刷怪升级', 'emoji': '🌊'},
]

@app.route('/api/home_data', methods=['GET'])
def home_data():
    """主页无感刷新：订饭/报修/角标/通知（2026.10.28 扩充，供下拉刷新做局部更新，不再整页重载）"""
    if not session.get('user_id'):
        return jsonify({'ok': False}), 401
    username = session.get('username', '')
    today_str = date.today().strftime('%Y-%m-%d')
    mmdd = date.today().strftime('%m-%d')
    mm = date.today().strftime('%m')
    conn = get_db()
    lunch_count = 0
    lunch_unconfirmed = 0
    if username in perm_lunch():
        lunch_count = conn.execute("SELECT COALESCE(SUM(people_count),0) FROM lunch_orders WHERE date(created_at)=?", (today_str,)).fetchone()[0]
        lunch_unconfirmed = conn.execute("SELECT COALESCE(SUM(people_count),0) FROM lunch_orders WHERE date(created_at)=? AND confirmed=0", (today_str,)).fetchone()[0]
    repair_pending = 0
    if username in perm_repair():
        repair_pending = conn.execute("SELECT COUNT(*) FROM repairs WHERE status='pending'").fetchone()[0]
    # ---- 2026.10.28 扩充字段（下拉刷新局部更新用）----
    out = {
        'ok': True,
        'lunch_count': lunch_count,
        'lunch_unconfirmed': lunch_unconfirmed,
        'repair_pending': repair_pending,
        'sug_count': 0, 'ho_pending': 0, 'supply_pending': 0,
        'hotwork_pending': 0, 'dish_unread': 0,
        'today_bdays_n': 0, 'month_bdays': 0,
        'birthday_unread': 0, 'birthday_date': today_str,
        'latest_update': None, 'latest_alert': None,
    }
    try:
        out['sug_count'] = conn.execute("SELECT COUNT(*) FROM suggestions WHERE is_deleted=0 AND created_at LIKE ?", (today_str + '%',)).fetchone()[0]
        out['ho_pending'] = conn.execute("SELECT COUNT(*) FROM handover WHERE status='待交接'").fetchone()[0]
        out['supply_pending'] = conn.execute("SELECT COUNT(*) FROM office_supply_orders WHERE status='pending'").fetchone()[0]
        out['today_bdays_n'] = conn.execute("SELECT COUNT(*) FROM users WHERE birthday IS NOT NULL AND birthday != '' AND substr(birthday, 6) = ?", (mmdd,)).fetchone()[0]
        if out['today_bdays_n'] and not birthday_reminder_seen(conn, today_str):
            out['birthday_unread'] = out['today_bdays_n']
        out['month_bdays'] = conn.execute("SELECT COUNT(*) FROM users WHERE birthday IS NOT NULL AND birthday != '' AND substr(birthday, 6, 2) = ?", (mm,)).fetchone()[0]
        lu = conn.execute("SELECT date, content FROM changelog ORDER BY date DESC, id DESC LIMIT 1").fetchone()
        if lu:
            out['latest_update'] = {'date': lu['date'], 'content': lu['content']}
        la = get_latest_alert()
        if la:
            out['latest_alert'] = {'title': la.get('title', ''), 'issuetime': la.get('issuetime', '')}
    except Exception:
        pass
    try:
        if username in ['user7', 'user8'] + list(ADMINS):
            out['hotwork_pending'] += conn.execute("SELECT COUNT(*) FROM hotwork_tickets WHERE status='pending'").fetchone()[0]
        if username in list(get_perm_users('leader_theme')) + list(ADMINS):
            out['hotwork_pending'] += conn.execute("SELECT COUNT(*) FROM hotwork_tickets WHERE status='safety_passed'").fetchone()[0]
    except Exception:
        pass
    try:
        import routes_dish as _rd
        out['dish_unread'] = _rd._unread_count(conn, username)
    except Exception:
        out['dish_unread'] = 0
    conn.close()
    return jsonify(out)

@app.route('/api/repair_data', methods=['GET'])
def repair_data():
    """报修无感刷新：管理员看全部，职工看自己的（2026.8.12业务方需求：职工实时查看工单进度）"""
    if not session.get('user_id'):
        return jsonify({'ok': False, 'error': '无权限'}), 403
    conn = get_db()
    if session.get('username') in perm_repair():
        rows = conn.execute("SELECT r.id, r.username, r.display_name, r.dept, r.repair_type, r.description, r.photo_path, r.status, substr(r.created_at, 1, 16) AS ct FROM repairs r ORDER BY CASE r.status WHEN 'pending' THEN 0 WHEN 'doing' THEN 1 ELSE 2 END, r.created_at DESC LIMIT 200").fetchall()
    else:
        rows = conn.execute("SELECT r.id, r.username, r.display_name, r.dept, r.repair_type, r.description, r.photo_path, r.status, substr(r.created_at, 1, 16) AS ct FROM repairs r WHERE r.username=? ORDER BY r.created_at DESC LIMIT 50", (session.get('username'),)).fetchall()
    rows = [dict(r, dept=_clean_dept(r['dept'])) for r in rows]
    pending = sum(1 for r in rows if r['status'] == 'pending')
    conn.close()
    return jsonify({'ok': True, 'pending': pending, 'rows': rows})

# ==================== 设备锁（2026.9.18 业务方定）====================
# 需求：分管领导/张三/李四的手机绑定账号后，这台手机只能登录被绑定的那个账号，登别人一律拒绝。
# 管理员 admin 豁免（任何手机都能登他，且不占用绑定名额）。
# 存储：device_bindings(device_id PK, username) —— 一台设备只对应一个账号（device_id 唯一）；
#       一个账号可绑多台设备（换手机/清微信缓存后自己重登一次即可，不用管理员出手解绑）。
# 真正的锁在服务端：登录 + 免密两条路都过 device_lock_check。
# ==================== 管理员判定（2026.11.6）====================
# 2026.11.16 业务方定：改角色体系，管理员名单落到 users.role，后台可增删改。
#   admin  = 后台准入 + 四组权限全开（与站长一致）
#   leader = 除后台管理外全部功能（四组权限全开）
#   staff  = 普通职工（四组权限不给）
# 细致权限仍在 /admin/permissions 单独调；权限包只负责建号时一键预设。
TEMP_ADMINS = ()
# 内置兜底管理员（来自环境变量 STATION_ADMINS，默认 admin），任何情况下都有后台权限
_BASE_ADMINS = tuple(sorted(ADMIN_USERS)) or ('admin',)
_LEGACY_ADMINS = ()                   # 首次迁移时一并落库为 admin（开源版留空）

ROLE_PACKS = [
    ('admin', '管理员', '与站长一致：可进后台管理，合同/通讯录、用品审核、订饭管理、报修管理全开'),
    ('leader', '领导', '除后台管理外全部功能：合同/通讯录、用品审核、订饭管理、报修管理'),
    ('staff', '职工', '普通职工：合同等敏感内容不可见'),
]
ROLE_PERMS = {
    'admin': ['contract', 'supply', 'lunch', 'repair'],
    'leader': ['contract', 'supply', 'lunch', 'repair'],
    'staff': [],
}
ROLE_LABEL = dict((k, v) for k, v, _d in ROLE_PACKS)
PERM_GROUP_KEYS = ['contract', 'supply', 'lunch', 'repair', 'vacation_lead', 'vacation_all', 'leader_theme']


def _migrate_user_role():
    """给 users 表补 role 字段（幂等）。只在首次加列时把老管理员写成 admin，
    之后不再覆盖——否则界面上把某人降成职工，重启又会被改回去。"""
    try:
        _c = get_db()
        _cols = [_r[1] for _r in _c.execute('PRAGMA table_info(users)').fetchall()]
        if 'role' not in _cols:
            _c.execute("ALTER TABLE users ADD COLUMN role TEXT DEFAULT 'staff'")
            for _u in _BASE_ADMINS + _LEGACY_ADMINS:
                _c.execute("UPDATE users SET role='admin' WHERE username=?", (_u,))
            _c.commit()
            print('[ROLE MIGRATE] users.role 已建立', flush=True)
        if 'auth_version' not in _cols:
            _c.execute('ALTER TABLE users ADD COLUMN auth_version INTEGER NOT NULL DEFAULT 0')
            _c.commit()
        _c.close()
    except Exception as _e:
        print('[ROLE MIGRATE] %s' % _e, flush=True)


_migrate_user_role()

_ADMIN_CACHE = {'t': 0.0, 'users': frozenset(_BASE_ADMINS)}


def admin_usernames():
    """当前所有管理员 = 内置名单 + 库里 role='admin'。短缓存，改动后由
    invalidate_perm_cache() 立即失效。"""
    now = time.time()
    if now - _ADMIN_CACHE['t'] < 5:
        return _ADMIN_CACHE['users']
    try:
        _c = get_db()
        _rows = _c.execute("SELECT username FROM users WHERE role='admin'").fetchall()
        _c.close()
        users = frozenset(_BASE_ADMINS) | frozenset(
            r['username'] for r in _rows if r['username'])
    except Exception:
        users = frozenset(_BASE_ADMINS)
    _ADMIN_CACHE['t'] = now
    _ADMIN_CACHE['users'] = users
    return users


def invalidate_perm_cache():
    """权限/角色改动后立刻清缓存（原来要等 5 分钟才生效）"""
    try:
        with _PERM_CACHE_LOCK:
            _PERM_CACHE.clear()
    except Exception:
        pass
    _ADMIN_CACHE['t'] = 0.0


class _AdminSet(object):
    """动态管理员集合，兼容 `x in ADMINS` / `list(ADMINS)` / len()。"""

    def __contains__(self, u):
        return bool(u) and u in admin_usernames()

    def __iter__(self):
        return iter(sorted(admin_usernames()))

    def __len__(self):
        return len(admin_usernames())

    def __repr__(self):
        return 'ADMINS(%r)' % (sorted(admin_usernames()),)


ADMINS = _AdminSet()
app.jinja_env.globals['ADMINS'] = ADMINS
app.jinja_env.globals['ROLE_LABEL'] = ROLE_LABEL

DEVICE_COOKIE = 'sid_dev'
DEVICE_ADMIN_EXEMPT = (sorted(ADMIN_USERS)[0] if ADMIN_USERS else 'admin')
DEVICE_COOKIE_MAXAGE = 60 * 60 * 24 * 3650      # 10年

# ---- 业务方本人手机的"签名通行证"（2026.9.18 业务方拍板：要输密码）----
# 用途：只有他本人登录过的手机，登录页被锁时才出现「一键恢复登录」按钮。
# 别人手机里没有这张 cookie → 按钮不出现；改一个字签名就废 → 伪造无效。
# 按钮本身只是把账号框填回 admin，**仍须输密码**才能进。
OWNER_COOKIE = 'sid_owner'
OWNER_COOKIE_MAXAGE = DEVICE_COOKIE_MAXAGE
_owner_signer = URLSafeTimedSerializer(app.secret_key, salt='station-device-owner')


def make_owner_token(username):
    """给业务方本人的手机签发通行证；其他账号一律不给。"""
    if username not in ADMINS:
        return None
    return _owner_signer.dumps(username)


def is_owner_device():
    """这台手机是不是业务方本人的（签名有效才算）。"""
    raw = request.cookies.get(OWNER_COOKIE)
    if not raw:
        return False
    try:
        return _owner_signer.loads(raw, max_age=OWNER_COOKIE_MAXAGE) in ADMINS
    except Exception:
        return False


def _valid_device_id(did):
    return bool(did) and len(did) == 32 and all(ch in '0123456789abcdef' for ch in did)


def device_id_now():
    """当前手机的设备ID。

    ⚠️ 同一个请求内必须返回同一个值：否则 /login 里绑的ID和 after_request 写进
    cookie 的ID会是两个不同的值，数据库里绑的就成了永远用不上的孤儿ID。
    （2026.9.18 踩过：表现为"每次都像新手机"，绑定记录反复新增。）
    """
    did = request.cookies.get(DEVICE_COOKIE)
    if _valid_device_id(did):
        return did
    did = getattr(g, '_dev_id', None)
    if not did:
        did = secrets.token_hex(16)
        g._dev_id = did
    return did


def device_bound_username(did):
    """这台手机绑了哪个账号；没绑返回 None。"""
    if not _valid_device_id(did):
        return None
    conn = get_db()
    try:
        row = conn.execute('SELECT username FROM device_bindings WHERE device_id=?', (did,)).fetchone()
        return row['username'] if row else None
    finally:
        conn.close()


def device_lock_check(username):
    """设备锁校验 + 首次自动绑定。

    返回 (ok, blocked_name, did)：
      ok=False → 这台手机已经绑给别人了，拒绝登录，blocked_name 是手机上原来的账号名。
    不在锁定名单里的账号一律直接放行且不写绑定记录。

    ⚠️ 管理员（admin）登录 = 把这台手机的绑定清掉（2026.9.18 业务方定）。
       理由：他要拿自己号去试别人的号，试完登回自己的号，这台手机就恢复自由，
       不用再跑后台点解绑。注意这是"清空本机所有绑定"，不区分是谁绑的。
    """
    did = device_id_now()
    if username in ADMINS:
        conn = get_db()
        try:
            conn.execute('DELETE FROM device_bindings WHERE device_id=?', (did,))
            conn.commit()
        finally:
            conn.close()
        return True, None, did
    _targets = device_lock_targets()
    if _targets is not None and username not in _targets:
        return True, None, did
    conn = get_db()
    try:
        row = conn.execute('SELECT username FROM device_bindings WHERE device_id=?', (did,)).fetchone()
        if row is None:
            # 这台手机第一次登，绑上
            conn.execute("INSERT OR REPLACE INTO device_bindings (device_id, username, bound_at, last_seen) "
                         "VALUES (?,?,datetime('now','localtime'),datetime('now','localtime'))", (did, username))
            conn.commit()
            return True, None, did
        if row['username'] == username:
            conn.execute("UPDATE device_bindings SET last_seen=datetime('now','localtime') WHERE device_id=?", (did,))
            conn.commit()
            return True, None, did
        other = conn.execute('SELECT display_name FROM users WHERE username=?', (row['username'],)).fetchone()
        return False, (other['display_name'] if other else row['username']), did
    finally:
        conn.close()


@app.after_request
def _ensure_device_cookie(resp):
    """任何响应都保证这台手机带一个设备ID（cookie 被清掉就重新发一个）。

    只在响应里还没有这个 cookie 时才设，避免覆盖 /login 里刚设好的那个值。
    """
    try:
        already = any((DEVICE_COOKIE + '=') in c for c in resp.headers.getlist('Set-Cookie'))
    except Exception:
        already = False
    if already:
        return resp
    if not _valid_device_id(request.cookies.get(DEVICE_COOKIE)):
        resp.set_cookie(DEVICE_COOKIE, getattr(g, '_dev_id', None) or secrets.token_hex(16),
                        max_age=DEVICE_COOKIE_MAXAGE, samesite='Lax', httponly=False)
    return resp


@app.after_request
def _security_headers(resp):
    """安全响应头（2026.11.16 加）：防被外站 iframe 套壳、防 MIME 嗅探。

    - X-Frame-Options / frame-ancestors：只允许本站自己嵌，别人套不了壳做钓鱼页。
      ⚠️ 站内子页面是同源 iframe，不受影响。
    - 只写 frame-ancestors 一条 CSP 指令，不碰 default-src，避免把内联脚本和 CDN 打掉。
    """
    resp.headers.setdefault('X-Frame-Options', 'SAMEORIGIN')
    resp.headers.setdefault('Content-Security-Policy', "frame-ancestors 'self'")
    resp.headers.setdefault('X-Content-Type-Options', 'nosniff')
    resp.headers.setdefault('Referrer-Policy', 'same-origin')
    return resp


@app.route('/api/device_info', methods=['GET'])
def api_device_info():
    """登录页用：这台手机被锁给了哪个账号（没绑则 bound=None）。免登录可访问。"""
    did = request.cookies.get(DEVICE_COOKIE)
    bound = device_bound_username(did)
    out = None
    if bound:
        conn = get_db()
        try:
            u = conn.execute('SELECT display_name, dept FROM users WHERE username=?', (bound,)).fetchone()
        finally:
            conn.close()
        out = {'username': bound, 'name': (u['display_name'] if u else bound),
               'dept': (_clean_dept(u['dept']) if u else '')}
    # 只在"本人手机"上才多给两个字段；其他人的响应里连这些名字都不出现
    _owner = is_owner_device()
    _payload = {'ok': True, 'bound': out, 'is_owner': _owner,
                'locked_users': device_lock_public_list()}
    if _owner:
        _payload['admin_exempt'] = DEVICE_ADMIN_EXEMPT
        _payload['recover_text'] = '一键恢复登录'
    return jsonify(_payload)


@app.route('/admin/devices', methods=['GET'])
def admin_devices():
    """设备绑定管理（仅管理员）：列出所有绑定，可解绑。"""
    if session.get('username') not in ADMINS:
        return render_template('no_access.html'), 403
    conn = get_db()
    try:
        rows = conn.execute(
            'SELECT d.device_id, d.username, d.bound_at, d.last_seen, u.display_name, u.dept '
            'FROM device_bindings d LEFT JOIN users u ON u.username=d.username '
            'ORDER BY COALESCE(d.last_seen, d.bound_at) DESC').fetchall()
    finally:
        conn.close()
    items = []
    for r in rows:
        items.append({'device_id': r['device_id'], 'short': r['device_id'][:8] + '…' + r['device_id'][-4:],
                      'username': r['username'], 'name': r['display_name'] or r['username'],
                      'dept': _clean_dept(r['dept'] or ''), 'bound_at': r['bound_at'] or '',
                      'last_seen': r['last_seen'] or '—'})
    _groups, _idx = [], {}
    for it in items:
        _dn = (it['dept'] or '').strip() or '未设科室'
        if _dn not in _idx:
            _idx[_dn] = {'name': _dn, 'items': []}
            _groups.append(_idx[_dn])
        _idx[_dn]['items'].append(it)
    _groups.sort(key=lambda g: (g['name'] == '未设科室', -len(g['items']), g['name']))
    return render_template('device_admin.html', items=items, dept_groups=_groups,
                           locked=sorted(perm_device_lock()), lock_all=DEVICE_LOCK_ALL)


@app.route('/admin/devices/unbind', methods=['POST'])
def admin_devices_unbind():
    """解绑一台手机（仅管理员）。"""
    if session.get('username') not in ADMINS:
        return jsonify({'ok': False, 'error': '无权限'}), 403
    data = request.get_json(silent=True) or {}
    did = (data.get('device_id') or '').strip()
    if not _valid_device_id(did):
        return jsonify({'ok': False, 'error': '设备ID不合法'}), 400
    conn = get_db()
    try:
        cur = conn.execute('DELETE FROM device_bindings WHERE device_id=?', (did,))
        conn.commit()
        n = cur.rowcount
    finally:
        conn.close()
    return jsonify({'ok': True, 'removed': n})


# ---------------- 登录失败限流（2026.11.16 加，防爆破） ----------------
# 只存在内存里：进程重启即清零，不影响正常用户；攻击者没法重启我们。
LOGIN_FAIL = {}        # key -> [失败时间戳]
LOGIN_FAIL_LOCK = {}   # key -> 解锁时间戳
_LOGIN_WINDOW = 600    # 统计窗口 10 分钟
_LOGIN_LOCK_SEC = 600  # 锁定时长 10 分钟
_LOGIN_MAX_FAIL = 8    # 同一账号 10 分钟内最多错 8 次
_LOGIN_IP_MAX_FAIL = 40  # 同一 IP 10 分钟内最多错 40 次（防换账号撞库）
LOGIN_LOCK_ENABLED = False  # 2026-12-09 业务方要求取消「密码错多次冻结」；改 True 即恢复

def _client_ip():
    """真实客户端 IP：前面有 nginx/隧道，取 X-Forwarded-For 最后一段。"""
    xff = request.headers.get('X-Forwarded-For', '')
    if xff:
        parts = [p.strip() for p in xff.split(',') if p.strip()]
        if parts:
            return parts[-1]
    return request.remote_addr or ''

def _ip_is_public(ip):
    """只有真公网 IP 才拿来做限流键。隧道/nginx 转发过来的 127.0.0.1、
    反向代理层地址这类东西，全体用户共用一个，按它限流会误锁所有人。"""
    try:
        import ipaddress
        a = ipaddress.ip_address(ip)
        return not (a.is_private or a.is_loopback or a.is_link_local
                    or a.is_reserved or a.is_multicast or a.is_unspecified)
    except Exception:
        return False

def _login_locked(key):
    """返回剩余锁定秒数，0 表示没锁。"""
    if not LOGIN_LOCK_ENABLED:
        return 0
    until = LOGIN_FAIL_LOCK.get(key)
    if not until:
        return 0
    left = int(until - time.time())
    if left <= 0:
        LOGIN_FAIL_LOCK.pop(key, None)
        LOGIN_FAIL.pop(key, None)
        return 0
    return left

def _login_record_fail(key, limit):
    if not LOGIN_LOCK_ENABLED:
        return
    now = time.time()
    arr = [t for t in LOGIN_FAIL.get(key, []) if now - t < _LOGIN_WINDOW]
    arr.append(now)
    LOGIN_FAIL[key] = arr
    if len(arr) >= limit:
        LOGIN_FAIL_LOCK[key] = now + _LOGIN_LOCK_SEC
    # 防内存无限增长：条目过多时清掉早已过期的
    if len(LOGIN_FAIL) > 5000:
        cut = now - _LOGIN_WINDOW
        for k in [k for k, v in LOGIN_FAIL.items() if not v or v[-1] < cut]:
            LOGIN_FAIL.pop(k, None)
            LOGIN_FAIL_LOCK.pop(k, None)

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form.get('username', '').strip().lower()
        password = request.form.get('password', '')
        _ip = _client_ip()
        _akey = 'acc:' + username
        _ikey = 'ip:' + _ip
        _exempt = (username == DEVICE_ADMIN_EXEMPT)   # 管理员豁免，防把自己锁外面
        _use_ip = _ip_is_public(_ip)                  # 拿不到真公网 IP 就只按账号限流
        if not _exempt:
            _left = max(_login_locked(_akey), _login_locked(_ikey) if _use_ip else 0)
            if _left > 0:
                return render_template('login.html',
                                       error='密码错误次数过多，请 %d 分钟后再试' % max(1, _left // 60))
        conn = get_db()
        user = conn.execute('SELECT * FROM users WHERE username=?', (username,)).fetchone()
        conn.close()
        if user and check_password_hash(user['password_hash'], password):
            LOGIN_FAIL.pop(_akey, None)
            if _use_ip:
                LOGIN_FAIL.pop(_ikey, None)
            # 设备锁：这台手机只能登被绑定的账号（管理员与名单外账号直接放行）
            _ok, _blocked, _did = device_lock_check(user['username'])
            if not _ok:
                return render_template('login.html',
                                       error='这台手机已绑定「%s」，只能登录该账号；要换账号请找管理员解绑。' % _blocked)
            session.permanent = True
            session['user_id'] = user['id']
            session['username'] = user['username']
            session['display_name'] = user['display_name']
            session['login_date'] = _week_key()
            session['auth_version'] = user['auth_version']
            # 生成remember token（本周免密：周一到周日有效，周一0点重置）
            token = secrets.token_hex(16)
            with _REMEMBER_LOCK:
                REMEMBER_TOKENS[token] = {'username': username, 'date': _week_key(),
                                          'auth_version': user['auth_version'], 'user_id': user['id']}
                if len(REMEMBER_TOKENS) > 500:
                    for _k in list(REMEMBER_TOKENS)[:len(REMEMBER_TOKENS) - 500]:
                        REMEMBER_TOKENS.pop(_k, None)
                save_tokens()
            session['remember_token'] = token
            resp = make_response(render_template('login_ok.html', token=token, redirect=url_for('index')))
            resp.set_cookie(DEVICE_COOKIE, _did, max_age=DEVICE_COOKIE_MAXAGE, samesite='Lax', httponly=False)
            # 业务方本人的手机 → 发一张"签名通行证"，登录页据此显示「一键恢复登录」
            _owner_tk = make_owner_token(user['username'])
            if _owner_tk:
                resp.set_cookie(OWNER_COOKIE, _owner_tk, max_age=OWNER_COOKIE_MAXAGE,
                                samesite='Lax', httponly=True)
            return resp
        else:
            if not _exempt:
                _login_record_fail(_akey, _LOGIN_MAX_FAIL)
                if _use_ip:
                    _login_record_fail(_ikey, _LOGIN_IP_MAX_FAIL)
            return render_template('login.html', error='账号或密码错误')
    return render_template('login.html', error=None)

@app.route('/logout')
def logout():
    token = session.get('remember_token')
    if token:
        revoke_remember_tokens(session.get('username'), token)
    session.clear()
    # 返回一个页面，清除浏览器的localStorage自动登录token
    return '''<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>退出</title></head>
<body>
<script>
try { localStorage.removeItem('rmb_token'); localStorage.removeItem('rmb_date'); } catch(e){}
window.location.replace('/login');
</script>
<p>正在退出...</p>
</body></html>''', 200, {'Content-Type': 'text/html; charset=utf-8'}

import secrets

@app.route('/api/auto_login', methods=['POST'])
def auto_login():
    """扫码自动登录：用localStorage保存的token恢复会话"""
    data = request.get_json(silent=True)
    token = data.get('token') if isinstance(data, dict) else None
    with _REMEMBER_LOCK:
        info = REMEMBER_TOKENS.get(token) if isinstance(token, str) else None
    if info:
        if info['date'] == _week_key():
            conn = get_db()
            user = conn.execute('SELECT * FROM users WHERE username=?', (info['username'],)).fetchone()
            conn.close()
            if (user and user['auth_version'] == info.get('auth_version', 0)
                    and user['id'] == info.get('user_id', user['id'])):
                # 设备锁：免密这条路也要过同样的校验（这台手机绑了谁就只能恢复谁）
                _ok, _blocked, _did = device_lock_check(user['username'])
                if not _ok:
                    return jsonify({'ok': False, 'locked': True, 'blocked': _blocked}), 200
                session.permanent = True
                session['user_id'] = user['id']
                session['username'] = user['username']
                session['display_name'] = user['display_name']
                session['login_date'] = _week_key()
                session['auth_version'] = user['auth_version']
                session['remember_token'] = token
                resp = make_response(jsonify({'ok': True, 'name': user['display_name']}))
                resp.set_cookie(DEVICE_COOKIE, _did, max_age=DEVICE_COOKIE_MAXAGE, samesite='Lax', httponly=False)
                _owner_tk = make_owner_token(user['username'])
                if _owner_tk:
                    resp.set_cookie(OWNER_COOKIE, _owner_tk, max_age=OWNER_COOKIE_MAXAGE,
                                    samesite='Lax', httponly=True)
                return resp
    return jsonify({'ok': False}), 200

# ---- 电话本 ----
MENU_DISH_FIELDS = ['main_dish1', 'main_dish2', 'side_dish1', 'side_dish2', 'side_dish3', 'staple', 'soup', 'fruit']

def _dish_period_range(period, ref_date=None):
    """菜品统计周期：month本月 / quarter本季 / year本年；ref_date为周期内代表日期（支持翻页查看历史周期）"""
    today = date.today()
    if period == 'month':
        base = ref_date or today
        start = date(base.year, base.month, 1)
        end = date(base.year, base.month + 1, 1) - timedelta(days=1) if base.month < 12 else date(base.year, 12, 31)
        return start, end, f'{base.year}年{base.month}月'
    if period == 'quarter':
        base = ref_date or today
        q = (base.month - 1) // 3
        start = date(base.year, q * 3 + 1, 1)
        end = date(base.year, q * 3 + 4, 1) - timedelta(days=1) if q < 3 else date(base.year, 12, 31)
        return start, end, f'{base.year}年第{q + 1}季度（{start.month}月-{end.month}月）'
    base = ref_date or today
    return date(base.year, 1, 1), date(base.year, 12, 31), f'{base.year}年（1-12月）'

def _split_dishes(v):
    """拆菜名：主菜/副菜按'·'、主食按'/'分隔成独立菜"""
    v = (v or '').replace('·', '|').replace('、', '|').replace('/', '|').replace('／', '|')
    return [x.strip() for x in v.split('|') if x.strip()]

def _menu_dish_list(row):
    """把一行菜单拆成 [{'field':..., 'name':...}] 列表"""
    out = []
    for f in ['main_dish1', 'main_dish2', 'side_dish1', 'side_dish2', 'side_dish3']:
        for nm in _split_dishes(row[f] if f in row.keys() else None):
            out.append({'field': f, 'name': nm})
    for f in ['staple']:
        for nm in _split_dishes(row[f] if f in row.keys() else None):
            out.append({'field': f, 'name': nm})
    for f in ['soup', 'fruit']:
        nm = (row[f] if f in row.keys() else None or '').strip()
        if nm:
            out.append({'field': f, 'name': nm})
    return out

def _menu_react_map(menu_id):
    """某天菜单的所有投票统计：{field::name: {'like':n, 'dislike':n, 'mine':''}}"""
    conn = get_db()
    rows = conn.execute("SELECT dish_field, dish_name, username, reaction FROM dish_reactions WHERE menu_id=?", (menu_id,)).fetchall()
    conn.close()
    me = session.get('username', '')
    m = {}
    for r in rows:
        k = r['dish_field'] + '::' + r['dish_name']
        d = m.setdefault(k, {'like': 0, 'dislike': 0, 'mine': ''})
        if r['reaction'] == 'like':
            d['like'] += 1
        else:
            d['dislike'] += 1
        if r['username'] == me:
            d['mine'] = r['reaction']
    return m

SIGN_YI = [
    '早睡早起', '笑口常开', '喝茶静心', '出门散步', '走亲访友', '听段小曲', '侍弄花草',
    '晒晒太阳', '晨练身体', '吃当季水果', '给家人打电话', '约老友下棋', '读书看报',
    '午间小憩', '逛早市', '给家人做顿饭', '收拾屋子', '写写日记', '参加集体活动',
    '骑自行车', '泡脚养生', '给孩子做好吃的', '清理旧物', '学习新技能', '公园遛弯',
    '早睡养神', '喝碗热粥', '整理照片', '给父母买点东西', '散步消食', '练练字',
    '做做拉伸', '买束鲜花', '看部老电影', '计划明天的事', '给老同学发条消息',
    '煮一壶茶', '翻翻相册', '打扫卫生', '称称体重', '写个购物清单', '和邻居聊聊家常',
]
SIGN_JI = [
    '熬夜', '久坐不动', '生闷气', '吃得太咸', '贪凉喝冰', '空腹喝茶', '暴饮暴食',
    '情绪激动', '拖延', '贪小便宜', '轻信谣言', '盲目跟风', '过度劳累', '饮酒过量',
    '边走边看手机', '睡前进食', '乱发脾气', '久看手机', '闷头赶工不休息', '与人争执',
    '吃隔夜菜', '空腹晨练', '大喜大悲', '熬夜刷视频', '凑热闹围观', '攀比消费',
    '心事憋着不说', '用力过猛', '轻信推销', '赌气', '冷落家人', '为小事计较',
    '熬夜加班', '乱用药', '信偏方', '透支体力', '见人就说丧气话', '囤积杂物',
    '盯着烦心事不放', '饭前大量喝水',
]
SIGN_QUOTE = [
    '日子平淡，好在有稳稳的幸福。', '早起的人，连太阳都格外偏爱。', '今天的一小步，是明天的一大步。',
    '把烦心事放一放，先好好吃顿饭。', '身体是本钱，照顾好自己才是正经事。', '家里那盏灯，永远为你留着。',
    '慢慢来，比较快。', '心宽一寸，路宽一丈。', '常回家看看，父母在等你。',
    '知足常乐，平安是福。', '一分耕耘，一分收获，今天也要加油。', '好好吃饭，好好睡觉，就是最大的福气。',
    '与人为善，路越走越宽。', '今日事今日毕，心里不欠账。', '老友如酒，越久越香，记得常联系。',
    '慢生活，也是高质量生活。', '笑一笑，十年少。', '心里有光，日子就不苦。',
    '学会放下，才能拿起更好的。', '每天进步一点点，一年就是一大截。', '粗茶淡饭，吃得踏实，睡得安稳。',
    '家和万事兴，有空多陪陪家人。', '太阳每天都是新的，日子也是。', '平凡日子里的坚持，最了不起。',
    '年轻时吃苦是福，老了享福是甜。', '邻里和睦，胜似远亲。', '保重身体，就是给儿女最大的支持。',
    '手里有粮，心里不慌，存点钱总是对的。', '儿孙自有儿孙福，该放手时且放手。', '老有所乐，老有所为，日子才有滋味。',
    '遇事想开点，没有过不去的坎。', '养生先养心，心宽百病消。', '清晨的一碗粥，胜过深夜的千杯酒。',
    '种瓜得瓜，种豆得豆，今天好好干。', '别人的日子是别人的，把自己的过好。', '天冷加衣，天热纳凉，对自己好点。',
    '健康是本，平安是福，其余都是锦上添花。', '少管闲事，多管自己，心情舒畅。', '人这一辈子，图个心安理得。',
    '凡事留三分，日后好相见。', '脚步慢一点，风景多一点。', '好话一句三冬暖，多说暖心的话。',
    '学会感恩，日子会越过越顺。', '今天的小确幸，都值得记下来。', '睡前原谅一切，醒来便是新生。',
    '别和往事过不去，它已经过去。', '人生下半场，拼的是健康。', '把日子过成诗，柴米油盐也浪漫。',
    '踏踏实实做事，本本分分做人。', '儿孙常回家，比啥都强。', '一碗热汤，一句问候，就是最好的日子。',
    '岁月不饶人，咱也不饶岁月，精神头要足。', '听人劝，吃饱饭，别人的好话要听。', '吃亏是福，占便宜是祸。',
    '早晨的空气最好，出去走走吧。', '人间烟火气，最抚凡人心。', '日子是自己的，酸甜苦辣都算数。',
    '静坐常思己过，闲谈莫论人非。', '有钱没钱，回家过年，常回家看看。', '心若计较，处处怨言；心若放宽，时时春天。',
    '好的心态，是最好的养生。', '生活原本沉闷，跑起来就有风。',
]
SIGN_HOLIDAYS = {
    '01-01': '新年快乐，今年一定是个好年！',
    '05-01': '劳动最光荣，今天也要好好犒劳自己！',
    '10-01': '国庆快乐，祝福祖国，也祝福咱们的日子红红火火！',
    '08-07': '生日快乐，今天你最大！',
}

def _daily_sign():
    """按日期生成今日签：宜/忌/签语各一条，当天固定、次日换新；组合用不同系数避免同日重复感"""
    from datetime import date as _d
    today = _d.today()
    doy = today.timetuple().tm_yday  # 1-366
    yi = SIGN_YI[doy % len(SIGN_YI)]
    ji = SIGN_JI[(doy * 3 + 7) % len(SIGN_JI)]
    quote = SIGN_QUOTE[(doy * 5 + 11) % len(SIGN_QUOTE)]
    special = SIGN_HOLIDAYS.get(today.strftime('%m-%d'), '')
    return {
        'date_str': today.strftime('%Y年%m月%d日'),
        'weekday': '星期' + '一二三四五六日'[today.weekday()],
        'yi': yi, 'ji': ji, 'quote': quote, 'special': special,
    }

ALBUM_DIR = os.path.join(os.path.dirname(__file__), 'static', 'album_compressed')
ALBUM_ORIGINAL_DIR = os.path.join(os.path.dirname(__file__), 'static', 'album')

ALBUM_THUMB_DIR = os.path.join(ALBUM_DIR, 'thumbs')

@app.route('/api/online')
def api_online():
    cutoff = datetime.now() - timedelta(minutes=5)
    # 清理过期
    expired = [k for k, v in list(ONLINE_USERS.items()) if v < cutoff]
    for k in expired:
        del ONLINE_USERS[k]
    # 2026.8.31 业务方拍板：只返回人数，不再向全员暴露在线用户名列表（在线详情走 /api/online_detail 仅管理员）
    return jsonify({'online': len(ONLINE_USERS)})

# ---- 合同预览（缩略图模式）----
import mimetypes
mimetypes.add_type('application/pdf', '.pdf')

@app.route('/change_password', methods=['GET', 'POST'])
def change_password():
    if request.method == 'POST':
        old_pw = request.form.get('old_password', '')
        new_pw = request.form.get('new_password', '')
        confirm_pw = request.form.get('confirm_password', '')
        conn = get_db()
        user = conn.execute('SELECT * FROM users WHERE id=?', (session['user_id'],)).fetchone()
        if not user or not check_password_hash(user['password_hash'], old_pw):
            conn.close()
            return render_template('change_password.html', error='原密码错误')
        if new_pw != confirm_pw:
            conn.close()
            return render_template('change_password.html', error='两次输入的新密码不一致')
        if len(new_pw) < 6:
            conn.close()
            return render_template('change_password.html', error='新密码至少6位')
        new_hash = generate_password_hash(new_pw)
        updated = conn.execute('UPDATE users SET password_hash=?, auth_version=auth_version+1 '
                               'WHERE id=? AND auth_version=?',
                               (new_hash, session['user_id'], user['auth_version']))
        if updated.rowcount != 1:
            conn.close()
            return render_template('change_password.html', error='账号信息已更新，请重新登录后修改')
        conn.commit()
        conn.close()
        session['auth_version'] = user['auth_version'] + 1
        session.pop('remember_token', None)
        revoke_remember_tokens(user['username'])
        return render_template('change_password.html', success='密码修改成功')
    return render_template('change_password.html', error=None, success=None)

# ---- 后台管理 ----
@app.route('/api/online_detail')
def api_online_detail():
    """后台：当前在线用户详情（最近10分钟活跃，仅admin）"""
    if session.get('username') not in ADMINS:
        return jsonify({'ok': False, 'error': '无权限'}), 403
    now = datetime.now()
    cutoff = now - timedelta(minutes=10)
    # 清理过期条目（防止内存膨胀）
    stale = [u for u, t in list(ONLINE_USERS.items()) if t < cutoff]
    for u in stale:
        ONLINE_USERS.pop(u, None)
    conn = get_db()
    rows = []
    for u, t in sorted(ONLINE_USERS.items(), key=lambda x: -x[1].timestamp()):
        info = conn.execute("SELECT display_name, dept FROM users WHERE username=?", (u,)).fetchone()
        rows.append({
            'username': u,
            'name': info['display_name'] if info else u,
            'dept': info['dept'] if info else '',
            'last_active': t.strftime('%H:%M:%S'),
            'minutes_ago': max(0, int((now - t).total_seconds() // 60))
        })
    conn.close()
    return jsonify({'ok': True, 'count': len(rows), 'users': rows})

# ---- 权限管理（2026.8.3新增，仅admin可用）----
PERM_GROUPS = [
    ('contract', '合同查询/通讯录', '可查看敏感合同数据与全通讯录'),
    ('supply', '办公用品审核', '可审核职工办公用品申领'),
    ('lunch', '订饭管理', '可查看订饭明细与备餐人数'),
    ('repair', '报修管理', '可处理报修工单'),
    ('vacation_lead', '科室年假查看', '只读查看本科室全员年假余额与休假情况（2026.11.19 三科试点）'),
    ('vacation_all', '全公司年假查看', '只读查看全公司所有人年假余额，按科室分组（2026.12.09 业务方、分管领导）'),
    ('leader_theme', '领导专属主题', '首页顶栏与横幅换成黑金样式（2026.11.19 分管领导）'),
]

# 领导称谓（2026.11.27 业务方）：小皇冠文案单独指定，不改 users.dept（dept 参与科室统计口径）
LEADER_TITLES = {'leader1': '示例单位副总经理'}  # 领导账号→职务，按需补充
# 领导层「最高可看」白名单：除后台管理外与站长同级（2026.11.27 业务方）
LEADER_VIEW_ALL = ('user4',)

# ---- 领导专属黑金主题（2026.11.19）----
# 名单存 permissions 表 perm_group='leader_theme'，首页据此给顶栏头像和横幅换黑金样式。
@app.context_processor
def inject_leader_theme():
    try:
        _u = session.get('username')
        if not _u or _u not in get_perm_users('leader_theme'):
            return {'is_leader': False, 'leader_title': ''}
        _c = get_db()
        _row = _c.execute('SELECT dept FROM users WHERE username=?', (_u,)).fetchone()
        _c.close()
        _t = LEADER_TITLES.get(_u)
        if _t:
            return {'is_leader': True, 'leader_title': _t}
        _raw = ((_row['dept'] if _row else '') or '').strip()
        import re as _re
        _m = _re.match(r'^[\u4e00-\u9fa5]{2,}', _raw)
        return {'is_leader': True, 'leader_title': _m.group(0) if _m else _raw}
    except Exception:
        return {'is_leader': False, 'leader_title': ''}


def extract_text(file_path, file_type):
    """提取上传文件中的文本内容"""
    try:
        if file_type == 'docx':
            from docx import Document
            doc = Document(file_path)
            return '\n'.join(p.text for p in doc.paragraphs if p.text.strip())
        elif file_type == 'txt':
            with open(file_path, 'r', encoding='utf-8') as f:
                return f.read()
        elif file_type == 'pdf':
            # 尝试用pdfminer或其它方式提取
            try:
                from pdfminer.high_level import extract_text as pdf_extract
                return pdf_extract(file_path)
            except:
                return '[PDF文件，请在页面底部下载查看]'
        else:
            return '[该格式暂不支持在线预览，请下载查看]'
    except Exception as e:
        return f'[文件内容提取失败: {str(e)}]'

import os as ho_os
HANDOVER_FOLDER = os.path.join(os.path.dirname(__file__), 'static', 'uploads', 'handover')
os.makedirs(HANDOVER_FOLDER, exist_ok=True)

BAD_WORDS = [
    '傻逼', '煞笔', '傻B', '傻b', 'sb', 'SB',
    '操你妈', '草泥马', '艹你妈', '操你', 'cao你',
    '你妈逼', '他妈', '尼玛', '日你妈', '去你妈',
    '滚蛋', '滚犊子', '狗日的', '狗日', '畜生',
    '废物', '混蛋', '王八蛋', '放屁',
    '肏', '艹你', 'CTM', 'cnm', 'TMD', 'tmd',
]

def check_bad_words(text):
    """检查是否含脏话，返回(True, 匹配词) 或 (False, None)"""
    for w in BAD_WORDS:
        if w in text:
            return True, w
    return False, None

# ---- 匿名建议箱 ----
WATERMARK_DIR = os.path.join(os.path.dirname(__file__), 'static', 'watermarks')
os.makedirs(WATERMARK_DIR, exist_ok=True)

_WM_FONT_PATH = None

def _get_wm_font(size):
    global _WM_FONT_PATH
    if _WM_FONT_PATH is None:
        for p in ['C:/Windows/Fonts/msyh.ttc', 'C:/Windows/Fonts/simhei.ttf', 'C:/Windows/Fonts/simsun.ttc']:
            if os.path.exists(p):
                _WM_FONT_PATH = p
                break
    try:
        return ImageFont.truetype(_WM_FONT_PATH, size) if _WM_FONT_PATH else ImageFont.load_default()
    except:
        return ImageFont.load_default()

OCR_ENGINE = None

def get_ocr():
    global OCR_ENGINE
    if OCR_ENGINE is None:
        from rapidocr_openvino import RapidOCR
        OCR_ENGINE = RapidOCR(max_side_len=800)
        # 预热：先跑一次空识别，让模型加载到内存
        import numpy as np
        dummy = np.ones((100, 100, 3), dtype=np.uint8) * 255
        OCR_ENGINE(dummy)
    return OCR_ENGINE

UPLOAD_SUPPLY = os.path.join(os.path.dirname(__file__), 'uploads', 'supply_photos')
os.makedirs(UPLOAD_SUPPLY, exist_ok=True)

# ---- 报修平台 ----
UPLOAD_REPAIR = os.path.join(os.path.dirname(__file__), 'uploads', 'repair_photos')
os.makedirs(UPLOAD_REPAIR, exist_ok=True)

# ---- 工地天气 ----
import urllib.request as _urllib

WEATHER_CITIES = [
    {'name': '示例市', 'cid': '101010100', 'note': '示例城区'},
    {'name': '示例新区', 'cid': '101010200', 'note': '示例新区'},
]
_weather_cache = {'ts': 0, 'data': None}
# 天气抓取并发锁：防止缓存过期时多个请求同时拉外部API把线程占满（曾导致整站卡死）
_weather_lock = threading.Lock()

def weather_icon(w):
    if not w: return 'ri-cloudy-fill'
    if '晴' in w: return 'ri-sun-fill'
    if '多云' in w: return 'ri-sun-cloudy-fill'
    if '阴' in w: return 'ri-cloud-fill'
    if '雷' in w: return 'ri-thunderstorms-fill'
    if '雨' in w: return 'ri-heavy-showers-fill' if ('大' in w or '暴' in w) else 'ri-rainy-fill'
    if '雪' in w: return 'ri-snowy-fill'
    if '雾' in w: return 'ri-foggy-fill'
    if '风' in w: return 'ri-windy-fill'
    return 'ri-cloudy-fill'

def _fetch_one(c):
    """抓取单个城市天气（超时6秒，失败返回空项）"""
    item = {'name': c['name'], 'note': c['note'], 'weather': '获取失败', 'temp': '--', 'wind': '', 'sd': '', 'aqi': '', 'icon': 'ri-cloudy-fill', 'time': '', 'qy': '', 'njd': '', 'windkm': ''}
    try:
        req = _urllib.Request(f'http://d1.weather.com.cn/sk_2d/{c["cid"]}.html',
                              headers={'User-Agent': 'Mozilla/5.0', 'Referer': 'http://www.weather.com.cn/'})
        text = _urllib.urlopen(req, timeout=6).read().decode('utf-8', 'replace')
        data = json.loads(text[text.index('=') + 1:].strip().rstrip(';'))
        item['weather'] = data.get('weather', '')
        item['temp'] = data.get('temp', '--')
        item['wind'] = (data.get('WD', '') or '') + (data.get('WS', '') or '')
        item['windkm'] = data.get('wse', '')
        item['sd'] = data.get('SD', '')
        item['qy'] = data.get('qy', '')
        item['njd'] = (data.get('njd', '') or '').replace('km', '').replace('KM', '').strip()
        item['aqi'] = data.get('aqi', '')
        item['time'] = data.get('time', '')
        item['icon'] = weather_icon(item['weather'])
    except Exception:
        pass
    return item

def fetch_weather():
    """抓取各区实时天气（并行拉取6城市，总耗时≈最慢一个，缓存30分钟）"""
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=6) as pool:
        result = list(pool.map(_fetch_one, WEATHER_CITIES))
    return result

_ALERT_URL = 'http://www.nmc.cn/rest/findAlarm?pageNo=1&pageSize=2000'
_ALERT_INTERVAL = 900  # 轮询间隔：15分钟（官方预警数据5-15分钟更新，15分钟为标准值）
_alert_ready = False  # 首轮历史同步完成标志（True后才推送新预警）

def _ensure_alert_table():
    """确保预警表存在（幂等，启动和首次调用都会执行）"""
    try:
        conn = get_db()
        conn.execute('''CREATE TABLE IF NOT EXISTS weather_alerts (
            alertid TEXT PRIMARY KEY,
            title TEXT,
            issuetime TEXT,
            url TEXT,
            created_at TEXT DEFAULT (datetime('now', 'localtime'))
        )''')
        conn.commit()
        conn.close()
    except Exception:
        pass

def fetch_weather_alerts():
    """拉取中央气象台最新预警列表并过滤示例市；失败返回空列表（静默，不抛异常）"""
    try:
        req = _urllib.Request(_ALERT_URL, headers={'User-Agent': 'Mozilla/5.0'})
        text = _urllib.urlopen(req, timeout=8).read().decode('utf-8', 'replace')
        data = json.loads(text)
        lst = ((data.get('data') or {}).get('page') or {}).get('list') or []
        out = []
        for it in lst:
            t = it.get('title') or ''
            if '示例市' not in t:
                continue
            out.append({
                'alertid': it.get('alertid') or '',
                'title': t,
                'issuetime': it.get('issuetime') or '',
                'url': 'http://www.nmc.cn' + (it.get('url') or ''),
            })
        return out
    except Exception:
        return []

def get_latest_alert(conn=None):
    """首页红条数据：最新一条示例市预警（本地SQLite查询，毫秒级）；无则None。
    2026.11.02：支持传入已有连接，避免首页为了这条数据再开一次库。"""
    _own = conn is None
    try:
        if _own:
            conn = get_db()
        row = conn.execute('SELECT alertid, title, issuetime, url FROM weather_alerts ORDER BY issuetime DESC, alertid DESC LIMIT 1').fetchone()
        if _own:
            conn.close()
        return dict(row) if row else None
    except Exception:
        return None

def _alert_loop():
    """后台守护线程：每15分钟查示例市新预警→入库→全员推送。
    首轮为历史同步：只入库不推送（避免把存量预警一次性轰炸全员）；
    之后发现的新预警才推送。任何异常静默跳过，绝不影响主站"""
    import time
    global _alert_ready
    _ensure_alert_table()
    while True:
        try:
            alerts = fetch_weather_alerts()
            for a in alerts:
                if not a['alertid']:
                    continue
                try:
                    conn = get_db()
                    cur = conn.execute(
                        'INSERT OR IGNORE INTO weather_alerts (alertid, title, issuetime, url) VALUES (?,?,?,?)',
                        (a['alertid'], a['title'], a['issuetime'], a['url']))
                    conn.commit()
                    is_new = cur.rowcount > 0
                    conn.close()
                    # 首轮历史同步后，新预警才推送
                    if is_new and _alert_ready:
                        push_notify('weather_alert', '⚠️ 气象预警通知',
                                    a['title'] + '，请注意防范，减少户外作业', a['url'])
                except Exception:
                    pass
            _alert_ready = True  # 本轮同步完成后置位，下轮起新预警即推送
        except Exception:
            pass
        # 清理失效预警：nmc.cn过期预警变404页，红条不能挂死链（2026.8.12业务方反馈点进去没内容）
        # 最多查10轮，直到最新一条有效为止
        try:
            for _ in range(10):
                conn = get_db()
                row = conn.execute("SELECT alertid, url FROM weather_alerts ORDER BY issuetime DESC, alertid DESC LIMIT 1").fetchone()
                conn.close()
                if not row:
                    break
                req = _urllib.Request(row['url'], headers={'User-Agent': 'Mozilla/5.0'})
                resp = _urllib.urlopen(req, timeout=6)
                html = resp.read(2048).decode('utf-8', 'replace')
                if '404错误页面' not in html:
                    break  # 最新一条仍有效
                conn = get_db()
                conn.execute("DELETE FROM weather_alerts WHERE alertid=?", (row['alertid'],))
                conn.commit()
                conn.close()
        except Exception:
            pass
        time.sleep(_ALERT_INTERVAL)

