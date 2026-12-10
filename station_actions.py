"""Require an explicit, session-bound confirmation before changing records."""

import secrets

from flask import abort, make_response, render_template_string, request, session


def confirm_action(title, back):
    token = session.get('record_action_token')
    if request.method == 'POST':
        supplied = request.form.get('csrf_token', '')
        if not token or not secrets.compare_digest(supplied.encode(), token.encode()):
            abort(400, description='确认已过期，请返回后重试。')
        return None

    if not token:
        token = session['record_action_token'] = secrets.token_urlsafe(32)
    response = make_response(render_template_string("""
        <!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
        <meta name="viewport" content="width=device-width, initial-scale=1">
        <title>{{ title }}</title><style>
        body{background:#f2f5f9;color:#142033;font:16px system-ui;margin:0;padding:24px}
        main{max-width:420px;margin:12vh auto 0;background:white;border-radius:16px;padding:24px}
        h1{font-size:22px} form{display:flex;align-items:center;gap:18px;margin-top:24px}
        button{font:inherit;background:#23496b;color:white;border:0;border-radius:8px;padding:10px 18px}
        a{color:#23496b}
        </style></head><body><main><h1>{{ title }}</h1>
        <form method="post"><input type="hidden" name="csrf_token" value="{{ token }}">
        <button type="submit">确认</button><a href="{{ back }}">返回</a></form>
        </main></body></html>
    """, title=title, token=token, back=back))
    response.headers['Cache-Control'] = 'no-store'
    return response
