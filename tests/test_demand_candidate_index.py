"""候选索引与现有车型、地区资格规则对照。"""
import unittest

from synced_demands import city_in_regions
from vehicle_matching import DemandCandidateIndex, demand_model_matches
import test_distribution as fixtures


class DemandCandidateIndexTests(unittest.TestCase):
    def test_candidates_match_rules_for_manual_synced_ka_and_wildcards(self):
        fixture = fixtures.DistributionTests()
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        actor = fixtures.A
        with fixture.p.tx() as conn:
            conn.executemany('INSERT INTO catalog VALUES(?,?,?,?)', [
                ('prefixed', 'bmw-test', '宝马', '宝马 X-5'),
                ('wildcard', 'bmw-test', '宝马', '全系'),
                ('other', 'other-test', '其他品牌', '其他车型'),
            ])
            manual = dict(fixture.p.one(conn, 'demands', fixture.demands['MEDIA_A']['id'], actor))
            manual.update(series_id='prefixed', city_codes='["310100"]')
            synced = dict(manual, id='synced', external_project_id='sheet',
                          match_models='["X5"]', match_brand='宝马',
                          all_models=0, all_regions=1, match_regions='[]')
            wide = dict(synced, id='wide', all_models=1, all_regions=0,
                        match_regions='["广州市"]')
            ka = dict(synced, id='ka', api_submit_limit=10, all_regions=0,
                      match_regions='["上海"]',
                      api_vehicles='[{"model":"X5","brand":"宝马"},{"model":"其他车型","brand":"其他品牌"}]')
            demands = [manual, synced, wide, ka]
            index = DemandCandidateIndex(conn, actor['org_id'], demands, {})
            for series_id in ('BMW_X5', 'prefixed', 'wildcard', 'other', 'unknown'):
                for city in ('上海市', '310100', '广州', '北京'):
                    lead = {'series_id': series_id, 'city_code': city}
                    expected = [demand for demand in demands if
                                demand_model_matches(conn, actor['org_id'], lead, demand) and
                                (demand.get('external_project_id') and demand['all_regions'] or
                                 city_in_regions(city, demand['match_regions'] if demand.get('external_project_id')
                                                 else demand['city_codes']))]
                    self.assertEqual(list(index.for_lead(lead)), expected)
