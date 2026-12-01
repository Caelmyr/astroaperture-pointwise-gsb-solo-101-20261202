"""End-to-end HTTP checks for the guiding desk (run with -I from a clean dir)."""

import io
import sys
from pathlib import Path

sys.path.insert(0, '/opt/pointwise-env/site-packages')
sys.path.insert(0, '/workspace')

from astro.guiding import sample_workcard, sky_station, synthesize
from astro.web import create_app

app = create_app(Path('/tmp/guide-e2e-data'))
client = app.test_client()


def check(label, condition, detail=''):
    status = 'PASS' if condition else 'FAIL'
    print(f'[{status}] {label} {detail}')
    if not condition:
        raise SystemExit(1)


# 1. 页面与样卡
check('guide desk html', client.get('/astro/guide/').status_code == 200)
check('guide.css served', client.get('/static/guide.css').status_code == 200)
check('guide.js served', client.get('/static/guide.js').status_code == 200)
sample = client.get('/astro/guide/sample').get_json()
check('sample payload', sample['scan_length'] == 11 and sample['target_sky'] == 34)

# 2. 建工卡
created = client.post('/astro/guide/cards', json=sample)
check('create card', created.status_code == 201, str(created.status_code))
card = created.get_json()
check('old film png', client.get(f"/astro/guide/cards/{card['id']}/old.png").status_code == 200)
check('old source png download',
      client.get(f"/astro/guide/cards/{card['id']}/old-source.png").status_code == 200)
check('bright stations', card['old_groups']['bright'] ==
      [23, 24, 25, 28, 29, 30, 31, 32, 35, 36, 37])
check('dark stations', card['old_groups']['dark'] ==
      [20, 21, 22, 26, 27, 33, 34, 38, 39, 40])
check('only anchor 30 survives',
      [c['anchor'] for c in card['compatible']] == [30, 30])
check('directions both pending', sorted(card['origins']['directions']) == [-1, 1])
check('origin anchor fixed', card['origins']['origin_anchor'] == 30)
plan = card['plan']
check('guarantee starts 24-26', plan['guarantee_starts'] == [24, 25, 26])
check('no both', plan['both_starts'] == [])
check('chosen start 25 target_only',
      plan['chosen_start']['start'] == 25 and plan['chosen_start']['mode'] == 'target_only')

# 3. 签发推荐拍摄单
signed = client.post(f"/astro/guide/cards/{card['id']}/sheet", json={'start': 25})
check('sign sheet', signed.status_code == 201, str(signed.status_code))
check('sheet content', signed.get_json()['sheet']['end'] == 35)

# 非法起站拒签
bad = client.post(f"/astro/guide/cards/{card['id']}/sheet", json={'start': 28})
check('reject infeasible start', bad.status_code == 400, str(bad.status_code))
# 可鉴别方向但不保证目标的起站允许改签，并带风险
alt = client.post(f"/astro/guide/cards/{card['id']}/sheet", json={'start': 32})
check('allow discriminating-only resign', alt.status_code == 201, str(alt.status_code))
check('resign keeps risk note', bool(alt.get_json()['sheet']['risk']))
# 恢复推荐单
client.post(f"/astro/guide/cards/{card['id']}/sheet", json={'start': 25})

# 4. 回片：同架坐标，按真实正向（anchor30,+1）造 25-35 回片
work = card['workcard']
covered = list(range(25, 36))
codes = {mount: 1500 if sky_station(mount, 30, 1) in set(work['standard_stars']) else 500
         for mount in covered}
field = synthesize(work, covered, codes)
from astro import raster
png = raster.png(field)
upload = client.post(f"/astro/guide/cards/{card['id']}/returns",
                     data={'image': (io.BytesIO(png), 'return-25-35.png'),
                           'covered': ' '.join(map(str, covered))},
                     content_type='multipart/form-data')
check('return upload', upload.status_code == 201, str(upload.status_code))
body = upload.get_json()
entry = body['return']
check('return verdict pending (symmetry)', entry['verdict'] == 'pending', entry['verdict'])
check('two candidates survive', len(entry['survivors']) == 2)
targets = {(t['anchor'], t['direction']): t for t in entry['target_checks']}
check('target at mount 34 forward', targets[(30, 1)]['mount_station'] == 34
      and targets[(30, 1)]['class'] == 'dark')
check('target at mount 26 reverse', targets[(30, -1)]['mount_station'] == 26
      and targets[(30, -1)]['class'] == 'dark')

# 5. 退片场景：站26在两摆位下分别对应天图26与34，都不是标准星；把它弄成实亮则两候选皆相斥
codes_bad = dict(codes)
codes_bad[26] = 1500
field_bad = synthesize(work, covered, codes_bad)
png_bad = raster.png(field_bad)
reject = client.post(f"/astro/guide/cards/{card['id']}/returns",
                     data={'image': (io.BytesIO(png_bad), 'contradiction.png'),
                           'covered': ' '.join(map(str, covered))},
                     content_type='multipart/form-data')
check('contradiction upload', reject.status_code == 201)
check('rejected verdict', reject.get_json()['return']['verdict'] == 'rejected')

# 6. 方向可解场景：把鉴别带（起站32，覆盖32-42）按正向造回片，42为亮星
cover_disc = list(range(32, 43))
codes_disc = {mount: 1500 if sky_station(mount, 30, 1) in set(work['standard_stars']) else 500
              for mount in cover_disc}
field_disc = synthesize(work, cover_disc, codes_disc)
png_disc = raster.png(field_disc)
resolved = client.post(f"/astro/guide/cards/{card['id']}/returns",
                       data={'image': (io.BytesIO(png_disc), 'disc-32-42.png'),
                             'covered': ' '.join(map(str, cover_disc))},
                       content_type='multipart/form-data')
check('discriminating upload', resolved.status_code == 201)
rv = resolved.get_json()['return']
check('direction resolved +1', rv['verdict'] == 'resolved'
      and rv['survivors'][0]['direction'] == 1, rv['verdict'])

# 7. 列表与持久化
listing = client.get('/astro/guide/cards').get_json()
check('listing', len(listing) == 1 and listing[0]['chosen_start'] == 25)
reopened = client.get(f"/astro/guide/cards/{card['id']}").get_json()
check('persisted returns', len(reopened['returns']) == 3)
check('ordinary photometry untouched', client.get('/astro/health').get_json()['status'] == 'ready')
print('ALL E2E CHECKS PASSED')
