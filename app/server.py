"""难度评审答题系统。python app/server.py [端口]；正式环境放在 HTTPS 反向代理后面。"""
import json
import mimetypes
import os
import re
import sys
import threading
import time
import sqlite3
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import stats
import store

WEB = store.ROOT / 'web'
SECURE = os.environ.get('COOKIE_SECURE') == '1'
FAILS = {}


class Fail(Exception):
    def __init__(self, message, code=400):
        super().__init__(message)
        self.code = code


def need(user, *roles):
    if user['role'] not in roles:
        raise Fail('没有权限', 403)


def open_packs(db, user):
    """答题的人（含总监）看不到锁住的套题，盲测才有效。"""
    return [p for p in store.packs().values() if user['role'] == 'admin' or not store.pack_state(db, p)['locked']]


def visible_pack(db, user, pack_id):
    pack = store.packs().get(pack_id)
    if not pack:
        raise Fail('没有这套题', 404)
    if pack not in open_packs(db, user):
        raise Fail('这套题还没开放', 403)
    return pack


def editable(db, user, pack):
    need(user, *store.ANSWER)
    if db.execute('select 1 from submissions where user_id=? and pack=?', (user['id'], pack['id'])).fetchone():
        raise Fail('已提交，不能修改；需要改请让管理员退回', 409)


def me(db, user):
    return dict(login=user['login'], name=user['name'], role=user['role'], mustChange=bool(user['must_change']))


def dashboard(db, user):
    out = []
    for pack in store.packs().values():
        state = store.pack_state(db, pack)
        item = dict(id=pack['id'], no=pack['no'], title=pack['title'], minutes=pack['est_minutes'],
                    total=len(pack['index']), **state)
        if user['role'] in store.ANSWER:
            item.update(stats.progress(db, user['id'], pack))
        out.append(item)
    return out


