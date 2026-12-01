"""Narrow-strip guiding logic: aperture classification, placement hypotheses and scan planning.

术语
----
工卡 (work card)
    描述旧寻星镜的全部已知条件：几何、孔径、标准亮星站号、旧覆盖与原码、以及
    新一条扫描带的起站范围和长度。
原站 / 架子站 (mount station, ``i``)
    导星架自己的整数站号；架子只沿一条天区横线移动。
天图站 (sky station, ``s``)
    天图上的整数站号。标准亮星按天图站号给出。
摆位 (placement)
    一个整数移位与一种东西向的组合。架子原站 30 对应天图 ``anchor`` 站，
    方向 ``+1`` 表示正向（原站增大即天图站增大），``-1`` 表示反向。

整张只可能同一个整数移位、同一种方向，因此所有站共用一条映射：

    正向 d = +1:  s = i + (anchor - 30)
    反向 d = -1:  s = anchor + (30 - i) = 2*anchor - i

只按“实亮”和“实暗”两类硬证据排除候选；饱和站与没拍到的站留缺，不参与排除；
净光落在两段阈值之间的站留待核，同样不参与排除。
"""

from .photometry import measure
from .raster import SATURATION

DIRECTIONS = (1, -1)
DIRECTION_LABEL = {1: '正向（东行，原站增大天图站同步增大）',
                   -1: '反向（西行，原站增大天图站反而减小）'}
BRIGHT = 'bright'          # 实亮：净光达到亮标线
DARK = 'dark'              # 实暗：净光不高于暗标线，且孔径读数有效
PENDING = 'pending'        # 待核：净光介于两条标线之间，或读数无效但未饱和
MISSING = 'missing'        # 缺测：该站没有拍到
SATURATED = 'saturated'    # 饱和：孔径内出现饱和像素，读数留缺


# --------------------------------------------------------------------------- #
# 工卡解析
# --------------------------------------------------------------------------- #

def parse_workcard(value):
    """把外部 JSON 工卡校验为内部结构；数值口径全部显式固定。"""
    from image_lab.validation import Invalid, integer, number, object_value

    body = object_value(value, '导星工卡')

    def int_field(name, minimum, maximum=None):
        return integer(body.get(name), name, minimum, maximum)

    def num_field(name, minimum, maximum=None):
        return number(body.get(name), name, minimum, maximum)

    stations = body.get('standard_stars')
    if not isinstance(stations, list) or not stations:
        raise Invalid('标准亮星站号必须是非空整数列表。')
    standard_stars = sorted({integer(item, '标准亮星站号', 0) for item in stations})

    raw = body.get('raw_codes')
    if not isinstance(raw, dict) or not raw:
        raise Invalid('原片中心原码必须是以站号为键的对象。')
    raw_codes = {}
    for key, code in raw.items():
        station = integer(key, '原片站号', 0)
        raw_codes[station] = integer(code, f'第{station}站中心原码', 0, 65535)

    card = {
        'name': str(body.get('name') or '窄幅导星工卡'),
        # 几何：原站 i 的像素中心为 (slope*i + intercept_x, intercept_y)
        'slope': num_field('slope', 0.1),
        'intercept_x': num_field('intercept_x', -100000, 100000),
        'intercept_y': num_field('intercept_y', 0, 100000),
        'frame_width': int_field('frame_width', 32, 4096),
        'frame_height': int_field('frame_height', 32, 4096),
        'background': int_field('background', 0, 65535),
        # 孔径与天空环
        'radius': int_field('radius', 2, 45),
        'inner': int_field('inner', 3, 85),
        'outer': int_field('outer', 5, 110),
        # 旧覆盖（含端点）与原码
        'old_start': int_field('old_start', 0),
        'old_end': int_field('old_end', 0),
        'raw_codes': raw_codes,
        # 标准亮星（天图站号）
        'standard_stars': standard_stars,
        # 亮暗判定标线（净光 ADU）
        'bright_threshold': int_field('bright_threshold', 1),
        'dark_threshold': int_field('dark_threshold', 0),
        # 架子原站 30 对应的天图站候选区间（含端点）
        'anchor_start': int_field('anchor_start', 0),
        'anchor_end': int_field('anchor_end', 0),
        # 新扫描带
        'target_sky': int_field('target_sky', 0),
        'scan_min_start': int_field('scan_min_start', 0),
        'scan_max_start': int_field('scan_max_start', 0),
        'scan_length': int_field('scan_length', 1, 200),
    }
    if card['dark_threshold'] >= card['bright_threshold']:
        raise Invalid('暗标线必须低于亮标线。')
    if card['old_end'] < card['old_start']:
        raise Invalid('旧覆盖终点不能早于起点。')
    if card['anchor_end'] < card['anchor_start']:
        raise Invalid('原点候选区间终点不能早于起点。')
    if card['scan_max_start'] < card['scan_min_start']:
        raise Invalid('起站范围终点不能早于起点。')
    if card['inner'] < card['radius'] + 1 or card['outer'] < card['inner'] + 2:
        raise Invalid('天空环内边须离孔径至少 1 像素，环宽至少 2 像素。')
    unknown = set(raw_codes) - set(range(card['old_start'], card['old_end'] + 1))
    if unknown:
        raise Invalid(f'原码站号 {sorted(unknown)} 落在旧覆盖之外。')
    return card


