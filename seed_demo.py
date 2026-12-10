# -*- coding: utf-8 -*-
"""生成演示数据（开源版专用）：一套能跑起来的假数据，不含任何真实单位信息。

用法：
    python seed_demo.py
    python seed_demo.py --reset   # 先删掉 data.db 重建

默认账号（密码统一 123456）：
    admin   管理员
    user1~user5  普通职工
"""
import os
import sys
import sqlite3
from datetime import date, timedelta
from werkzeug.security import generate_password_hash

BASE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(BASE, 'data.db')

# (username, display_name, dept, role, 年假天数)
PEOPLE = [
    ('admin',    '管理员', '综合部',   'admin',  5),
    ('user1',    '张三',   '综合部',   'staff',  5),
    ('user2',    '李四',   '运维一队', 'staff', 10),
    ('user3',    '王五',   '运维一队', 'staff', 15),
    ('user4',    '赵六',   '财务部',   'leader', 0),
    ('user5',    '孙七',   '计划部',   'staff',  0),
    ('zhangsan', '张三',   '食堂',     'staff',  0),
    ('user11', '审批人1', '安全部', 'leader', 0),
    ('user12', '审批人2', '安全部', 'leader', 0),
    ('user13', '审批人3', '安全部', 'leader', 0),
    ('user14', '审批人4', '安全部', 'leader', 0),
    ('user15', '审批人5', '安全部', 'leader', 0),
    ('user16', '审批人6', '安全部', 'leader', 0),
    ('user17', '审批人7', '安全部', 'leader', 0),
    ('user18', '审批人8', '安全部', 'leader', 0),
    ('user19', '审批人9', '安全部', 'leader', 0),
    ('user20', '审批人10', '安全部', 'leader', 0),
    ('user21', '审批人11', '安全部', 'leader', 0),
    ('user22', '审批人12', '安全部', 'leader', 0),
    ('user23', '审批人13', '安全部', 'leader', 0),
]

PHONEBOOK = [
    ('综合部',   '管理员', '0000-0000001'),
    ('综合部',   '张三',   '0000-0000002'),
    ('运维一队', '李四',   '0000-0000003'),
    ('运维一队', '王五',   '0000-0000004'),
    ('财务部',   '赵六',   '0000-0000005'),
]

CONTRACTS = [
    ('1', '工程类', '示例道路管道工程', '2026-03-12', '128.50', '示例建设有限公司', '运维一队', 'DEMO-2026-001'),
    ('2', '工程类', '示例小区管道改造工程', '2026-05-08', '76.20',  '示例市政有限公司', '运维二队', 'DEMO-2026-002'),
    ('3', '服务类', '示例设施巡检服务',     '2026-07-21', '23.00',  '示例服务有限公司', '综合部',   'DEMO-2026-003'),
]


def main():
    if '--reset' in sys.argv and os.path.exists(DB):
        for suf in ('', '-wal', '-shm'):
            try:
                os.remove(DB + suf)
            except OSError:
                pass
        print('[seed] 已删除旧 data.db')

    import core  # noqa: F401  导入即建表

    c = sqlite3.connect(DB)
    pw = generate_password_hash('123456')

    c.execute('DELETE FROM users')
    for u, n, d, role, days in PEOPLE:
        c.execute('INSERT INTO users (username, password_hash, display_name, dept, role) VALUES (?,?,?,?,?)',
                  (u, pw, n, d, role))

    c.execute("UPDATE users SET birthday='08-07' WHERE username='user1'")
    c.execute("UPDATE users SET birthday='11-20' WHERE username='user3'")

    c.execute('DELETE FROM phonebook')
    c.executemany('INSERT INTO phonebook (dept, name, phone) VALUES (?,?,?)', PHONEBOOK)

    c.execute('DELETE FROM contracts')
    c.executemany(
        'INSERT INTO contracts (seq, category, name, sign_date, price, party, dept, code, source, created_at) '
        'VALUES (?,?,?,?,?,?,?,?,?,?)',
        [(s, cat, nm, sd, pr, party, dept, code, 'demo', '2026-01-01 00:00:00')
         for s, cat, nm, sd, pr, party, dept, code in CONTRACTS],
    )

    c.execute('DELETE FROM leave_info')
    for u, n, d, role, days in PEOPLE:
        c.execute('INSERT OR REPLACE INTO leave_info (username, display_name, dept, total_days, used_detail, remain_days) '
                  'VALUES (?,?,?,?,?,?)', (u, n, d, days, '{}', days))

    c.execute('DELETE FROM weekly_menu')
    monday = date.today() - timedelta(days=date.today().weekday())
    dishes = [
        ('红烧排骨', '清炒时蔬', '番茄炒蛋', '凉拌黄瓜', '米饭', '紫菜蛋花汤', '苹果'),
        ('土豆炖牛腩', '蒜蓉西兰花', '干煸豆角', '拌木耳', '米饭', '冬瓜汤', '香蕉'),
        ('清蒸鲈鱼', '上汤娃娃菜', '青椒肉丝', '拍黄瓜', '米饭', '菌菇汤', '橙子'),
        ('香菇滑鸡', '手撕包菜', '麻婆豆腐', '拌海带', '米饭', '罗宋汤', '梨'),
        ('糖醋里脊', '清炒油麦菜', '韭菜炒蛋', '拌三丝', '米饭', '蛋花汤', '酸奶'),
    ]
    for i, d in enumerate(dishes):
        c.execute(
            'INSERT INTO weekly_menu (week_start, day_index, main_dish1, side_dish1, side_dish2, side_dish3, '
            'staple, soup, fruit, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)',
            (monday.isoformat(), i, *d, '2026-01-01 00:00:00'),
        )

    c.commit()
    n_u = c.execute('SELECT COUNT(*) FROM users').fetchone()[0]
    c.close()
    print(f'[seed] 完成：{n_u} 个账号、{len(PHONEBOOK)} 条通讯录、{len(CONTRACTS)} 条合同、5 天菜谱')
    print('[seed] 账号：admin / 123456（管理员）；user1~user5 / 123456')


if __name__ == '__main__':
    main()
