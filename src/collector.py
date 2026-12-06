"""Збір креативів через офіційний Tyver Public API.

Документація: https://api.tyver.io/public/v1 (розділ API в особистому кабінеті).
- Авторизація: заголовок X-Tyver-Authorization: tyv_... (довгоживучий токен,
  без логіну/сесій — колег з браузера не викидає).
- Сторінка: до 60 креативів, пагінація курсором.
- Ціна: <1000 збігів -> 1 view за креатив; >=1000 -> ~1 view за 6-7 креативів.
  Помилки, /info/me і /catalog/ai-filters безкоштовні.
- Ліміт: 4 запити / 10 с на токен -> пауза між запитами.
"""
import json
import logging
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import requests

BASE_URL = "https://api.tyver.io/public/v1"
MAX_PAGE_COST = 60  # найгірший випадок вартості однієї сторінки (у views)
log = logging.getLogger(__name__)


class AuthError(Exception):
    """Токен відсутній або недійсний (401)."""


class QuotaError(Exception):
    """Немає views, тариф закінчився або підписка на паузі (403/поріг)."""


class TyverClient:
    def __init__(self, api_key: str, delay: float = 2.6, max_retries: int = 3,
                 min_remaining_views: int = 1000):
        if not api_key:
            raise AuthError("Немає TYVER_API_KEY (Особистий кабінет tyver -> API)")
        self.session = requests.Session()
        self.session.headers.update({"X-Tyver-Authorization": api_key,
                                     "Accept": "application/json"})
        self.delay = delay
        self.max_retries = max_retries
        self.min_remaining_views = min_remaining_views
        self.views_spent = 0
        self.remaining_views = None

    def _get(self, path: str, params=None) -> dict:
        for attempt in range(1, self.max_retries + 1):
            resp = self.session.get(BASE_URL + path, params=params, timeout=30)
            if resp.status_code == 401:
                raise AuthError("401: недійсний TYVER_API_KEY")
            if resp.status_code == 403:
                raise QuotaError("403: закінчились views, тариф або підписка на паузі. "
                                 "Перевір особистий кабінет tyver")
            if resp.status_code == 429:  # rate limit, запит не тарифікується
                log.warning("429: ліміт 4 запити/10 с, чекаю 10 с")
                time.sleep(10)
                continue
            if resp.status_code >= 500:  # помилки не тарифікуються
                time.sleep(2 ** attempt)
                continue
            if resp.status_code >= 400:
                raise RuntimeError(f"{resp.status_code}: {resp.text[:300]}")
            return resp.json().get("data", {})
        raise RuntimeError(f"API не відповів після {self.max_retries} спроб")

    # ---- безкоштовні ендпоінти ----
    def me(self) -> dict:
        data = self._get("/info/me")
        self.remaining_views = data.get("remainder_views")
        return data

    def ai_filters(self) -> dict:
        return self._get("/catalog/ai-filters")

    # ---- платний пошук ----
    def search(self, params: list[tuple], max_pages: int) -> list[dict]:
        """params — список пар (ключ, значення): масиви передаються повтором ключа."""
        items, cursor = [], None
        for page in range(1, max_pages + 1):
            # бюджет: перед кожною сторінкою закладаємо найгірший випадок
            if (self.remaining_views is not None
                    and self.remaining_views - MAX_PAGE_COST < self.min_remaining_views):
                raise QuotaError(f"Залишок views {self.remaining_views} — нижче безпечного "
                                 f"порогу {self.min_remaining_views}, зупиняюсь")
            p = list(params) + ([("cursor", cursor)] if cursor else [])
            data = self._get("/creatives/", p)
            batch, total = data.get("items", []), data.get("total", 0)
            cost = len(batch) if total < 1000 else -(-len(batch) // 6)
            self.views_spent += cost
            if self.remaining_views is not None:
                self.remaining_views -= cost
            log.info("  стор. %s: %s креативів (збігів усього %s), ~%s views",
                     page, len(batch), total, cost)
            items.extend(batch)
            cursor = data.get("cursor")
            if not cursor:
                break
            time.sleep(self.delay)
        time.sleep(self.delay)
        return items


def _base(cfg: dict) -> list[tuple]:
    p = [("without_blacklist", "true")]
    p += [("ai_gambling_game_type", g) for g in cfg.get("game_types") or []]
    if cfg.get("ai_category"):
        p.append(("ai_category", cfg["ai_category"]))
    return p


def build_queries(cfg: dict, today: date) -> list[tuple[str, list, int]]:
    ll, new = cfg["long_livers"], cfg["new_creatives"]
    base = _base(cfg)
    recent = []
    if ll.get("active_within_days"):
        since_active = (today - timedelta(days=ll["active_within_days"])).isoformat()
        recent = [("recent_activity_gte", since_active)]
    queries = []
    for geo in cfg["geos"]:
        pages = ll["priority_geo_pages"] if geo == cfg["priority_geo"] else ll["pages"]
        queries.append((f"long_livers_{geo}", base + recent + [
            ("countries", geo),
            ("activity_days_amount_gte", ll["min_active_days"]),
            ("sort", "activity_days_amount"),
        ], pages))
    since = (today - timedelta(days=new["days"])).isoformat()
    queries.append(("new_7d", base + [("countries", g) for g in cfg["geos"]] + [
        ("creation_date_gte", since), ("sort", "creation_time"),
    ], new["pages"]))
    return queries


def collect(client: TyverClient, cfg: dict, raw_dir: Path, today: date) -> list[dict]:
    raw_dir.mkdir(parents=True, exist_ok=True)
    me = client.me()
    log.info("tyver: тариф %s, views на старті: %s", me.get("tariff"), client.remaining_views)

    # безкоштовна перевірка, що значення фільтрів з конфіга існують
    try:
        allowed = {v["value"] for v in client.ai_filters().get("ai_gambling_game_type", [])}
        bad = [g for g in cfg.get("game_types") or [] if allowed and g not in allowed]
        if bad:
            raise ValueError(f"Невідомі game_types у config.yaml: {bad}. Доступні: {sorted(allowed)}")
    except (requests.RequestException, KeyError):
        log.warning("не вдалося перевірити каталог AI-фільтрів, продовжую")

    stamp = datetime.now().strftime("%Y-%m-%d_%H%M")
    all_items = []
    for name, params, pages in build_queries(cfg, today):
        log.info("запит %s", name)
        items = client.search(params, pages)
        for it in items:
            it["_source_query"] = name
        (raw_dir / f"{stamp}_{name}.json").write_text(
            json.dumps(items, ensure_ascii=False), encoding="utf-8")
        all_items.extend(items)

    client.me()  # точний залишок після збору (безкоштовно)
    log.info("витрачено ~%s views, залишок: %s", client.views_spent, client.remaining_views)
    return all_items