def sample_workcard():
    """题面样卡：旧覆盖 20–40，288×64，孔径 2/4/6，标线 800/200。"""
    bright_mount = [23, 24, 25, 28, 29, 30, 31, 32, 35, 36, 37]
    raw_codes = {station: 1500 for station in bright_mount}
    for station in range(20, 41):
        raw_codes.setdefault(station, 500)
    return {
        'name': '样卡 · 旧寻星镜窄幅导星单',
        'slope': 6, 'intercept_x': 3, 'intercept_y': 30,
        'frame_width': 288, 'frame_height': 64, 'background': 500,
        'radius': 2, 'inner': 4, 'outer': 6,
        'old_start': 20, 'old_end': 40, 'raw_codes': raw_codes,
        'standard_stars': [23, 24, 25, 28, 29, 30, 31, 32, 35, 36, 37, 42, 43],
        'bright_threshold': 800, 'dark_threshold': 200,
        'anchor_start': 29, 'anchor_end': 31,
        'target_sky': 34,
        'scan_min_start': 17, 'scan_max_start': 35, 'scan_length': 11,
    }


# --------------------------------------------------------------------------- #
# 几何与窄幅合成
# --------------------------------------------------------------------------- #

def station_center(card, station):
    """原站 station 的像素中心 (x, y)。"""
    x = card['slope'] * station + card['intercept_x']
    return x, card['intercept_y']


def synthesize(card, covered, codes):
    """按工卡几何合成一张线性 16 位灰度窄幅。

    covered 为本次实际拍到的原站可迭代对象；codes 给出各站中心原码。
    星点按题意落在单像素中心，其余像素为统一背景；没拍到的站不绘星点。
    超出画幅或达到饱和线的像素按 16 位边界截断。
    """
    import numpy as np

    field = np.full((card['frame_height'], card['frame_width']),
                    card['background'], dtype=np.uint16)
    for station in covered:
        x, y = station_center(card, station)
        px, py = int(round(x)), int(round(y))
        if not (0 <= px < card['frame_width'] and 0 <= py < card['frame_height']):
            continue
        field[py, px] = min(int(codes.get(station, card['background'])), 65535)
    return field


def synthesize_old(card):
    """旧原片：只绘制给了中心原码的站；覆盖内缺码站视为没拍到，留缺不绘星。"""
    covered = [station for station in range(card['old_start'], card['old_end'] + 1)
               if station in card['raw_codes']]
    return synthesize(card, covered, card['raw_codes'])


# --------------------------------------------------------------------------- #
# 孔径测光与亮暗分类
# --------------------------------------------------------------------------- #

def _aperture(card):
    return {'x': 0, 'y': 0, 'radius': card['radius'],
            'inner': card['inner'], 'outer': card['outer']}


