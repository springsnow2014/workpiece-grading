"""数据库、题包、账号。题目内容和答案都在 DATA_DIR，不进代码仓库。"""
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get('DATA_DIR') or ROOT.parent / (ROOT.name + '-数据'))
LOCK = threading.RLock()
ANSWER = ('engineer', 'director')   # 答题的角色；director 是总监兼工艺师，另可看统计、审题、定结论
SESSION_DAYS = 14

SCHEMA = """
create table if not exists users(id integer primary key, login text unique, name text, role text,
  pw text, must_change integer default 1, active integer default 1);
create table if not exists sessions(token text primary key, user_id integer, expires real);
create table if not exists answers(user_id integer, qid text, pack text, value text, flag text default '',
  qhash text, updated real, primary key(user_id, qid));
create table if not exists notes(user_id integer, pack text, page text, text text, reasons text default '[]',
  primary key(user_id, pack, page));
create table if not exists submissions(user_id integer, pack text, submitted real, primary key(user_id, pack));
create table if not exists pack_state(pack text primary key, locked integer, due text default '');
create table if not exists votes(user_id integer, qid text, value text, primary key(user_id, qid));
create table if not exists meeting(qid text primary key, open integer default 0, conclusion text default '',
  note text default '', qhash text default '', decided_by text default '', decided real);
create table if not exists reviews(user_id integer, pack text, page text, verdict text, text text, at real,
  primary key(user_id, pack, page));
create table if not exists log(at real, login text, action text, detail text);
"""


def connect():
    DATA.mkdir(parents=True, exist_ok=True, mode=0o700)
    db = sqlite3.connect(DATA / 'db.sqlite', timeout=30)
    db.row_factory = sqlite3.Row
    db.execute('pragma journal_mode=wal')
    return db


def init():
    with connect() as db:
        db.executescript(SCHEMA)


def hash_pw(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt), 240_000).hex()
    return f'{salt}${digest}'


def check_pw(password, stored):
    return hmac.compare_digest(hash_pw(password, stored.split('$')[0]), stored)


def add_user(db, login, name, role, password=None):
    password = password or secrets.token_urlsafe(7)
    db.execute('insert into users(login,name,role,pw) values(?,?,?,?)', (login, name, role, hash_pw(password)))
    return password


def seed():
    """首次启动按数据目录的 accounts.json（[[账号, 姓名, 角色], ...]）建账号，初始密码写进数据目录里的文件。"""
    init()
    with connect() as db:
        if db.execute('select 1 from users').fetchone():
            return None
        source = DATA / 'accounts.json'
        people = json.loads(source.read_text(encoding='utf-8')) if source.exists() else [['admin', '管理员', 'admin']]
        lines = ['账号\t姓名\t角色\t初始密码（首次登录必须修改）']
        for login, name, role in people:
            lines.append(f'{login}\t{name}\t{role}\t{add_user(db, login, name, role)}')
    path = DATA / 'initial-passwords.txt'
    path.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    path.chmod(0o600)
    return path


def new_session(db, user_id):
    token = secrets.token_urlsafe(32)
    db.execute('delete from sessions where expires<?', (time.time(),))
    db.execute('insert into sessions values(?,?,?)', (token, user_id, time.time() + SESSION_DAYS * 86400))
    return token


def session_user(db, token):
    return db.execute('select u.* from sessions s join users u on u.id=s.user_id '
                      'where s.token=? and s.expires>? and u.active=1', (token or '', time.time())).fetchone()


_cache = {}


def qhash(page, row, options):
    """题面任何一处改动都会换指纹，旧答案自动归为过期。"""
    text = json.dumps([page.get('title'), page.get('fixed'), page.get('ask'), row[1:], row[0].split('.')[-1], options],
                      ensure_ascii=False)
    return hashlib.sha1(text.encode()).hexdigest()[:12]


def packs():
    """读取 content/packs/*.json，文件没变就用缓存。"""
    files = sorted((DATA / 'content/packs').glob('*.json'))
    stamp = tuple((f.name, f.stat().st_mtime_ns) for f in files)
    if _cache.get('stamp') != stamp:
        loaded = {}
        for f in files:
            pack = json.loads(f.read_text(encoding='utf-8'))
            index = {}
            for page in pack['pages']:
                page['hashes'] = {}
                for row in page['rows']:
                    page['hashes'][row[0]] = h = qhash(page, row, page.get('options') or pack['options'])
                    index[row[0]] = (page, row, h)
            pack['index'] = index
            loaded[pack['id']] = pack
        _cache.update(stamp=stamp, packs=dict(sorted(loaded.items(), key=lambda kv: kv[1]['no'])))
    return _cache['packs']


def pack_state(db, pack):
    row = db.execute('select * from pack_state where pack=?', (pack['id'],)).fetchone()
    return {'locked': bool(row['locked'] if row else pack.get('locked')), 'due': row['due'] if row else ''}
