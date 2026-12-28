"""定结论、进度、导出、旧答卷导入。"""
import io
import json
import time
from collections import Counter

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from store import DATA, pack_state, packs

PANEL = 6        # 应答人数
NEED = 5         # 锁定所需一致人数
NEAR = 4
NONE = '没做过'


def verdict(values, flags=0):
    """values：已提交工艺师的有效答案（不含标存疑的）。返回 (结论, 锁定值)。"""
    if flags >= 2:
        return '题目存疑', ''
    if len(values) + flags < PANEL:
        return '未收齐', ''
    if values.count(NONE) >= 2:
        return '暂定', ''
    top, n = Counter(values).most_common(1)[0] if values else ('', 0)
    if top != NONE and n >= NEED:
        return '锁定', top
    if top != NONE and n >= NEAR:
        return '接近一致', top
    return '上会讨论', ''


def engineers(db):
    return db.execute("select * from users where role in ('engineer','director') and active=1 order by login").fetchall()


def progress(db, user_id, pack):
    done = sum(1 for r in db.execute('select qid,qhash,value,flag from answers where user_id=? and pack=?',
                                     (user_id, pack['id']))
               if r['qid'] in pack['index'] and pack['index'][r['qid']][2] == r['qhash'] and (r['value'] or r['flag']))
    submitted = db.execute('select submitted from submissions where user_id=? and pack=?', (user_id, pack['id'])).fetchone()
    return {'done': done, 'total': len(pack['index']), 'submitted': submitted['submitted'] if submitted else None}


def missing(db, user_id, pack):
    """必答题里还有几题没答（文字题选填）。"""
    got = {r['qid']: r['qhash'] for r in db.execute("select qid,qhash from answers where user_id=? and pack=? and (value<>'' or flag<>'')",
                                                    (user_id, pack['id']))}
    return sum(page.get('type') != 'text' and got.get(qid) != h for qid, (page, _, h) in pack['index'].items())


def answers_by_question(db, pack):
    """只取已提交且题面没改过的答案。"""
    out = {}
    for r in db.execute("select a.*,u.name from answers a join users u on u.id=a.user_id and u.role in ('engineer','director') and u.active=1 "
                        'join submissions s on s.user_id=a.user_id and s.pack=a.pack where a.pack=? order by u.login', (pack['id'],)):
        q = pack['index'].get(r['qid'])
        if q and q[2] == r['qhash']:
            out.setdefault(r['qid'], []).append(r)
    return out


def results(db, pack):
    """每题一行：分布、结论、各人答案。复查题不单独定结论。"""
    by_q = answers_by_question(db, pack)
    meet = {r['qid']: r for r in db.execute('select * from meeting')}
    out = []
    for qid, (page, row, h) in pack['index'].items():
        if page.get('repeat') or page.get('type') == 'text':
            continue
        got = by_q.get(qid, [])
        values = [a['value'] for a in got if not a['flag'] and a['value']]
        flags = [f"{a['name']}：{a['flag']}" for a in got if a['flag']]
        state, level = verdict(values, len(flags))
        m = meet.get(qid)
        valid = m and m['qhash'] == h
        out.append(dict(qid=qid, pack=pack['id'], section=page['section'], title=page['title'], group=row[1], label=row[2],
                        hint=row[3], state=state, level=level, dist=dict(Counter(values)), flags=flags,
                        answers={a['name']: a['value'] for a in got}, options=row[4] if len(row) > 4 else page.get('options') or pack['options'],
                        open=bool(m and m['open']), conclusion=m['conclusion'] if valid else '',
                        note=m['note'] if valid else ''))
    return out


def consistency(db):
    """同一人原题与复查题是否一致。"""
    out = []
    for u in engineers(db):
        same = total = 0
        got = {r['qid']: r['value'] for r in db.execute('select qid,value from answers where user_id=?', (u['id'],))}
        for pack in packs().values():
            for qid in pack['index']:
                if qid.endswith('~r') and got.get(qid) and got.get(qid[:-2]):
                    total += 1
                    same += got[qid] == got[qid[:-2]]
        out.append(dict(name=u['name'], same=same, total=total))
    return out


def sheet(wb, title, rows, widths):
    ws = wb.create_sheet(title[:31])
    for row in rows:
        ws.append(row)
    for row in ws.iter_rows():
        for cell in row:
            if cell.data_type == 'f':  # 填写内容一律当文字，不当公式
                cell.data_type = 's'
            cell.alignment = Alignment(wrap_text=True, vertical='top')
    for cell in ws[1]:
        cell.font = Font(bold=True)
        cell.fill = PatternFill('solid', fgColor='D9E2F3')
    for i, width in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = width
    ws.freeze_panes = 'A2'


def snapshot(db, keep):
    """返回 (当前, 上一次)；keep 时把当前全部原始答案存一份。"""
    folder = DATA / 'snapshots'
    folder.mkdir(exist_ok=True)
    older = sorted(folder.glob('*.json'))
    previous = json.loads(older[-1].read_text(encoding='utf-8')) if older else {}
    current = {f"{r['login']}|{r['qid']}": [r['value'], r['flag']] for r in
               db.execute('select u.login,a.qid,a.value,a.flag from answers a join users u on u.id=a.user_id')}
    if keep:
        (folder / f"{time.strftime('%Y%m%d-%H%M%S')}-{time.time_ns() % 10**6:06d}.json").write_text(
            json.dumps(current, ensure_ascii=False), encoding='utf-8')
    return current, previous