def read_station(field, card, station):
    """对一个原站做原孔径 + 天空环测光，返回分类与完整读数。"""
    x, y = station_center(card, station)
    px, py = int(round(x)), int(round(y))
    in_frame = 0 <= px < card['frame_width'] and 0 <= py < card['frame_height']
    if not in_frame:
        return {'station': station, 'class': MISSING, 'reason': '该站中心超出画幅',
                'net': None, 'sky': None, 'peak': None, 'source_pixels': 0,
                'sky_pixels': 0, 'saturated': 0}
    star = {**_aperture(card), 'id': f'station-{station}', 'x': x, 'y': y}
    facts = measure(field, star, [])
    # 题意口径：饱和与没拍到留缺；天空环有效即“孔径有证”，此时净光不高于暗标线
    # （含非正净光）判为实暗；只有天空采样本身不足等无口径情形才留待核。
    if facts['saturated']:
        label = SATURATED
    elif facts['sky'] is None or facts['reason'] == '孔径超出画幅':
        label = PENDING
    elif facts['net'] >= card['bright_threshold']:
        label = BRIGHT
    elif facts['net'] <= card['dark_threshold']:
        label = DARK
    else:
        label = PENDING
    return {'station': station, 'class': label, 'reason': facts['reason'],
            'net': facts['net'], 'sky': facts['sky'], 'peak': facts['peak'],
            'source_pixels': facts['source_pixels'], 'sky_pixels': facts['sky_pixels'],
            'saturated': facts['saturated']}


def classify_field(field, card, covered):
    """逐站测光，返回 {station: reading}，并汇总实亮/实暗/待核/缺测/饱和。"""
    readings = {}
    groups = {BRIGHT: [], DARK: [], PENDING: [], MISSING: [], SATURATED: []}
    for station in covered:
        reading = read_station(field, card, station)
        readings[station] = reading
        groups[reading['class']].append(station)
    for stations in groups.values():
        stations.sort()
    return readings, {key: list(value) for key, value in groups.items()}


def classify_old(card):
    """对旧原片测光并分类；覆盖内缺原码的站按没拍到留缺。"""
    field = synthesize_old(card)
    readings = {}
    groups = {BRIGHT: [], DARK: [], PENDING: [], MISSING: [], SATURATED: []}
    for station in range(card['old_start'], card['old_end'] + 1):
        if station not in card['raw_codes']:
            reading = {'station': station, 'class': MISSING, 'reason': '该站没有拍到，留缺',
                       'net': None, 'sky': None, 'peak': None, 'source_pixels': 0,
                       'sky_pixels': 0, 'saturated': 0}
        else:
            reading = read_station(field, card, station)
        readings[station] = reading
        groups[reading['class']].append(station)
    for stations in groups.values():
        stations.sort()
    return field, readings, groups


# --------------------------------------------------------------------------- #
# 摆位候选
# --------------------------------------------------------------------------- #

def sky_station(mount_station, anchor, direction):
    """架子原站在给定摆位下对应的天图站。"""
    if direction == 1:
        return mount_station + anchor - 30
    return 2 * anchor - mount_station


def mount_station(sky_station_value, anchor, direction):
    """天图站在给定摆位下对应的架子原站（sky_station 的逆映射）。"""
    if direction == 1:
        return sky_station_value - anchor + 30
    return 2 * anchor - sky_station_value


def candidate_placements(card):
    """枚举原点区间 × 两种方向的全部候选摆位。"""
    return [{'anchor': anchor, 'direction': direction}
            for anchor in range(card['anchor_start'], card['anchor_end'] + 1)
            for direction in DIRECTIONS]


