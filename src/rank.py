"""Рейтинг: дні в ротації, повтори, топ довгожителів і нові за 7 днів."""
from datetime import date, timedelta

import pandas as pd


def add_metrics(df: pd.DataFrame, today: date) -> pd.DataFrame:
    df = df.copy()
    start = pd.to_datetime(df["start_date"], errors="coerce")
    last = pd.to_datetime(df["last_active_date"], errors="coerce")
    # активний -> рахуємо до сьогодні, зупинений -> до останнього дня показу
    end = last.where(df["status"] != "active", pd.Timestamp(today))
    df["days_in_rotation"] = ((end - start).dt.days + 1).astype("Int64")

    # повтори: скільки оголошень використовують той самий креатив.
    # tyver рахує по всій базі (dedup_group_size), ми — по своїй вибірці;
    # беремо більше з двох.
    # група креативу: той самий конкурент + той самий текст = одна кампанія,
    # навіть якщо картинки різні (варіації каруселі, різні розміри файлів)
    text = (df["text"].fillna("").astype(str).str.lower()
            .str.replace(r"[^\w]+", " ", regex=True).str.strip().str[:200])
    df["creative_group"] = (df["advertiser"].fillna("").astype(str) + "|" + text).where(
        text.str.len() > 0, df["dedup_key"])
    by_file = df.groupby("dedup_key")["ad_id"].transform("count")
    by_group = df.groupby("creative_group")["ad_id"].transform("count")
    tyver = pd.to_numeric(df.get("tyver_group_size"), errors="coerce").fillna(0)
    df["repeats"] = pd.concat([by_file, by_group, tyver], axis=1).max(axis=1).astype(int)

    df["is_new_7d"] = start >= pd.Timestamp(today - timedelta(days=7))
    return df


def top_long_livers(df: pd.DataFrame, n: int, min_days: int = 7,
                    max_per_advertiser: int = 2) -> pd.DataFrame:
    """Активні, найдовше в ротації; при рівності — більше повторів.
    Свіжі креативи (< min_days) у "довгожителі" не потрапляють, навіть якщо інших немає."""
    long = df[df["days_in_rotation"] >= min_days]
    active = long[long["status"] == "active"]
    pool = active if len(active) >= n else long  # активних замало — доповнюємо зупиненими
    ranked = (pool.sort_values(["days_in_rotation", "repeats"], ascending=False)
                  .drop_duplicates(subset="creative_group"))  # одна кампанія = один рядок
    # не більше N місць на конкурента, щоб топ був різноманітним
    ranked = ranked[ranked.groupby("advertiser").cumcount() < max_per_advertiser]
    return ranked.head(n)


def new_creatives(df: pd.DataFrame) -> pd.DataFrame:
    """Стартували за 7 днів; вгорі ті, що вже масштабують (більше повторів)."""
    return (df[df["is_new_7d"]]
            .sort_values(["repeats", "days_in_rotation"], ascending=False)
            .drop_duplicates(subset="creative_group"))
