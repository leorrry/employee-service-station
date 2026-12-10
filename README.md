# 职工服务小站（Employee Service Station）

一个给单位内部用的**职工服务门户**：扫码就能查电话本、看菜谱、订饭、报修、查合同、看制度、填报表。
单机可跑，不需要云服务，不需要复杂运维——一台小服务器 + 一个 SQLite 文件就够。

> 本项目大量代码由 AI 辅助生成（DeepSeek），人工负责需求、架构与验收。
> 开源出来，是希望别的单位别再从零造一遍轮子。

---

## 界面预览

<p align="center">
  <img src="docs/screenshots/home.jpg" width="24%">
  <img src="docs/screenshots/menu.jpg" width="24%">
  <img src="docs/screenshots/phonebook.jpg" width="24%">
  <img src="docs/screenshots/admin.jpg" width="24%">
</p>

<p align="center"><sub>首页 · 每日菜谱 · 电话本 · 后台管理（演示数据，非真实单位）</sub></p>

---

## 它解决什么问题

单位里最烦的几件事：通讯录永远是最旧的、菜谱要挨个群发、报修靠打电话、合同台账在某个人的 Excel 里、报表收上来还得手工合并。

这个小站把这些收进一个手机端页面，职工扫个码就能用，管理员在后台点几下就能维护。

## 功能

**职工端**
- 电话本 / 通讯录（按单位分组、懒加载）
- 每周菜谱、在线订饭、用餐上报
- 报修、办公用品申领
- 合同台账查询（按年份/分类，支持 PDF 查看）
- 制度、学习笔记、表格样表下载
- 匿名建议、生日提醒、班次交接
- 科室报表上报、施工日志
- 动火作业票等安全作业审批流
- 相册、休闲板块、AI 一句话查询入口
- 深色模式、PWA 可加到手机桌面、Web Push 推送

**管理端**
- 按科室分组的账号管理（一键建号、角色包：管理员/领导/职工）
- 细粒度权限（合同、用品、订饭、报修、年假查看、专属主题）
- 设备绑定锁（一台手机绑一个账号，防账号外借）
- 假期额度管理、报表归档、更新日志发布

## 技术栈

- **后端**：Python 3 + Flask，路由按功能拆成 `routes_*.py`
- **数据库**：SQLite（单文件，零运维；`users.role` 做角色，`permissions` 表做细粒度授权）
- **服务**：Waitress（Windows/Linux 通用 WSGI），前面挂 Nginx 反代
- **前端**：原生 HTML/CSS/JS + Jinja2 模板，无构建步骤，改完刷新即生效
- **导出**：openpyxl / python-docx；OCR 可选（rapidocr）

## 快速开始

```bash
# 1. 装依赖
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt

# 2. 生成演示数据（7 个账号、通讯录、合同、菜谱）
python seed_demo.py

# 3. 启动
python app.py            # 或 ./run.sh
```

打开 http://127.0.0.1:5003 ，用 **admin / 123456** 登录。
普通职工账号：`user1` ~ `user5`，密码同上。

> 演示数据全是假的。生产环境请立刻改密码、换 `STATION_SECRET_KEY`。

## 配置

复制 `.env.example` 为 `.env`，按需修改。代码内置了极简 `.env` 读取，不用装 python-dotenv。

| 变量 | 说明 | 默认 |
|---|---|---|
| `PORT` | 监听端口 | `5003` |
| `STATION_SECRET_KEY` | Flask 会话密钥，**生产必须改** | dev 占位值 |
| `STATION_ADMINS` | 内置管理员账号，逗号分隔 | `admin` |
| `VAPID_SUB` / `VAPID_PUB` / `VAPID_PRIV` | Web Push 推送密钥，不需要推送可不填 | 空 |

## 目录结构

```
app.py               入口：加载 core + 各功能模块，启动 Waitress
core.py              核心：Flask 实例、建表、登录、权限、首页、公共 API
routes_admin.py      后台：账号、权限、假期、设备绑定
routes_content.py    内容：通讯录、制度、学习笔记、相册
routes_contracts.py  合同台账
routes_lunch.py      订饭、菜谱、饭点日历
routes_meal.py       科室用餐上报
routes_water.py      大桶水订购
routes_tools.py      报修、用品申领、天气预警
routes_reports.py    科室报表上报与归档
routes_sitelog.py    施工日志
routes_hotwork.py    动火作业票（含 approval_engine 审批流）
seed_demo.py         生成演示数据
templates/           Jinja2 模板
static/              样式、脚本、图标
```

## 设计上的几个取舍

- **不做前后端分离**。单位内网环境，Jinja2 直出 + Gzip 压缩，首屏比 SPA 快，运维成本几乎为零。
- **SQLite 而不是 MySQL**。并发就是几十个人的量级，单文件备份、拷走就完事，比装数据库省心。
- **权限分两层**。角色包（admin/leader/staff）管"大致能干什么"，`permissions` 表管"某个功能具体谁能用"，改权限不用改代码。
- **模板热加载**。改 HTML 不用重启服务，综合部的人也能自己改文案。

## 部署（参考）

```bash
# systemd
[Unit]
Description=Employee Service Station
After=network.target

[Service]
WorkingDirectory=/srv/employee-service-station
EnvironmentFile=/srv/employee-service-station/.env
ExecStart=/srv/employee-service-station/venv/bin/python app.py
Restart=always
User=www-data

[Install]
WantedBy=multi-user.target
```

Nginx 反代到 `127.0.0.1:5003` 即可，静态资源建议直接 alias。

## 安全提醒

- ⚠️ 首次部署务必修改默认密码、设置强 `STATION_SECRET_KEY`
- 数据库、上传目录、`.env` 都不要提交到仓库（`.gitignore` 已排除）
- 内网系统上公网时，务必加 HTTPS 和访问控制

## License

MIT
