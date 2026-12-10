# -*- coding: utf-8 -*-
"""职工服务小站入口（2026.8.14 蓝图化拆分）：加载core核心+全部功能模块，启动Waitress。"""
import os, sys, threading
from contextlib import closing

import core  # noqa: F401  创建app实例+注册核心路由

# 功能模块路由注册（from core import app，单一实例）
import routes_push  # noqa: F401
import routes_water  # noqa: F401
import routes_lunch  # noqa: F401
import routes_meal  # noqa: F401 职工餐饮·用餐上报（2026.9.17）
import routes_games  # noqa: F401
import routes_content  # noqa: F401
import routes_contracts  # noqa: F401
import routes_admin  # noqa: F401
import routes_tools  # noqa: F401
import routes_hotwork  # noqa: F401 动火作业票（2026.8.20）
import routes_elec  # noqa: F401
import routes_dig  # noqa: F401
import routes_high  # noqa: F401
import routes_lift  # noqa: F401
import routes_confined  # noqa: F401
import routes_dish  # noqa: F401 菜品点评（2026.9.21）
import routes_ai  # noqa: F401 首页「问一句」AI入口（2026.11.3）
import routes_online  # noqa: F401 在线统计（2026.11.27 各科在线填）
import routes_reports  # noqa: F401 科室报表上报（2026.11.3）
import routes_sitelog  # noqa: F401 施工日志（2026.11.16）
import routes_videos  # noqa: F401 休闲基地·AI视频（2026.11.12）
import routes_promo  # noqa: F401 休闲基地·企业AI宣传（2026.11.12）
from approval_engine import ensure_approval_columns

with closing(core.get_db()) as migration_db, migration_db:
    migration_db.execute('BEGIN IMMEDIATE')
    ensure_approval_columns(migration_db)

if __name__ == '__main__':
    # 恶劣天气预警轮询：守护线程，任何异常静默，绝不影响主服务
    threading.Thread(target=core._alert_loop, daemon=True).start()
    # 大桶水定时订水（2026.8.25业务方需求）：每周二早8点自动订当周水
    try:
        import routes_water as _rw
        threading.Thread(target=_rw.water_auto_loop, daemon=True).start()
    except Exception:
        pass
    from waitress import serve
    port = int(os.environ.get('PORT', 5003))
    print('=' * 50)
    print('  职工服务小站 · Waitress 生产模式')
    print(f'  http://0.0.0.0:{port}')
    print('  线程池: 32 workers')
    print('=' * 50)
    serve(core.app, host='0.0.0.0', port=port, threads=32)