def export_xlsx(db, chosen, keep=True):
    """chosen：导出哪些套题；keep：是否更新“上次导出”的对比基准。"""
    names = [u['name'] for u in engineers(db)]
    head = ['题包', '部分', '页', '情形', '条件', *names, '结论', '锁定答案', '会上结论', '会上说明', '存疑']
    widths = [16, 14, 22, 24, 30, *[9] * len(names), 12, 10, 10, 30, 30]
    rows, todo, final = [head], [head], [['题号', '题包', '部分', '页', '情形', '条件', '定级', '依据']]
    for pack in chosen:
        for r in results(db, pack):
            line = [pack['title'], r['section'], r['title'], f"{r['group']} {r['label']}".strip(), r['hint'],
                    *[r['answers'].get(n, '') for n in names], r['state'], r['level'] if r['state'] == '锁定' else '',
                    r['conclusion'], r['note'], '\n'.join(r['flags'])]
            rows.append(line)
            if r['state'] not in ('锁定', '未收齐') and not r['conclusion']:
                todo.append(line)
            level = r['conclusion'] or (r['level'] if r['state'] == '锁定' else '')
            if level:
                final.append([r['qid'], pack['title'], r['section'], r['title'], f"{r['group']} {r['label']}".strip(),
                              r['hint'], level, '会上结论' if r['conclusion'] else f'{NEED}/{PANEL} 一致'])
    current, previous = snapshot(db, keep)
    changes = [['账号', '题号', '上次答案', '上次存疑', '本次答案', '本次存疑']]
    for key in sorted(set(current) | set(previous)):
        if current.get(key) != previous.get(key):
            changes.append([*key.split('|', 1), *previous.get(key, ['', '']), *current.get(key, ['', ''])])
    notes = [['姓名', '题包', '页', '原因', '备注']]
    for r in db.execute('select u.name,n.* from notes n join users u on u.id=n.user_id order by n.pack,n.page'):
        reasons = '、'.join(json.loads(r['reasons']))
        if reasons or r['text']:
            notes.append([r['name'], r['pack'], r['page'], reasons, r['text']])
    wb = Workbook()
    wb.remove(wb.active)
    sheet(wb, '全部题目', rows, widths)
    sheet(wb, '上会清单', todo, widths)
    sheet(wb, '结论表', final, [16, 18, 14, 22, 30, 30, 8, 14])
    sheet(wb, '备注和原因', notes, [10, 8, 24, 24, 60])
    sheet(wb, '与上次导出的变化', changes, [8, 22, 10, 30, 10, 30])
    sheet(wb, '前后一致性', [['姓名', '复查题一致数', '复查题总数']] +
          [[c['name'], c['same'], c['total']] for c in consistency(db)], [12, 14, 14])
    titles = {(p['id'], g['id']): (p['title'], g['title']) for p in packs().values() for g in p['pages']}
    sheet(wb, '审题意见', [['题包', '页', '意见', '说明', '谁']] +
          [[*titles.get((r['pack'], r['page']), (r['pack'], r['page'])), r['verdict'], r['text'], r['name']] for r in
           db.execute('select r.*,u.name from reviews r join users u on u.id=r.user_id order by pack,page')], [18, 28, 12, 60, 10])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def import_old(db, user_id, data):
    """导入离线网页导出的结果文件（第一批 A1.0、第二批 B2.1）。必答题全齐就直接算已提交。返回 (导入条数, 还缺几题)。"""
    pack = next((p for p in packs().values() if p.get('legacy') == data.get('batch')), None)
    if not pack or not isinstance(data.get('answers'), dict):
        raise ValueError('不是可识别的结果文件')
    if db.execute('select 1 from submissions where user_id=? and pack=?', (user_id, pack['id'])).fetchone():
        raise ValueError('这个人这套题已经提交，先退回再导入')
    answers = {**data['answers'], **data.get('customer', {})}
    count = 0
    for qid, value in answers.items():
        if qid in pack['index'] and str(value).strip():
            db.execute('insert or replace into answers values(?,?,?,?,?,?,?)',
                       (user_id, qid, pack['id'], str(value)[:2000], '', pack['index'][qid][2], time.time()))
            count += 1
    for page in pack['pages']:
        key = page.get('legacy_key')
        text, reasons = data.get('notes', {}).get(key, ''), data.get('reasons', {}).get(key, [])
        if key and (text or reasons):
            db.execute('insert or replace into notes values(?,?,?,?,?)',
                       (user_id, pack['id'], page['id'], str(text)[:4000], json.dumps(reasons, ensure_ascii=False)))
    left = missing(db, user_id, pack)
    if not left:
        db.execute('insert into submissions values(?,?,?)', (user_id, pack['id'], time.time()))
    return count, left
