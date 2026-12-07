"""车型名称候选规则；发送条件由领域分发校验负责。"""
import json
from collections import defaultdict

from synced_demands import city_name, model_name, norm


def demand_model_matches(conn, org_id, lead, demand, context=None):
    """只在当前匹配调用中复用同车型同需求的名称比较，创建时无缓存重验。"""
    if context is None:
        return _demand_model_matches(conn, org_id, lead, demand)
    key = (org_id, lead['series_id'], demand['id'])
    cache = context.setdefault('model_matches', {})
    if key not in cache:
        cache[key] = _demand_model_matches(conn, org_id, lead, demand, context)
    return cache[key]


def _demand_model_matches(conn, org_id, lead, demand, context=None):
    """按车型匹配需求，忽略符号；全系需求仍限定品牌，避免扩展为所有车型。

    只比较本组织可见的车型名称，不依赖媒体编码、城市、额度或发送开关。
    字母和数字保留，防止不同型号因去符号被混淆。
    """
    source = _vehicle(conn, org_id, lead['series_id'], context)
    if not source:
        return False
    targets = _targets(conn, org_id, demand, context)
    for name, brand in targets:
        if norm(name) in ('全系', '全车型', '不限') or norm(source['series_name']) == '全系':
            if norm(source['brand_name']) == norm(brand):
                return True
        elif model_name(name, brand) and model_name(source['series_name'], source['brand_name']) == model_name(name, brand):
            return True
    return False



def _vehicle(conn, org_id, series_id, context):
    cache = context.setdefault('model_names', {}) if context is not None else {}
    key = (org_id, series_id)
    if key not in cache:
        cache[key] = conn.execute("""SELECT brand_name,series_name FROM catalog WHERE series_id=?
            AND NOT EXISTS (SELECT 1 FROM manual_vehicle_entries WHERE series_id=catalog.series_id
            AND org_id!=?)""", (series_id, org_id)).fetchone()
    return cache[key]


def _targets(conn, org_id, demand, context):
    if demand.get('external_project_id'):
        if demand.get('api_submit_limit') is not None:
            targets = [(row['model'], row['brand']) for row in json.loads(demand['api_vehicles'])]
        else:
            targets = [(name, demand['match_brand']) for name in json.loads(demand['match_models'])]
            if demand['all_models']:
                targets = [('全系', demand['match_brand'])]
    else:
        target = _vehicle(conn, org_id, demand['series_id'], context)
        targets = [(target['series_name'], target['brand_name'])] if target else []
    return targets


class DemandCandidateIndex:
    """按车型和地区筛出候选，时效、配额和其他资格仍由原校验决定。"""

    def __init__(self, conn, org_id, demands, context):
        self.conn = conn
        self.org_id = org_id
        self.context = context
        self.demands = demands
        self.models = defaultdict(set)
        self.full_ranges = defaultdict(set)
        self.brands = defaultdict(set)
        self.cities = defaultdict(set)
        self.national = set()
        self.by_vehicle_city = {}
        for position, demand in enumerate(demands):
            for name, brand in _targets(conn, org_id, demand, context):
                brand_key = norm(brand)
                self.brands[brand_key].add(position)
                if norm(name) in ('全系', '全车型', '不限'):
                    self.full_ranges[brand_key].add(position)
                else:
                    key = model_name(name, brand)
                    if key:
                        self.models[key].add(position)
            if demand.get('external_project_id') and demand['all_regions']:
                self.national.add(position)
            else:
                regions = demand['match_regions'] if demand.get('external_project_id') else demand['city_codes']
                for city in json.loads(regions):
                    self.cities[city_name(city)].add(position)

    def for_lead(self, lead):
        key = (lead['series_id'], city_name(lead['city_code']))
        if key not in self.by_vehicle_city:
            self.by_vehicle_city[key] = self._resolve(*key)
        return self.by_vehicle_city[key]

    def _resolve(self, series_id, city):
        vehicle = _vehicle(self.conn, self.org_id, series_id, self.context)
        if not vehicle:
            return ()
        brand = norm(vehicle['brand_name'])
        name = vehicle['series_name']
        if norm(name) == '全系':
            models = self.brands[brand]
        else:
            models = self.models[model_name(name, vehicle['brand_name'])] | self.full_ranges[brand]
        positions = models & (self.cities.get(city, set()) | self.national)
        return tuple(self.demands[position] for position in sorted(positions))
