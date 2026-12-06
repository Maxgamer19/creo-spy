"""Збереження результатів: CSV і "Slack"-повідомлення у файл."""
from datetime import date
from pathlib import Path

import pandas as pd

OUT_COLS = [
    "ad_id", "advertiser", "geo", "status", "media_type", "start_date",
    "last_active_date", "days_in_rotation", "repeats", "is_new_7d",
    "game_type", "game_name", "game_provider", "angle", "text", "title", "cta",
    "creative_url", "preview_url", "landing_url", "landing_domain",
    "fb_library_url", "dedup_key", "creative_group", "tyver_group_size", "tyver_activity_days",
    "is_top_long_liver", "source_query", "first_seen", "last_seen",
]


def save_csv(df: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    cols = [c for c in OUT_COLS if c in df.columns]
    # utf-8-sig, щоб Excel коректно відкривав кирилицю/емодзі
    df[cols].to_csv(path, index=False, encoding="utf-8-sig")


def slack_message(new_df: pd.DataFrame, n: int, today: date) -> str:
    lines = [f"*Топ-{n} нових креативів конкурентів за 7 днів* ({today:%d.%m.%Y})", ""]
    if new_df.empty:
        lines.append("_Нових креативів за фільтрами не знайдено._")
    for i, r in enumerate(new_df.head(n).itertuples(), 1):
        game = f" · {r.game_name}" if isinstance(r.game_name, str) else ""
        lines.append(
            f"{i}. *{r.advertiser}* ({r.geo}) · {r.media_type}{game} · "
            f"{r.days_in_rotation} дн. · повторів: {r.repeats}\n"
            f"   креатив: {r.creative_url}\n   FB Library: {r.fb_library_url}")
    return "\n".join(lines)


def save_slack(text: str, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