def api(db, user, method, path, body):
    """返回可 JSON 化的对象。"""
    if path == '/me':
        return me(db, user)
    if path == '/password' and method == 'POST':
        if not store.check_pw(body.get('old', ''), user['pw']):
            raise Fail('原密码不对')
        new = body.get('new', '')
        if len(new) < 8 or new == body.get('old'):
            raise Fail('新密码至少 8 位，且不能和原来一样')
        db.execute('update users set pw=?,must_change=0 where id=?', (store.hash_pw(new), user['id']))
        db.execute('delete from sessions where user_id=?', (user['id'],))
        return {'relogin': True}
    if user['must_change']:
        raise Fail('请先修改初始密码', 403)
    if path == '/packs':
        return dashboard(db, user)

    m = re.fullmatch(r'/pack/(\w+)', path)
    if m:
        pack = visible_pack(db, user, m[1])
        mine = {r['qid']: [r['value'], r['flag']] for r in
                db.execute('select * from answers where user_id=? and pack=?', (user['id'], pack['id']))
                if r['qid'] in pack['index'] and pack['index'][r['qid']][2] == r['qhash']}
        notes = {r['page']: [r['text'], json.loads(r['reasons'])] for r in
                 db.execute('select * from notes where user_id=? and pack=?', (user['id'], pack['id']))}
        slim = {k: v for k, v in pack.items() if k != 'index'}
        submitted = stats.progress(db, user['id'], pack)['submitted']
        out = dict(pack=slim, answers=mine, notes=notes, submitted=submitted)
        if user['role'] != 'engineer':
            out['reviews'] = {r['page']: [r['verdict'], r['text']] for r in
                              db.execute('select * from reviews where user_id=? and pack=?', (user['id'], pack['id']))}
        return out

    if path == '/answer' and method == 'POST':
        pack = visible_pack(db, user, body.get('pack'))
        editable(db, user, pack)
        q = pack['index'].get(body.get('qid'))
        value, flag = str(body.get('value', ''))[:2000], str(body.get('flag', ''))[:500]
        if not q:
            raise Fail('题号不存在')
        options = q[1][4] if len(q[1]) > 4 else q[0].get('options') or pack['options']
        if value and q[0].get('type') != 'text' and value not in options:
            raise Fail('选项不对')
        db.execute('insert or replace into answers values(?,?,?,?,?,?,?)',
                   (user['id'], body['qid'], pack['id'], value, flag, q[2], time.time()))
        return {'ok': True}

    if path == '/note' and method == 'POST':
        pack = visible_pack(db, user, body.get('pack'))
        editable(db, user, pack)
        if body.get('page') not in {p['id'] for p in pack['pages']}:
            raise Fail('页不存在')
        reasons = [str(r)[:30] for r in body.get('reasons', [])][:20]
        db.execute('insert or replace into notes values(?,?,?,?,?)',
                   (user['id'], pack['id'], body['page'], str(body.get('text', ''))[:4000],
                    json.dumps(reasons, ensure_ascii=False)))
        return {'ok': True}

    if path == '/submit' and method == 'POST':
        pack = visible_pack(db, user, body.get('pack'))
        editable(db, user, pack)
        left = stats.missing(db, user['id'], pack)
        if left > 0:
            raise Fail(f'还有 {left} 题没答（没经验请选“没做过”）')
        db.execute('insert into submissions values(?,?,?)', (user['id'], pack['id'], time.time()))
        return {'ok': True}

    # 会上投票：只能投开放中的题
    if path == '/meeting':
        opened = {r['qid'] for r in db.execute('select qid from meeting where open=1')}
        mine = {r['qid']: r['value'] for r in db.execute('select * from votes where user_id=?', (user['id'],))}
        items = []
        for pack in store.packs().values():
            for r in stats.results(db, pack):
                if r['qid'] not in opened:
                    continue
                page = pack['index'][r['qid']][0]
                item = dict(qid=r['qid'], pack=pack['title'], title=r['title'], group=r['group'], label=r['label'],
                            hint=r['hint'], options=r['options'], vote=mine.get(r['qid'], ''),
                            fixed=page.get('fixed', []), images=page.get('images'))
                if user['role'] != 'engineer':
                    votes = db.execute('select value,count(*) n from votes where qid=? group by value', (r['qid'],))
                    item.update(dist=r['dist'], tally={v['value']: v['n'] for v in votes}, flags=r['flags'],
                                conclusion=r['conclusion'], note=r['note'])
                items.append(item)
        return items
    if path == '/vote' and method == 'POST':
        need(user, *store.ANSWER)
        row = db.execute('select open from meeting where qid=?', (body.get('qid'),)).fetchone()
        if not row or not row['open']:
            raise Fail('这题没有开放投票')
        db.execute('insert or replace into votes values(?,?,?)', (user['id'], body['qid'], str(body.get('value', ''))[:30]))
        return {'ok': True}

    need(user, 'admin', 'director')
    if path == '/reviews':
        summary, items = [], []
        for pack in open_packs(db, user):
            titles = {p['id']: p['title'] for p in pack['pages']}
            rows = [r for r in db.execute('select r.*,u.name from reviews r join users u on u.id=r.user_id where pack=? order by page', (pack['id'],))
                    if r['page'] in titles]
            todo = [r for r in rows if r['verdict'] != '可以用' or r['text']]
            items += [dict(pack=pack['title'], title=titles[r['page']], verdict=r['verdict'], text=r['text'], name=r['name']) for r in todo]
            summary.append(dict(id=pack['id'], no=pack['no'], title=pack['title'], pages=len(titles),
                                reviewed=len({r['page'] for r in rows if r['verdict']}), change=len({r['page'] for r in todo})))
        return dict(packs=summary, items=items)
    if path == '/review' and method == 'POST':
        pack = visible_pack(db, user, body.get('pack'))
        if body.get('page') not in {p['id'] for p in pack['pages']} or body.get('verdict') not in ('', '可以用', '要修改', '不要这页'):
            raise Fail('审题内容不对')
        db.execute('insert or replace into reviews values(?,?,?,?,?,?)',
                   (user['id'], pack['id'], body['page'], body['verdict'], str(body.get('text', ''))[:2000], time.time()))
        return {'ok': True}
    if path == '/results':
        out = []
        for pack in open_packs(db, user):
            out += stats.results(db, pack)
        return out
    if path == '/conclude' and method == 'POST':
        qid = body.get('qid')
        found = next((p['index'][qid] for p in store.packs().values() if qid in p['index']), None)
        if not found:
            raise Fail('题号不存在')
        level = str(body.get('value', ''))
        if level and level not in ('D1', 'D2', 'D3', 'D4', 'D5', '不提高', '提高一级', '提高两级', '做不了', '更容易', '一样', '更难'):
            raise Fail('结论不在可选范围')
        db.execute('insert or ignore into meeting(qid) values(?)', (qid,))
        db.execute('update meeting set conclusion=?,note=?,qhash=?,decided_by=?,decided=?,open=0 where qid=?',
                   (level, str(body.get('note', ''))[:2000], found[2], user['name'], time.time(), qid))
        return {'ok': True}
    if path == '/open-vote' and method == 'POST':
        for qid in body.get('qids', [])[:500]:
            db.execute('insert or ignore into meeting(qid) values(?)', (str(qid),))
            db.execute('update meeting set open=? where qid=?', (int(bool(body.get('open'))), str(qid)))
        return {'ok': True}

    if path == '/overview':
        rows = []
        for u in stats.engineers(db):
            rows.append(dict(id=u['id'], name=u['name'], login=u['login'],
                             packs={p['id']: stats.progress(db, u['id'], p) for p in store.packs().values()}))
        flagged = [dict(qid=r['qid'], n=r['n']) for r in db.execute(
            "select qid,count(*) n from answers where flag<>'' group by qid order by n desc limit 20")]
        return dict(people=rows, packs=dashboard(db, user), flagged=flagged, consistency=stats.consistency(db))

    need(user, 'admin')
    if path == '/users':
        return [dict(id=r['id'], login=r['login'], name=r['name'], role=r['role'], active=bool(r['active']))
                for r in db.execute('select * from users order by role,login')]
    if path == '/user' and method == 'POST':
        if body.get('id'):
            target = db.execute('select * from users where id=?', (body['id'],)).fetchone()
            if not target:
                raise Fail('没有这个账号')
            if body.get('name'):
                db.execute('update users set name=? where id=?', (str(body['name'])[:30], target['id']))
            if 'active' in body and target['id'] != user['id']:
                db.execute('update users set active=? where id=?', (int(bool(body['active'])), target['id']))
                db.execute('delete from sessions where user_id=?', (target['id'],))
            if body.get('reset'):
                password = store.secrets.token_urlsafe(7)
                db.execute('update users set pw=?,must_change=1 where id=?', (store.hash_pw(password), target['id']))
                db.execute('delete from sessions where user_id=?', (target['id'],))
                return {'password': password}
            return {'ok': True}
        login, name, role = str(body.get('login', '')).strip(), str(body.get('name', '')).strip(), body.get('role')
        if not re.fullmatch(r'[A-Za-z0-9_]{2,20}', login) or not name or role not in ('admin', 'director', 'engineer'):
            raise Fail('账号 2～20 位字母数字，姓名和角色必填')
        try:
            return {'password': store.add_user(db, login, name, role)}
        except sqlite3.IntegrityError:
            raise Fail('账号已存在')
    if path == '/pack-state' and method == 'POST':
        pack = store.packs().get(body.get('pack'))
        if not pack:
            raise Fail('没有这套题')
        due = str(body.get('due', ''))[:10]
        db.execute('insert or replace into pack_state values(?,?,?)', (pack['id'], int(bool(body.get('locked'))), due))
        return {'ok': True}
    if path == '/return' and method == 'POST':
        db.execute('delete from submissions where user_id=? and pack=?', (body.get('user'), body.get('pack')))
        return {'ok': True}
    if path == '/import' and method == 'POST':
        target = db.execute("select id from users where id=? and role in ('engineer','director')", (body.get('user'),)).fetchone()
        if not target:
            raise Fail('请选择工艺师')
        try:
            count, left = stats.import_old(db, target['id'], body.get('data') or {})
            return {'count': count, 'left': left}
        except (ValueError, AttributeError, TypeError) as error:
            raise Fail(str(error))
    raise Fail('没有这个接口', 404)


