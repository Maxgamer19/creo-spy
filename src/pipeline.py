"""Повний цикл: збір -> нормалізація -> злиття з історією -> рейтинг -> експорт.
Використовується і з командного рядка (main.py), і з кнопки в Streamlit (app.py).
"""
import json
import logging
import os
from datetime import date, datetime
from zoneinfo import ZoneInfo
from pathlib import Path

import gspread
import pandas as pd

from src import sheets
from src.collector import TyverClient, collect
from src.export import OUT_COLS, save_csv, save_slack, slack_message
from src.normalize import merge_with_history, normalize
from src.rank import add_metrics, new_creatives, top_long_livers

log = logging.getLogger(__name__)

TAB_ALL, TAB_TOP, TAB_NEW = "Усі креативи", "Топ довгожителі", "Нові за 7 днів"
KYIV = ZoneInfo("Europe/Kyiv")


def apply_exclusions(df: pd.DataFrame, ex: dict) -> pd.DataFrame:
    """Прибирає не-гемблінг, який пропустила AI-розмітка tyver."""
    if df.empty:
        return df
    adv = {a.lower() for a in ex.get("advertisers") or []}
    cta = {c.lower() for c in ex.get("cta") or []}
    bad = (df["advertiser"].fillna("").str.lower().isin(adv)
           | df["cta"].fillna("").str.lower().isin(cta))
    if bad.any():
        log.info("стоп-лист: прибрано %s оголошень (%s)", int(bad.sum()),
                 ", ".join(sorted(df.loc[bad, "advertiser"].dropna().unique())[:5]))
    return df[~bad]


def load_history(cfg: dict) -> pd.DataFrame | None:
    """Попередні дані: з Google Sheets (якщо налаштовано), інакше з CSV."""
    sheet_id = cfg.get("google_sheets", {}).get("sheet_id")
    if sheets.is_configured(sheet_id):
        try:
            df = sheets.read_tab(sheet_id, TAB_ALL)
            return df.astype({"ad_id": str}) if not df.empty else None
        except gspread.WorksheetNotFound:  # тільки це = перший запуск
            log.info("історії в Sheets ще немає — перший запуск")
            return None
        # будь-яка інша помилка летить далі: інакше запис нижче перезаписав би
        # таблицю лише свіжими даними і стер історію
    path = Path(cfg["paths"]["master_csv"])
    return pd.read_csv(path, dtype={"ad_id": str}) if path.exists() else None


def run(cfg: dict, offline_file: str | None = None,
        skip_if_updated_since: datetime | None = None) -> dict:
    today = datetime.now(KYIV).date()
    paths = {k: Path(v) for k, v in cfg["paths"].items()}
    stats = {"remaining_views": None}

    # 0. Перевірка доступу до Sheets ДО збору, щоб не витрачати views даремно
    sheet_id = cfg.get("google_sheets", {}).get("sheet_id")
    if sheets.is_configured(sheet_id):
        sheets.check_access(sheet_id)
        # ранковий розклад має кілька спроб: якщо одна вже зібрала дані — решта
        # виходять одразу, не витрачаючи views
        if skip_if_updated_since:
            last = sheets.read_meta(sheet_id).get("last_update")
            if last and datetime.fromisoformat(last) >= skip_if_updated_since:
                log.info("дані вже оновлені сьогодні (%s) — пропускаю збір", last)
                return {"stats": {"skipped": True, "last_update": last}}

    # 1. Збір
    if offline_file:
        items = json.loads(Path(offline_file).read_text(encoding="utf-8"))
        log.info("офлайн-режим: %s items", len(items))
    else:
        lim = cfg["limits"]
        client = TyverClient(os.getenv("TYVER_API_KEY"), lim["request_delay_sec"],
                             lim["max_retries"], lim["min_remaining_views"])
        items = collect(client, cfg, paths["raw_dir"], today)
        stats["remaining_views"] = client.remaining_views
        stats["views_spent"] = client.views_spent

    # 2. Нормалізація + стоп-лист + злиття (без дублікатів)
    new = apply_exclusions(normalize(items, today), cfg.get("exclude") or {})
    old = load_history(cfg)
    stats["fetched"] = len(items)
    stats["added"] = len(new) if old is None else int((~new["ad_id"].isin(old["ad_id"])).sum()) if not new.empty else 0
    if old is not None:  # стоп-лист діє і на старі дані
        old = apply_exclusions(old, cfg.get("exclude") or {})
    df = add_metrics(merge_with_history(new, old), today)

    # 3. Рейтинг
    top = top_long_livers(df, cfg["top_n"], cfg["long_livers"]["min_active_days"],
                          cfg.get("max_per_advertiser", 2))
    fresh = new_creatives(df)
    df["is_top_long_liver"] = df["ad_id"].isin(top["ad_id"])
    df = df.sort_values("days_in_rotation", ascending=False)

    # 4. Експорт: CSV завжди, Sheets — якщо налаштовано
    save_csv(df, paths["master_csv"])
    save_csv(top, paths["top_csv"])
    save_csv(fresh, paths["new_csv"])
    slack = slack_message(fresh, cfg["slack_top_n"], today)
    save_slack(slack, paths["slack_file"])

    if sheets.is_configured(sheet_id):
        cols = lambda d: d[[c for c in OUT_COLS if c in d.columns]]
        sheets.write_tabs(sheet_id, {TAB_ALL: cols(df), TAB_TOP: cols(top),
                                     TAB_NEW: cols(fresh)})
        stats["sheets"] = True
        if not offline_file:  # час фіксуємо лише для реального збору
            sheets.write_meta(sheet_id, {
                "last_update": datetime.now(KYIV).isoformat(timespec="seconds"),
                "views_spent": stats.get("views_spent"),
                "remaining_views": stats.get("remaining_views"),
                "total": len(df)})

    stats.update(total=len(df), top=len(top), new_7d=len(fresh))
    log.info("готово: %s", stats)
    return {"all": df, "top": top, "new": fresh, "slack": slack, "stats": stats}