def evaluate_placements(card, groups):
    """用旧片的实亮/实暗硬证据逐一排除候选；饱和与缺测不参与。"""
    standards = set(card['standard_stars'])
    bright, dark = set(groups[BRIGHT]), set(groups[DARK])
    results = []
    for placement in candidate_placements(card):
        anchor, direction = placement['anchor'], placement['direction']
        conflicts = []
        for station in sorted(bright):
            sky = sky_station(station, anchor, direction)
            if sky not in standards:
                conflicts.append({'station': station, 'sky': sky, 'observed': BRIGHT,
                                  'detail': '实亮站却对应不到任何标准亮星'})
        for station in sorted(dark):
            sky = sky_station(station, anchor, direction)
            if sky in standards:
                conflicts.append({'station': station, 'sky': sky, 'observed': DARK,
                                  'detail': '实暗站却对应到标准亮星'})
        results.append({**placement, 'compatible': not conflicts, 'conflicts': conflicts})
    compatible = [item for item in results if item['compatible']]
    return results, compatible


def summarize_origins(compatible):
    """从相容摆位里归纳共同原点与仍待定的方向。"""
    anchors = sorted({item['anchor'] for item in compatible})
    directions = sorted({item['direction'] for item in compatible})
    origin = anchors[0] if len(anchors) == 1 else None
    direction = directions[0] if len(directions) == 1 else None
    return {'anchors': anchors, 'directions': directions,
            'origin_anchor': origin, 'direction': direction}


# --------------------------------------------------------------------------- #
# 扫描带规划
# --------------------------------------------------------------------------- #

def strip_sky_range(start, length, anchor, direction):
    """一条扫描带在某摆位下覆盖的天图站区间。"""
    mount_end = start + length - 1
    sky_a = sky_station(start, anchor, direction)
    sky_b = sky_station(mount_end, anchor, direction)
    return min(sky_a, sky_b), max(sky_a, sky_b)


def _covers_target(card, start, anchor, direction):
    low, high = strip_sky_range(start, card['scan_length'], anchor, direction)
    return low <= card['target_sky'] <= high


def plan_scan(card, compatible):
    """在起站范围内评估每个起站：目标保证与方向鉴别能否兼得。

    目标保证：对每一个仍相容的摆位，目标天区都落在带回的天图区间内。
    方向鉴别：带回的某一原站在两种摆位下亮暗预言不同，回片即可对掉一种方向。
    """
    starts = list(range(card['scan_min_start'], card['scan_max_start'] + 1))
    standards = set(card['standard_stars'])
    target = card['target_sky']
    rows = []
    for start in starts:
        mount_end = start + card['scan_length'] - 1
        target_ok = all(_covers_target(card, start, item['anchor'], item['direction'])
                        for item in compatible)
        target_mounts = {}
        discriminators = []
        for mount in range(start, mount_end + 1):
            predicted = {}
            for item in compatible:
                sky = sky_station(mount, item['anchor'], item['direction'])
                predicted[(item['anchor'], item['direction'])] = sky in standards
            if len(set(predicted.values())) > 1:
                discriminators.append(mount)
            for item in compatible:
                if sky_station(mount, item['anchor'], item['direction']) == target:
                    target_mounts[f"{item['anchor']}/{item['direction']:+d}"] = mount
        rows.append({'start': start, 'end': mount_end, 'target_guaranteed': target_ok,
                     'discriminates_direction': bool(discriminators),
                     'discriminator_stations': discriminators,
                     'target_mount_by_placement': target_mounts})
    guarantee = [row['start'] for row in rows if row['target_guaranteed']]
    discriminating = [row['start'] for row in rows if row['discriminates_direction']]
    both = [row['start'] for row in rows
            if row['target_guaranteed'] and row['discriminates_direction']]
    chosen = choose_start(card, guarantee, discriminating)
    return {'starts': rows, 'guarantee_starts': guarantee,
            'discriminating_starts': discriminating, 'both_starts': both,
            'chosen_start': chosen, 'target_sky': target}


def choose_start(card, guarantee, discriminating):
    """定一个真起站：能兼得取交集；兼不得时优先保目标，并说明风险。"""
    overlap = sorted(set(guarantee) & set(discriminating))
    if overlap:
        return {'start': _centered(overlap), 'mode': 'both',
                'commitment': '目标天区保证入片，且回片可凭同一张确定原方向。',
                'risk': None}
    if guarantee:
        return {'start': _centered(guarantee), 'mode': 'target_only',
                'commitment': '无论实际是哪种相容摆位，目标天区都保证拍入这条窄幅。',
                'risk': '这条带回的亮暗格局对所有相容摆位完全一致，无法仅凭它确定东西向；方向继续留待证。'}
    if discriminating:
        return {'start': _centered(discriminating), 'mode': 'direction_only',
                'commitment': '回片可确定原方向。',
                'risk': '无法保证目标天区入片：至少一种相容摆位下目标落在扫描带之外。'}
    return {'start': None, 'mode': 'none',
            'commitment': None,
            'risk': '起站范围内既不能保证目标入片，也没有可鉴别方向的站。'}