class Handler(BaseHTTPRequestHandler):
    server_version = 'grading'

    def log_message(self, *args):
        pass

    def send(self, code, data, kind='application/json; charset=utf-8', headers=()):
        self.send_response(code)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self'")
        if not any(k == 'Cache-Control' for k, _ in headers):
            self.send_header('Cache-Control', 'no-store')
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def json(self, code, obj, headers=()):
        self.send(code, json.dumps(obj, ensure_ascii=False).encode(), headers=headers)

    def token(self):
        cookie = SimpleCookie(self.headers.get('Cookie', ''))
        return cookie['sid'].value if 'sid' in cookie else ''

    def cookie(self, value, age):
        return ('Set-Cookie', f'sid={value}; Path=/; HttpOnly; SameSite=Lax; Max-Age={age}' + ('; Secure' if SECURE else ''))

    def do_GET(self):
        self.handle_any('GET')

    def do_POST(self):
        self.handle_any('POST')

    def handle_any(self, method):
        try:
            path = self.path.split('?')[0]
            if not path.startswith(('/api/', '/img/')):
                name = {'/': 'index.html', '/app.js': 'app.js', '/style.css': 'style.css'}.get(path)
                if not name:
                    return self.send(404, b'not found', 'text/plain')
                return self.send(200, (WEB / name).read_bytes(), mimetypes.guess_type(name)[0] + '; charset=utf-8')
            body = {}
            if method == 'POST':
                size = int(self.headers.get('Content-Length') or 0)
                # 自定义请求头挡跨站表单提交
                if self.headers.get('X-App') != '1' or size > 2_000_000:
                    raise Fail('请求不合法', 403)
                body = json.loads(self.rfile.read(size) or b'{}')
                if not isinstance(body, dict):
                    raise Fail('请求不合法')
            with store.LOCK:
                db = store.connect()
                try:
                    with db:
                        self.route(db, method, path, body)
                finally:
                    db.close()
        except Fail as error:
            self.json(error.code, {'error': str(error)})
        except (json.JSONDecodeError, KeyError, ValueError, TypeError):
            self.json(400, {'error': '请求不合法'})
        except BrokenPipeError:
            pass
        except Exception as error:  # 不把内部细节返回给浏览器
            print(repr(error), file=sys.stderr)
            self.json(500, {'error': '服务器出错了'})

    def route(self, db, method, path, body):
        if path == '/api/login' and method == 'POST':
            login = str(body.get('login', '')).strip()
            count, until = FAILS.get(login, (0, 0))
            if until > time.time():
                raise Fail('错误次数太多，15 分钟后再试', 429)
            user = db.execute('select * from users where login=? and active=1', (login,)).fetchone()
            if not user or not store.check_pw(str(body.get('password', '')), user['pw']):
                FAILS[login] = (count + 1, time.time() + 900 if count + 1 >= 8 else 0)
                raise Fail('账号或密码不对', 401)
            FAILS.pop(login, None)
            token = store.new_session(db, user['id'])
            return self.json(200, me(db, user), [self.cookie(token, store.SESSION_DAYS * 86400)])
        user = store.session_user(db, self.token())
        if not user:
            raise Fail('请先登录', 401)
        if path == '/api/logout' and method == 'POST':
            db.execute('delete from sessions where token=?', (self.token(),))
            return self.json(200, {'ok': True}, [self.cookie('', 0)])
        if path.startswith('/img/'):
            name = path[5:]
            allowed = {f for pack in open_packs(db, user) for f in pack.get('files', [])}
            if name not in allowed or user['must_change']:
                raise Fail('没有权限', 403)
            return self.send(200, (store.DATA / 'content/img' / name).read_bytes(), 'image/jpeg',
                             [('Cache-Control', 'private, max-age=3600')])
        if path == '/api/export':
            need(user, 'admin', 'director')
            if user['must_change']:
                raise Fail('请先修改初始密码', 403)
            name = time.strftime('grading-%Y%m%d-%H%M.xlsx')
            return self.send(200, stats.export_xlsx(db, open_packs(db, user), user['role'] == 'admin'),
                             'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                             [('Content-Disposition', f'attachment; filename="{name}"')])
        if method == 'POST' and path != '/api/password':
            db.execute('insert into log values(?,?,?,?)', (time.time(), user['login'], path, str(body.get('qid') or body.get('pack') or '')))
        self.json(200, api(db, user, method, path[4:], body))


def backup():
    """每天一份数据库副本，保留最近 30 份。"""
    folder = store.DATA / 'backups'
    folder.mkdir(exist_ok=True)
    target = folder / time.strftime('db-%Y%m%d.sqlite')
    if not target.exists():
        src, dst = store.connect(), sqlite3.connect(target)
        with dst:
            src.backup(dst)
        src.close()
        dst.close()
        target.chmod(0o600)
    for old in sorted(folder.glob('db-*.sqlite'))[:-30]:
        old.unlink()


def backup_loop():
    while True:
        try:
            backup()
        except Exception as error:
            print('备份失败', repr(error), file=sys.stderr)
        time.sleep(3600)


if __name__ == '__main__':
    created = store.seed()
    if created:
        print('已建账号，初始密码见', created)
    threading.Thread(target=backup_loop, daemon=True).start()
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8850
    host = os.environ.get('HOST', '127.0.0.1')
    print(f'http://{host}:{port}')
    ThreadingHTTPServer((host, port), Handler).serve_forever()
