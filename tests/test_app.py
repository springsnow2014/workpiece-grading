"""端到端：账号、权限、答题、提交、结论、投票、导出、导入。用虚构题目，不依赖正式数据。"""
import io
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.cookiejar import CookieJar
from pathlib import Path

TMP = tempfile.mkdtemp()
os.environ['DATA_DIR'] = TMP
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'app'))
import server   # noqa: E402
import stats    # noqa: E402
import store    # noqa: E402
from openpyxl import load_workbook   # noqa: E402


def make_pack(pid, no, **more):
    pack = dict(id=pid, no=no, title=pid, intro=[], options=['D1', 'D2', '没做过'], est_minutes=5, files=[f'{pid}.jpg'],
                pages=[dict(id=f'{pid}-1', section='甲', title='页', fixed=[], legacy_key='页',
                            rows=[[f'{pid}.a', '', '一', ''], [f'{pid}.b', '', '二', '']])], **more)
    folder = Path(TMP) / 'content/packs'
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f'{pid}.json').write_text(json.dumps(pack), encoding='utf-8')
    img = Path(TMP) / 'content/img'
    img.mkdir(exist_ok=True)
    (img / f'{pid}.jpg').write_bytes(b'x')


class Client:
    def __init__(self, base):
        self.base = base
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))

    def call(self, path, body=None, header=True):
        request = urllib.request.Request(self.base + path, data=None if body is None else json.dumps(body).encode(),
                                         headers={'X-App': '1'} if header else {})
        try:
            with self.opener.open(request) as r:
                data = r.read()
                return r.status, json.loads(data) if r.headers['Content-Type'].startswith('application/json') else data
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())


class AppTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        make_pack('p1', 1, legacy='A1.0')
        make_pack('p2', 2, locked=True)
        people = [['admin', '管理员', 'admin'], ['zhang', '总监', 'director']] + [[f'gy{i}', f'工艺师{i}', 'engineer'] for i in range(1, 6)]
        (Path(TMP) / 'accounts.json').write_text(json.dumps(people), encoding='utf-8')
        path = store.seed()
        cls.passwords = {line.split('\t')[0]: line.split('\t')[3] for line in path.read_text(encoding='utf-8').splitlines()[1:]}
        cls.server = server.ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f'http://127.0.0.1:{cls.server.server_address[1]}'

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def login(self, who):
        c = Client(self.base)
        password = self.passwords[who]
        status, me = c.call('/api/login', {'login': who, 'password': password})
        self.assertEqual(status, 200, me)
        if me['mustChange']:
            self.assertEqual(c.call('/api/packs')[0], 403)
            self.assertEqual(c.call('/api/password', {'old': password, 'new': password + 'new1'})[0], 200)
            self.passwords[who] = password + 'new1'
            return self.login(who)
        return c

    def test_flow(self):
        anon = Client(self.base)
        self.assertEqual(anon.call('/api/packs')[0], 401)
        self.assertEqual(anon.call('/img/p1.jpg')[0], 401)
        self.assertEqual(anon.call('/api/login', {'login': 'gy1', 'password': 'x'})[0], 401)
        self.assertEqual(anon.call('/api/login', {'login': 'gy1', 'password': 'x'}, header=False)[0], 403)

        admin, boss = self.login('admin'), self.login('zhang')
        people = [self.login(f'gy{i}') for i in range(1, 6)] + [boss]   # 总监也答题，合计 6 人
        one = people[0]
        # 权限
        self.assertEqual(one.call('/api/results')[0], 403)
        self.assertEqual(one.call('/api/export')[0], 403)
        self.assertEqual(boss.call('/api/users')[0], 403)
        self.assertEqual(one.call('/api/pack/p2')[0], 403)
        self.assertEqual(one.call('/api/overview')[0], 403)
        # 总监能看统计，但管不了账号、退回、导入，也看不到锁住的套题
        self.assertEqual(boss.call('/api/overview')[0], 200)
        self.assertEqual(boss.call('/api/export')[0], 200)
        self.assertEqual(boss.call('/api/return', {'user': 1, 'pack': 'p1'})[0], 403)
        self.assertEqual(boss.call('/api/import', {'user': 1, 'data': {}})[0], 403)
        self.assertEqual(boss.call('/api/pack/p2')[0], 403)
        self.assertEqual(boss.call('/img/p2.jpg')[0], 403)
        self.assertEqual({r['pack'] for r in boss.call('/api/results')[1]}, {'p1'})
        self.assertEqual(one.call('/img/p2.jpg')[0], 403)
        self.assertEqual(one.call('/img/p1.jpg')[0], 200)
        self.assertEqual(one.call('/img/../db.sqlite')[0], 403)
        self.assertEqual(one.call('/api/answer', {'pack': 'p1', 'qid': 'p1.a', 'value': 'D9'})[0], 400)
        self.assertEqual(one.call('/api/submit', {'pack': 'p1'})[0], 400)

        # 6 人：a 题 5 人 D1、1 人 D2 -> 锁定；b 题 4 比 2 -> 接近一致
        for i, c in enumerate(people):
            for qid, value in (('p1.a', 'D1' if i < 5 else 'D2'), ('p1.b', 'D1' if i < 4 else 'D2')):
                self.assertEqual(c.call('/api/answer', {'pack': 'p1', 'qid': qid, 'value': value})[0], 200)
            if i == 5:
                states = {r['qid']: r['state'] for r in boss.call('/api/results')[1]}
                self.assertEqual(states['p1.a'], '未收齐')
            self.assertEqual(c.call('/api/submit', {'pack': 'p1'})[0], 200)
        self.assertEqual(one.call('/api/answer', {'pack': 'p1', 'qid': 'p1.a', 'value': 'D2'})[0], 409)
        rows = {r['qid']: r for r in boss.call('/api/results')[1]}
        self.assertEqual((rows['p1.a']['state'], rows['p1.a']['level']), ('锁定', 'D1'))
        self.assertEqual(rows['p1.b']['state'], '接近一致')

        # 投票与结论
        self.assertEqual(one.call('/api/vote', {'qid': 'p1.b', 'value': 'D1'})[0], 400)
        boss.call('/api/open-vote', {'qids': ['p1.b'], 'open': True})
        item = one.call('/api/meeting')[1][0]
        self.assertNotIn('dist', item)
        self.assertEqual(one.call('/api/vote', {'qid': 'p1.b', 'value': 'D1'})[0], 200)
        self.assertEqual(boss.call('/api/meeting')[1][0]['tally'], {'D1': 1})
        self.assertEqual(boss.call('/api/conclude', {'qid': 'p1.b', 'value': 'D1', 'note': '会上定'})[0], 200)

        # 审题
        self.assertEqual(one.call('/api/review', {'pack': 'p1', 'page': 'p1-1', 'verdict': '要修改'})[0], 403)
        self.assertEqual(boss.call('/api/review', {'pack': 'p1', 'page': 'p1-1', 'verdict': '要修改', 'text': '缺细牙'})[0], 200)
        self.assertEqual(boss.call('/api/reviews')[1]['items'][0]['text'], '缺细牙')
        self.assertNotIn('reviews', one.call('/api/pack/p1')[1])

        # 导出
        status, data = admin.call('/api/export')
        self.assertEqual(status, 200)
        final = list(load_workbook(io.BytesIO(data))['结论表'].values)
        self.assertEqual([r[6] for r in final[1:]], ['D1', 'D1'])

        # 退回后可改；题面改动后旧答案不再计入
        user = next(u for u in admin.call('/api/users')[1] if u['login'] == 'gy1')
        admin.call('/api/return', {'user': user['id'], 'pack': 'p1'})
        self.assertEqual(one.call('/api/answer', {'pack': 'p1', 'qid': 'p1.a', 'value': 'D2'})[0], 200)
        # 导入旧结果
        r = admin.call('/api/import', {'user': user['id'], 'data': {'batch': 'A1.0', 'answers': {'p1.a': 'D2', 'zz': 'D1'}}})
        self.assertEqual(r, (200, {'count': 1, 'left': 0}))      # b 题原来答过，已齐，自动提交
        self.assertEqual(one.call('/api/answer', {'pack': 'p1', 'qid': 'p1.a', 'value': 'D1'})[0], 409)

        pack = json.loads((Path(TMP) / 'content/packs/p1.json').read_text())
        pack['pages'][0]['rows'][0][2] = '改过的一'
        (Path(TMP) / 'content/packs/p1.json').write_text(json.dumps(pack))
        self.assertNotIn('p1.a', one.call('/api/pack/p1')[1]['answers'])
        server.backup()
        self.assertTrue(list((Path(TMP) / 'backups').glob('db-*.sqlite')))

    def test_verdict(self):
        self.assertEqual(stats.verdict(['D2'] * 5 + ['D3']), ('锁定', 'D2'))
        self.assertEqual(stats.verdict(['D2'] * 4 + ['D3'] * 2), ('接近一致', 'D2'))
        self.assertEqual(stats.verdict(['D2'] * 4 + ['没做过'] * 2)[0], '暂定')
        self.assertEqual(stats.verdict(['D2'] * 5, flags=1), ('锁定', 'D2'))
        self.assertEqual(stats.verdict(['D2'] * 4, flags=2)[0], '题目存疑')
        self.assertEqual(stats.verdict(['D2'] * 5)[0], '未收齐')


if __name__ == '__main__':
    unittest.main()
