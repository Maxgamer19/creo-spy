"""Веб-інтерфейс для команди:  streamlit run app.py"""
import logging
import os
from datetime import timedelta
from pathlib import Path

import pandas as pd
import streamlit as st
import yaml
from dotenv import load_dotenv

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
st.set_page_config(page_title="Креативи конкурентів", page_icon="🎰", layout="wide")

# Секрети: локально з .env, у Streamlit Cloud — з st.secrets
load_dotenv()
try:
    for k, v in st.secrets.items():
        if isinstance(v, str):
            os.environ.setdefault(k, v)
except Exception:
    pass

from src import sheets  # noqa: E402  (після того, як секрети потрапили в env)
from src.pipeline import TAB_ALL, run  # noqa: E402
from src.rank import top_long_livers  # noqa: E402

CFG = yaml.safe_load(Path("config.yaml").read_text(encoding="utf-8"))
SHEET_ID = CFG.get("google_sheets", {}).get("sheet_id")


# --- простий пароль, бо посилання на Streamlit Cloud публічне ---
pwd = os.getenv("APP_PASSWORD")
if pwd and not st.session_state.get("auth_ok"):
    if st.text_input("Пароль", type="password") == pwd:
        st.session_state.auth_ok = True
        st.rerun()
    st.stop()


@st.cache_data(ttl=600)
def load_meta() -> dict:
    try:
        return sheets.read_meta(SHEET_ID)
    except Exception:
        return {}


@st.cache_data(ttl=600, show_spinner="Завантажую дані…")
def load_data() -> pd.DataFrame:
    if sheets.is_configured(SHEET_ID):
        df = sheets.read_tab(SHEET_ID, TAB_ALL)
    else:
        path = Path(CFG["paths"]["master_csv"])
        df = pd.read_csv(path) if path.exists() else pd.DataFrame()
    if df.empty:
        return df
    df["start_date"] = pd.to_datetime(df["start_date"], errors="coerce")
    for c in ("days_in_rotation", "repeats"):
        df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0).astype(int)
    if "creative_group" not in df.columns:  # дані зі старої версії
        df["creative_group"] = df["dedup_key"]
    df["is_new_7d"] = df["is_new_7d"].astype(str).str.lower().eq("true")
    return df


st.title("🎰 Креативи конкурентів: довгожителі та новинки")
st.caption(f"Джерело: tyver.io · ГЕО: {', '.join(CFG['geos'])} · "
           f"тип гри: {', '.join(CFG['game_types'])}")

c1, c2 = st.columns([1, 4])
if c1.button("🔄 Оновити зараз", type="primary"):
    with st.spinner("Збираю з tyver.io…"):
        try:
            res = run(CFG)
            s = res["stats"]
            st.success(f"Готово: {s['total']} креативів у таблиці, нових за запуск: "
                       f"{s['added']}, залишок views: {s['remaining_views']}")
            load_data.clear()
            load_meta.clear()
        except Exception as e:
            st.error(f"Не вдалося оновити: {e}")
if sheets.is_configured(SHEET_ID):
    last = load_meta().get("last_update", "")
    c2.markdown(f"[Відкрити Google Sheets](https://docs.google.com/spreadsheets/d/{SHEET_ID})"
                + (f"  \nОстаннє оновлення: **{last[:16].replace('T', ' ')}** (Київ)" if last else ""))

df = load_data()
if df.empty:
    st.info("Даних ще немає. Натисни «Оновити зараз».")
    st.stop()

# --- фільтри ---
with st.sidebar:
    st.header("Фільтри")
    adv = st.multiselect("Конкурент", sorted(df["advertiser"].dropna().unique()))
    geo = st.multiselect("ГЕО", CFG["geos"])
    media = st.multiselect("Тип медіа", sorted(df["media_type"].dropna().unique()))
    only_active = st.checkbox("Тільки активні", value=True)
    dmin, dmax = df["start_date"].min().date(), df["start_date"].max().date()
    period = st.date_input("Старт показу", (dmin, dmax), min_value=dmin, max_value=dmax)

f = df.copy()
if adv:
    f = f[f["advertiser"].isin(adv)]
if geo:
    f = f[f["geo"].astype(str).apply(lambda g: any(x in g.split(",") for x in geo))]
if media:
    f = f[f["media_type"].isin(media)]
if only_active:
    f = f[f["status"] == "active"]
if isinstance(period, tuple) and len(period) == 2:
    f = f[(f["start_date"] >= pd.Timestamp(period[0]))
          & (f["start_date"] < pd.Timestamp(period[1]) + timedelta(days=1))]

m1, m2, m3, m4 = st.columns(4)
m1.metric("Креативів", len(f))
m2.metric("Активних", int((f["status"] == "active").sum()))
m3.metric("Нових за 7 днів", int(f["is_new_7d"].sum()))
m4.metric("Конкурентів", f["advertiser"].nunique())


def short_geo(g) -> str:
    """Спочатку наші ГЕО, решта як +N (у нових бувають списки на 15 країн)."""
    lst = [x for x in str(g).split(",") if x and x != "nan"]
    ours = [x for x in lst if x in CFG["geos"]]
    rest = len(lst) - len(ours)
    return ",".join(ours) + (f" +{rest}" if rest else "") if ours else ",".join(lst[:3])


def cards(data: pd.DataFrame, n: int) -> None:
    cols = st.columns(5)
    for i, r in enumerate(data.head(n).itertuples()):
        with cols[i % 5]:
            if isinstance(r.preview_url, str) and r.preview_url:
                st.image(r.preview_url, width="stretch")
            st.markdown(f"**{i + 1}. {r.advertiser}**  \n"
                        f"📅 {r.days_in_rotation} дн. · 🔁 {r.repeats} · {short_geo(r.geo)}  \n"
                        f"{r.media_type} · {r.game_name if isinstance(r.game_name, str) else '—'}  \n"
                        f"[креатив]({r.creative_url}) · [FB Library]({r.fb_library_url})")


link_cols = {
    "creative_url": st.column_config.LinkColumn("Креатив", display_text="відкрити"),
    "landing_url": st.column_config.LinkColumn("Лендинг"),
    "fb_library_url": st.column_config.LinkColumn("FB Library", display_text="FB"),
    "preview_url": st.column_config.ImageColumn("Прев'ю"),
}
show = ["preview_url", "advertiser", "geo", "status", "media_type", "start_date",
        "days_in_rotation", "repeats", "game_name", "game_provider", "text",
        "creative_url", "landing_url", "fb_library_url"]

t1, t2, t3 = st.tabs([f"🏆 Топ-{CFG['top_n']} довгожителів", "🆕 Нові за 7 днів", "📋 Усі"])
with t1:
    top = top_long_livers(f, CFG["top_n"], CFG["long_livers"]["min_active_days"],
                          CFG.get("max_per_advertiser", 2))
    cards(top, CFG["top_n"])
with t2:
    new = (f[f["is_new_7d"]].sort_values(["repeats", "days_in_rotation"], ascending=False)
            .drop_duplicates("creative_group"))
    if new.empty:
        st.info("Нових креативів за цими фільтрами немає.")
    else:
        cards(new, 10)
with t3:
    st.dataframe(f[show], column_config=link_cols, hide_index=True, width="stretch")
    st.download_button("⬇️ CSV", f.to_csv(index=False).encode("utf-8-sig"),
                       "creatives.csv", "text/csv")

st.caption("Рейтинг: довгожителі — активні креативи, відсортовані за днями в ротації, "
           "при рівності — за кількістю повторів (скільки разів залитий той самий креатив).")
