"""Unit tests for the narrow-strip guiding engine and storage.

Run (isolated, no cwd imports):
    python -I tests/test_guiding.py
"""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, '/opt/pointwise-env/site-packages')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from astro import guiding
from astro.guiding import (BRIGHT, DARK, MISSING, PENDING, SATURATED,
                           analyze_return, analyze_workcard, evaluate_placements,
                           parse_workcard, sample_workcard, sky_station,
                           station_center, synthesize)
from astro.guide_store import GuideStore
from image_lab.validation import Invalid


def make_card(**overrides):
    card = parse_workcard(sample_workcard())
    for key, value in overrides.items():
        card[key] = value
    return card


class SampleAnalysisTests(unittest.TestCase):
    def setUp(self):
        self.card = parse_workcard(sample_workcard())
        self.result = analyze_workcard(self.card)

    def test_bright_and_dark_classification(self):
        groups = self.result['groups']
        self.assertEqual(groups[BRIGHT],
                         [23, 24, 25, 28, 29, 30, 31, 32, 35, 36, 37])
        self.assertEqual(groups[DARK],
                         [20, 21, 22, 26, 27, 33, 34, 38, 39, 40])
        self.assertEqual(groups[PENDING], [])
        self.assertEqual(groups[SATURATED], [])
        self.assertEqual(groups[MISSING], [])

    def test_aperture_reading_values(self):
        bright = self.result['readings'][23]
        dark = self.result['readings'][26]
        # 孔径 r=2 -> 13 像素；亮星中心 1500、背景 500，净光恰为 1000
        self.assertEqual(bright['net'], 1000.0)
        self.assertEqual(bright['sky'], 500.0)
        self.assertEqual(bright['peak'], 1500)
        self.assertEqual(bright['source_pixels'], 13)
        # 暗站净光为 0（非正），天空环有证仍判实暗
        self.assertEqual(dark['net'], 0.0)
        self.assertEqual(dark['class'], DARK)
        self.assertGreaterEqual(dark['sky_pixels'], 12)

    def test_only_anchor_30_survives_in_both_directions(self):
        anchors = sorted({c['anchor'] for c in self.result['compatible']})
        self.assertEqual(anchors, [30])
        self.assertEqual(
            sorted(c['direction'] for c in self.result['compatible']), [-1, 1])
        rejected = [c for c in self.result['candidates'] if not c['compatible']]
        self.assertEqual(len(rejected), 4)
        for candidate in rejected:
            self.assertTrue(candidate['conflicts'])

    def test_origin_fixed_direction_pending(self):
        origins = self.result['origins']
        self.assertEqual(origins['origin_anchor'], 30)
        self.assertIsNone(origins['direction'])

    def test_guarantee_and_discrimination_disjoint(self):
        plan = self.result['plan']
        self.assertEqual(plan['guarantee_starts'], [24, 25, 26])
        self.assertEqual(plan['discriminating_starts'], [17, 18, 32, 33, 34, 35])
        self.assertEqual(plan['both_starts'], [])
        self.assertEqual(plan['chosen_start']['start'], 25)
        self.assertEqual(plan['chosen_start']['mode'], 'target_only')

    def test_target_mount_positions(self):
        # 目标天图34：正向对应原站34，反向对应原站26
        row = next(r for r in self.result['plan']['starts'] if r['start'] == 25)
        self.assertEqual(row['target_mount_by_placement']['30/+1'], 34)
        self.assertEqual(row['target_mount_by_placement']['30/-1'], 26)


class MappingTests(unittest.TestCase):
    def test_forward_and_reverse_mapping(self):
        self.assertEqual(sky_station(30, 30, 1), 30)
        self.assertEqual(sky_station(34, 30, 1), 34)
        self.assertEqual(sky_station(30, 30, -1), 30)
        self.assertEqual(sky_station(26, 30, -1), 34)
        self.assertEqual(sky_station(34, 30, -1), 26)
        # 锚点 29/31 的整数移位
        self.assertEqual(sky_station(30, 29, 1), 29)
        self.assertEqual(sky_station(31, 31, -1), 31)


class MissingAndSaturationTests(unittest.TestCase):
    def test_missing_station_outside_frame(self):
        card = make_card(frame_width=120)  # 只容得下 i<=19
        field = synthesize(card, range(20, 41), card['raw_codes'])
        reading = guiding.read_station(field, card, 20)
        self.assertEqual(reading['class'], MISSING)

    def test_saturated_station_is_not_bright_or_dark(self):
        card = parse_workcard(sample_workcard())
        codes = dict(card['raw_codes'])
        codes[30] = 65535  # 达饱和
        field = synthesize(card, range(20, 41), codes)
        reading = guiding.read_station(field, card, 30)
        self.assertEqual(reading['class'], SATURATED)
        self.assertGreater(reading['saturated'], 0)
        # 饱和站不得参与候选排除
        _, groups = guiding.classify_field(field, card, range(20, 41))
        self.assertNotIn(30, groups[BRIGHT])
        self.assertNotIn(30, groups[DARK])
        _, compatible = evaluate_placements(card, groups)
        self.assertTrue(any(c['anchor'] == 30 for c in compatible))

    def test_pending_band_neither_bright_nor_dark(self):
        card = make_card(bright_threshold=1001, dark_threshold=-100)
        result = analyze_workcard(card)
        # 亮星净光 1000 落进待核区间，硬证据只剩暗站；候选口径仍可运行不报错
        self.assertNotIn(23, result['groups'][BRIGHT])

    def test_missing_raw_code_station_left_as_gap(self):
        payload = sample_workcard()
        del payload['raw_codes'][27]  # 旧覆盖内一站没拍到
        card = parse_workcard(payload)
        result = analyze_workcard(card)
        self.assertEqual(result['groups'][MISSING], [27])
        self.assertIsNone(result['readings'][27]['net'])
        # 缺站不参与排除，两方向候选依旧存活
        self.assertEqual(len(result['compatible']), 2)