def _centered(values):
    """从可行起站里选离区间中心最近的一个，使两侧余量尽量均衡。"""
    values = sorted(values)
    middle = (values[0] + values[-1]) / 2
    return min(values, key=lambda value: (abs(value - middle), value))


# --------------------------------------------------------------------------- #
# 独立回片核验
# --------------------------------------------------------------------------- #

def analyze_return(card, compatible, field, covered):
    """读普通导入的独立回片，用全部实亮/实暗共同排除原摆位，并查目标位置。

    与接单时的估计严格分开：这里只认回片自己的有效孔径读数。
    证据与某候选全部相斥（任一硬证据对不上）即排除；所有候选都被排掉则退片。
    """
    readings, groups = classify_field(field, card, covered)
    standards = set(card['standard_stars'])
    bright, dark = set(groups[BRIGHT]), set(groups[DARK])
    checked = []
    for placement in compatible:
        anchor, direction = placement['anchor'], placement['direction']
        conflicts = []
        for station in sorted(bright):
            sky = sky_station(station, anchor, direction)
            if sky not in standards:
                conflicts.append({'station': station, 'sky': sky, 'observed': BRIGHT,
                                  'detail': '回片实亮站对不到标准亮星'})
        for station in sorted(dark):
            sky = sky_station(station, anchor, direction)
            if sky in standards:
                conflicts.append({'station': station, 'sky': sky, 'observed': DARK,
                                  'detail': '回片实暗站却压在标准亮星上'})
        checked.append({**placement, 'compatible': not conflicts, 'conflicts': conflicts})
    survivors = [item for item in checked if item['compatible']]
    rejected = [item for item in checked if not item['compatible']]

    target = card['target_sky']
    target_checks = []
    for placement in survivors:
        mount = mount_station(target, placement['anchor'], placement['direction'])
        in_strip = mount in readings
        reading = readings.get(mount)
        target_checks.append({'anchor': placement['anchor'], 'direction': placement['direction'],
                              'mount_station': mount, 'in_strip': in_strip,
                              'class': reading['class'] if reading else MISSING,
                              'net': reading['net'] if reading else None,
                              'reason': reading['reason'] if reading else '该站不在回片覆盖内'})

    if not compatible:
        verdict = 'rejected'
        note = '接单时已无任何相容摆位，回片按规程直接退片，请先复核工卡与旧原片。'
    elif not survivors:
        verdict = 'rejected'
        note = '回片的硬证据与接单时保留的全部候选摆位相斥，按规程退片。'
    elif len(survivors) == 1:
        verdict = 'resolved'
        note = '回片排除了其余摆位，原点与方向就此认定。'
    else:
        verdict = 'pending'
        note = '回片与多个摆位仍同时相容，方向继续留待证。'
    return {'readings': readings, 'groups': groups, 'candidates': checked,
            'survivors': survivors, 'rejected': rejected,
            'target_checks': target_checks, 'verdict': verdict, 'note': note}


# --------------------------------------------------------------------------- #
# 一次完整分析（旧片 → 候选 → 规划）
# --------------------------------------------------------------------------- #

def analyze_workcard(card):
    """旧原片测光分类、候选排除与扫描带规划的完整流水线。"""
    field, readings, groups = classify_old(card)
    candidates, compatible = evaluate_placements(card, groups)
    origins = summarize_origins(compatible)
    plan = plan_scan(card, compatible) if compatible else None
    return {'field': field, 'readings': readings, 'groups': groups,
            'candidates': candidates, 'compatible': compatible,
            'origins': origins, 'plan': plan}
