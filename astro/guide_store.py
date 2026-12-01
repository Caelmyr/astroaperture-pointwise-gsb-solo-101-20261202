"""Persistent storage for guiding work cards, signed scan sheets and return films."""

import json
from hashlib import sha256
from pathlib import Path
from shutil import rmtree
from threading import RLock
from uuid import uuid4

from image_lab.validation import Invalid, identifier, integer, text, timestamp

from . import guiding, raster


def read(path):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        raise Invalid('找不到这份导星记录。') from None


def write(path, value):
    pending = path.with_name('.' + path.name + '-' + uuid4().hex)
    try:
        pending.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False), encoding='utf-8')
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)


def serialize_readings(readings):
    """读数键以字符串站号存储，保证 JSON 可读。"""
    return {str(station): reading for station, reading in sorted(readings.items())}


class GuideStore:
    """每个工卡一个目录，旧原片、拍摄单与回片各自不可变留档。"""

    def __init__(self, root):
        self.root = Path(root) / 'guiding'
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock = RLock()

    def directory(self, key):
        return self.root / identifier(key)

    def list_cards(self):
        records = (read(path) for path in self.root.glob('[0-9a-f]*/card.json'))
        summary = []
        for record in records:
            chosen = record['plan']['chosen_start']['start'] if record.get('plan') else None
            summary.append({'id': record['id'], 'name': record['name'], 'created': record['created'],
                            'origin_anchor': record.get('origins', {}).get('origin_anchor'),
                            'direction': record.get('direction'),
                            'chosen_start': chosen, 'state': record['state']})
        return sorted(summary, key=lambda item: item['created'], reverse=True)

    def open_card(self, key):
        return read(self.directory(key) / 'card.json')

    def create_card(self, payload):
        card = guiding.parse_workcard(payload)
        analysis = guiding.analyze_workcard(card)
        key = uuid4().hex
        directory = self.root / ('.' + key)
        directory.mkdir()
        try:
            (directory / 'old_source.png').write_bytes(raster.png(analysis['field']))
            record = {
                'id': key, 'name': text(card['name'], '工卡名称', 84, False),
                'created': timestamp(), 'state': 'analyzed',
                'workcard': card,
                'old_source_sha256': None,
                'old_groups': analysis['groups'],
                'old_readings': serialize_readings(analysis['readings']),
                'candidates': analysis['candidates'],
                'compatible': analysis['compatible'],
                'origins': analysis['origins'],
                'plan': analysis['plan'],
                'sheet': None,
                'returns': [],
            }
            raw = (directory / 'old_source.png').read_bytes()
            record['old_source_sha256'] = sha256(raw).hexdigest()
            write(directory / 'card.json', record)
            directory.rename(self.directory(key))
        finally:
            if directory.exists():
                rmtree(directory)
        return self.open_card(key)

    def old_raster(self, key):
        self.open_card(key)
        return raster.read(self.directory(key) / 'old_source.png')

    def sign_sheet(self, key, start):
        """只签一张拍摄单；重复签发即覆盖前一张未执行的单子。"""
        with self.lock:
            record = self.open_card(key)
            plan = record['plan']
            if plan is None:
                raise Invalid('没有相容摆位，无法签发拍摄单。')
            card = record['workcard']
            start = integer(start, '扫描起站', card['scan_min_start'], card['scan_max_start'])
            decision = next((row for row in plan['starts'] if row['start'] == start), None)
            if decision is None:
                raise Invalid('起站超出允许范围。')
            # 允许现场改签，但必须落在规划可行集（保目标或能鉴别方向）内。
            feasible = set(plan['guarantee_starts']) | set(plan['discriminating_starts'])
            if start not in feasible:
                raise Invalid('该起站既不能保证目标入片，也不能鉴别方向，不予签发。')
            chosen = plan['chosen_start']
            sheet = {'id': uuid4().hex, 'created': timestamp(),
                     'start': start, 'length': card['scan_length'],
                     'end': start + card['scan_length'] - 1,
                     'target_guaranteed': decision['target_guaranteed'],
                     'discriminates_direction': decision['discriminates_direction'],
                     'discriminator_stations': decision['discriminator_stations'],
                     'target_mount_by_placement': decision['target_mount_by_placement'],
                     'mode': chosen['mode'], 'commitment': chosen['commitment'],
                     'risk': chosen['risk'],
                     'is_recommended': start == chosen['start']}
            record['sheet'] = sheet
            record['state'] = 'signed'
            write(self.directory(key) / 'card.json', record)
            return record

    def add_return(self, key, field, covered, filename):
        """普通导入独立回片：同一架坐标、原孔径读数，与接单估计分开核验。"""
        with self.lock:
            record = self.open_card(key)
            card = record['workcard']
            width, height = field.shape[1], field.shape[0]
            if width != card['frame_width'] or height != card['frame_height']:
                raise Invalid(f'回片尺寸须与原片同为 {card["frame_width"]}×{card["frame_height"]}。')
            valid_cover = set()
            for value in covered:
                station = integer(value, '回片覆盖站', 0)
                x, y = guiding.station_center(card, station)
                px, py = int(round(x)), int(round(y))
                if 0 <= px < width and 0 <= py < height:
                    valid_cover.add(station)
            if not valid_cover:
                raise Invalid('回片没有任何落在画幅内的有效覆盖站。')
            analysis = guiding.analyze_return(card, record['compatible'], field, sorted(valid_cover))
            identity = uuid4().hex
            png = raster.png(field)
            entry = {
                'id': identity, 'created': timestamp(), 'source_name': filename,
                'source_sha256': sha256(png).hexdigest(),
                'covered_stations': sorted(valid_cover),
                'groups': analysis['groups'],
                'readings': serialize_readings(analysis['readings']),
                'candidates': analysis['candidates'],
                'survivors': analysis['survivors'],
                'rejected': analysis['rejected'],
                'target_checks': analysis['target_checks'],
                'verdict': analysis['verdict'], 'note': analysis['note'],
            }
            (self.directory(key) / f'return-{identity}.png').write_bytes(png)
            record['returns'].append(entry)
            # 方向只在“两个候选剩一个”时认定；退片或继续留待都不改写既有认定。
            if analysis['verdict'] == 'resolved':
                record['state'] = 'resolved'
                record['origin_anchor'] = analysis['survivors'][0]['anchor']
                record['direction'] = analysis['survivors'][0]['direction']
            elif analysis['verdict'] == 'rejected':
                record['state'] = 'rejected'
            else:
                record['state'] = 'returned_pending'
            write(self.directory(key) / 'card.json', record)
            return record, entry

    def return_raster(self, key, return_id):
        identifier(return_id)
        self.open_card(key)
        return raster.read(self.directory(key) / f'return-{return_id}.png')
