"""Тест клієнта Public API на підмінених відповідях (без мережі і без витрати views).
Запуск: python -m tests.test_collector
"""
import json
from datetime import date
from pathlib import Path
from unittest import mock

import yaml

from src import collector as C

ITEMS = json.loads(Path("tests/fixtures/sample_items.json").read_text(encoding="utf-8"))


class FakeResp:
    def __init__(self, code, data=None):
        self.status_code, self._data, self.text = code, data, json.dumps(data)

    def json(self):
        return {"detail": "Success", "data": self._data}


def make_session(fail_403=False):
    calls = {"creatives": 0, "429_done": False}

    def get(url, params=None, timeout=None):
        if url.endswith("/info/me"):
            return FakeResp(200, {"tariff": "PRO", "remainder_views": 57118})
        if url.endswith("/catalog/ai-filters"):
            return FakeResp(200, {"ai_gambling_game_type": [{"value": "Slot", "name": "Slot"},
                                                            {"value": "Crash", "name": "Crash"}]})
        if fail_403:
            return FakeResp(403, {"detail": "Access denied"})
        if not calls["429_done"]:          # перший запит упирається в rate limit
            calls["429_done"] = True
            return FakeResp(429)
        calls["creatives"] += 1
        cursor = dict(params).get("cursor")
        if cursor is None:                   # 1-а сторінка + курсор на 2-у
            return FakeResp(200, {"items": ITEMS[:25], "cursor": "p2", "total": 40})
        return FakeResp(200, {"items": ITEMS[25:], "cursor": None, "total": 40})

    s = mock.Mock()
    s.headers = {}
    s.get = get
    return s, calls


def run():
    cfg = yaml.safe_load(Path("config.yaml").read_text(encoding="utf-8"))
    with mock.patch.object(C.time, "sleep"), mock.patch.object(C.requests, "Session") as S:
        S.return_value, calls = make_session()
        cl = C.TyverClient("tyv_test", min_remaining_views=1000)
        items = C.collect(cl, cfg, Path("/tmp/raw_test"), date.today())
        print(f"OK: {len(items)} items, запитів до /creatives/: {calls['creatives']}, "
              f"~views: {cl.views_spent}")

        S.return_value, _ = make_session(fail_403=True)
        try:
            C.collect(C.TyverClient("tyv_test"), cfg, Path("/tmp/raw_test"), date.today())
        except C.QuotaError as e:
            print("OK: 403 ->", e)

        bad = {**cfg, "game_types": ["Slots"]}
        S.return_value, _ = make_session()
        try:
            C.collect(C.TyverClient("tyv_test"), bad, Path("/tmp/raw_test"), date.today())
        except ValueError as e:
            print("OK: невірний фільтр ->", str(e)[:70])


if __name__ == "__main__":
    run()
