"""Manual sanity check for the guiding engine (not part of the shipped package)."""

import sys

sys.path.insert(0, '/opt/pointwise-env/site-packages')
sys.path.insert(0, '/workspace')

from astro.guiding import (BRIGHT, DARK, MISSING, PENDING, SATURATED,
                           analyze_return, analyze_workcard, parse_workcard,
                           sample_workcard, synthesize)

card = parse_workcard(sample_workcard())
result = analyze_workcard(card)
groups = result['groups']
print('bright:', groups[BRIGHT])
print('dark  :', groups[DARK])
print('pending:', groups[PENDING], 'missing:', groups[MISSING], 'saturated:', groups[SATURATED])
r23 = result['readings'][23]
r26 = result['readings'][26]
print('station23:', r23['class'], 'net=', r23['net'], 'sky=', r23['sky'],
      'peak=', r23['peak'], 'spx=', r23['source_pixels'], 'kpx=', r23['sky_pixels'])
print('station26:', r26['class'], 'net=', r26['net'], 'sky=', r26['sky'], 'peak=', r26['peak'])
print()
for candidate in result['candidates']:
    shown = [(item['station'], item['sky']) for item in candidate['conflicts']][:4]
    print(candidate['anchor'], candidate['direction'],
          'OK' if candidate['compatible'] else 'X', shown,
          '...' if len(candidate['conflicts']) > 4 else '')
print()
print('origins:', result['origins'])
plan = result['plan']
print('guarantee starts:', plan['guarantee_starts'])
print('discriminating starts:', plan['discriminating_starts'])
print('both:', plan['both_starts'])
print('chosen:', plan['chosen_start'])
for row in plan['starts']:
    if row['start'] in (17, 24, 25, 26, 28, 32, 35):
        print(row['start'], 'target_ok=', row['target_guaranteed'],
              'disc=', row['discriminates_direction'],
              row['discriminator_stations'], row['target_mount_by_placement'])

print()
print('--- return film simulation, chosen start', plan['chosen_start']['start'], '---')
start = plan['chosen_start']['start']
length = card['scan_length']
covered = list(range(start, start + length))
# 回片同一架、坐标不变：按正向真实摆位 k=30 造一张回片（站 34 处无大亮星）
codes = {}
for mount in covered:
    sky = mount  # k=30, d=+1 -> sky == mount
    codes[mount] = 1500 if sky in set(card['standard_stars']) else 500
field = synthesize(card, covered, codes)
ret = analyze_return(card, result['compatible'], field, covered)
print('verdict:', ret['verdict'], ret['note'])
for candidate in ret['candidates']:
    print(' candidate', candidate['anchor'], candidate['direction'],
          'survives' if candidate['compatible'] else 'rejected',
          [(c['station'], c['sky']) for c in candidate['conflicts']][:3])
print('target checks:', ret['target_checks'])
print('return groups:', {k: v for k, v in ret['groups'].items() if v})
