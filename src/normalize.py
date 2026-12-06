"""Приведення сирих items tyver до єдиної структури полів і дедуплікація."""
import hashlib
import re
from datetime import date

import pandas as pd



def _clean_text(s: str | None, limit: int = 500) -> str:
    if not s:
        return ""
    s = re.sub(r"\s+", " ", s).strip()
    return s[:limit] + ("…" if len(s) > limit else "")


def _first(lst):
    return lst[0] if lst else None


def creative_key(it: dict, media: dict) -> str:
    """Ключ "того самого креативу" для підрахунку повторів.

    Внутрішній API tyver віддає готовий dedup_key. Публічний — ні, тож рахуємо самі:
    той самий файл, перезалитий в інше оголошення, має той самий розмір у байтах,
    роздільність і тривалість. Якщо медіа немає — хеш нормалізованого тексту.
    """
    if it.get("dedup_key"):
        return it["dedup_key"]
    if media.get("file_size"):
        d = media.get("dimensions") or {}
        return (f"m:{media.get('content_type')}:{media['file_size']}:"
                f"{d.get('width')}x{d.get('height')}:{media.get('duration')}")
    text = re.sub(r"\W+", " ", (_first(it.get("bodies") or []) or "").lower()).strip()
    return "t:" + hashlib.sha1(text.encode()).hexdigest()[:16]


def to_row(it: dict, today: date) -> dict:
    # підтримуємо обидві схеми: публічний API (media, cta, link_titles)
    # і внутрішній (media_data, cta_text, creative_link_titles)
    media = _first(it.get("media") or it.get("media_data") or []) or {}
    preview = (media.get("compressed_video_image_preview_url")
               or media.get("video_image_preview_url")
               or media.get("compressed_image_url") or media.get("url"))
    return {
        "ad_id": str(it.get("provider_id")),
        "advertiser": it.get("provider_page_name"),
        "page_id": it.get("provider_page_id"),
        "geo": ",".join(it.get("countries") or []),
        "status": "active" if it.get("is_active") else "inactive",
        "media_type": it.get("media_type"),
        "start_date": it.get("first_active_date"),
        "last_active_date": it.get("last_active_date"),
        "game_type": it.get("ai_gambling_game_type"),
        "game_name": it.get("ai_gambling_game_name") or _first(it.get("vertical_subcategories") or []),
        "game_provider": it.get("ai_gambling_game_provider"),
        "angle": it.get("ai_angle"),
        "text": _clean_text(_first(it.get("bodies") or [])),
        "title": _clean_text(_first(it.get("link_titles") or it.get("creative_link_titles") or []), 200),
        "cta": it.get("cta") or it.get("cta_text"),
        "creative_url": media.get("url"),
        "preview_url": preview,
        "landing_url": it.get("target_url"),
        "landing_domain": it.get("domain_zone"),
        "fb_library_url": f"https://www.facebook.com/ads/library/?id={it.get('provider_id')}",
        "dedup_key": creative_key(it, media),
        "tyver_group_size": it.get("dedup_group_size"),
        "tyver_activity_days": it.get("activity_days_amount"),
        "source_query": it.get("_source_query"),
        "first_seen": today.isoformat(),
        "last_seen": today.isoformat(),
    }


def normalize(items: list[dict], today: date) -> pd.DataFrame:
    df = pd.DataFrame([to_row(it, today) for it in items])
    if df.empty:
        return df
    # одне й те саме оголошення могло прийти з кількох запитів
    return df.drop_duplicates(subset="ad_id", keep="first")


def merge_with_history(new: pd.DataFrame, old: pd.DataFrame | None) -> pd.DataFrame:
    """Upsert за ad_id: свіжі дані перезаписують старі, first_seen зберігається."""
    if old is None or old.empty:
        return new
    if new.empty:
        return old
    first_seen = old.set_index("ad_id")["first_seen"]
    merged = pd.concat([new, old]).drop_duplicates(subset="ad_id", keep="first")
    merged["first_seen"] = merged["ad_id"].map(first_seen).fillna(merged["first_seen"])
    return merged.reset_index(drop=True)