class DirectionResolvableTests(unittest.TestCase):
    def test_discriminating_strip_resolves_orientation(self):
        card = parse_workcard(sample_workcard())
        result = analyze_workcard(card)
        covered = list(range(32, 43))  # 起站32，覆盖原站32–42
        codes = {m: 1500 if sky_station(m, 30, 1) in set(card['standard_stars']) else 500
                 for m in covered}
        field = synthesize(card, covered, codes)
        verdict = analyze_return(card, result['compatible'], field, covered)
        self.assertEqual(verdict['verdict'], 'resolved')
        self.assertEqual(verdict['survivors'][0]['direction'], 1)
        self.assertEqual(verdict['survivors'][0]['anchor'], 30)

    def test_contradictory_return_rejects_everything(self):
        card = parse_workcard(sample_workcard())
        result = analyze_workcard(card)
        covered = list(range(25, 36))
        codes = {m: 1500 if sky_station(m, 30, 1) in set(card['standard_stars']) else 500
                 for m in covered}
        codes[26] = 1500  # 天图26与34都非标准星，两候选同时相斥
        field = synthesize(card, covered, codes)
        verdict = analyze_return(card, result['compatible'], field, covered)
        self.assertEqual(verdict['verdict'], 'rejected')
        self.assertEqual(verdict['survivors'], [])
        self.assertEqual(len(verdict['rejected']), 2)


class BothGoalsPossibleTests(unittest.TestCase):
    def test_both_mode_when_guarantee_strip_contains_discriminator(self):
        # 旧覆盖只取关于原站30对称的28–32，使两方向在旧证据下都存活；
        # 目标天图34是非对称标准星（镜像26不亮），保证带内原站34/26亮暗预言相反。
        payload = sample_workcard()
        payload['old_start'], payload['old_end'] = 28, 32
        payload['standard_stars'] = [28, 29, 30, 31, 32, 34]
        payload['raw_codes'] = {station: 1500 if station in {28, 29, 30, 31, 32}
                                else 500 for station in range(28, 33)}
        card = parse_workcard(payload)
        result = analyze_workcard(card)
        self.assertEqual(len(result['compatible']), 2)
        plan = result['plan']
        self.assertTrue(plan['both_starts'])
        self.assertEqual(plan['chosen_start']['mode'], 'both')
        chosen = plan['chosen_start']['start']
        self.assertIn(chosen, plan['guarantee_starts'])


class WorkcardValidationTests(unittest.TestCase):
    def test_threshold_order_validated(self):
        card = sample_workcard()
        card['bright_threshold'], card['dark_threshold'] = 100, 200
        with self.assertRaises(Invalid):
            parse_workcard(card)

    def test_raw_code_outside_coverage_rejected(self):
        card = sample_workcard()
        card['raw_codes']['99'] = 500
        with self.assertRaises(Invalid):
            parse_workcard(card)

    def test_standard_stars_required(self):
        card = sample_workcard()
        card['standard_stars'] = []
        with self.assertRaises(Invalid):
            parse_workcard(card)


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = GuideStore(Path(self.temp.name))

    def tearDown(self):
        self.temp.cleanup()

    def test_create_sign_and_return_lifecycle(self):
        record = self.store.create_card(sample_workcard())
        self.assertEqual(record['state'], 'analyzed')
        signed = self.store.sign_sheet(record['id'], 25)
        self.assertEqual(signed['sheet']['start'], 25)
        self.assertTrue(signed['sheet']['target_guaranteed'])
        self.assertFalse(signed['sheet']['discriminates_direction'])
        with self.assertRaises(Invalid):
            self.store.sign_sheet(record['id'], 28)  # 两不靠的起站拒签
        card = signed['workcard']
        covered = list(range(25, 36))
        codes = {m: 1500 if sky_station(m, 30, 1) in set(card['standard_stars']) else 500
                 for m in covered}
        field = synthesize(card, covered, codes)
        updated, entry = self.store.add_return(record['id'], field, covered, 'ret.png')
        self.assertEqual(entry['verdict'], 'pending')
        self.assertEqual(updated['state'], 'returned_pending')
        self.assertEqual(len(self.store.list_cards()), 1)

    def test_wrong_size_return_rejected(self):
        record = self.store.create_card(sample_workcard())
        card = record['workcard']
        field = synthesize(card, range(25, 36), card['raw_codes'])
        from numpy import zeros
        wrong = zeros((32, card['frame_width']), dtype='uint16')
        with self.assertRaises(Invalid):
            self.store.add_return(record['id'], wrong, range(25, 36), 'bad.png')


if __name__ == '__main__':
    unittest.main(verbosity=2)
