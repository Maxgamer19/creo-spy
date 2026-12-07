"""Вивантаження в Google Sheets через сервісний акаунт.

Ключ сервісного акаунта береться з:
- змінної GOOGLE_CREDENTIALS (вміст JSON рядком: для GitHub Actions/Streamlit), або
- файлу, вказаного в GOOGLE_CREDENTIALS_FILE (для локального запуску).
"""
import json
import logging
import os

import gspread
import pandas as pd

log = logging.getLogger(__name__)


def _client() -> gspread.Client:
    raw = (os.getenv("GOOGLE_CREDENTIALS") or "").strip()
    if raw:
        if not raw.startswith("{"):  # часта помилка: скопіювали без фігурних дужок
            raw = "{" + raw.rstrip(",") + "}"
        try:
            info = json.loads(raw)
        except json.JSONDecodeError as e:
            raise RuntimeError("GOOGLE_CREDENTIALS — некоректний JSON. Встав увесь вміст "
                               f"service_account.json від {{ до }} ({e})") from None
        return gspread.service_account_from_dict(info)
    path = os.getenv("GOOGLE_CREDENTIALS_FILE", "service_account.json")
    return gspread.service_account(filename=path)


def is_configured(sheet_id: str | None) -> bool:
    return bool(sheet_id) and bool(
        os.getenv("GOOGLE_CREDENTIALS")
        or os.path.exists(os.getenv("GOOGLE_CREDENTIALS_FILE", "service_account.json")))


# довгі ID (17 цифр) Sheets зберігав би як дробове число і псував останні цифри,
# через що дедуп між запусками перестав би працювати -> пишемо їх як текст
TEXT_COLS = ("ad_id", "page_id", "dedup_key", "creative_group")


def _prepare(df: pd.DataFrame) -> list[list]:
    df = df.copy().astype(object).where(df.notna(), "")
    for c in TEXT_COLS:
        if c in df.columns:
            df[c] = df[c].map(lambda v: f"'{v}" if v != "" else v)
    return [list(df.columns)] + df.values.tolist()


def write_tabs(sheet_id: str, tabs: dict[str, pd.DataFrame]) -> None:
    """Перезаписує вкладки таблиці. Шапка закріплена, на ній фільтр."""
    book = _client().open_by_key(sheet_id)
    existing = {ws.title: ws for ws in book.worksheets()}
    for title, df in tabs.items():
        rows = _prepare(df)
        ws = existing.get(title) or book.add_worksheet(
            title, rows=max(len(rows), 10), cols=max(len(rows[0]), 5))
        ws.clear()
        ws.update(rows, value_input_option="USER_ENTERED")
        ws.freeze(rows=1)
        ws.set_basic_filter()  # фільтри по конкуренту / типу / періоду прямо в Sheets
        log.info("Sheets: вкладка '%s' — %s рядків", title, len(rows) - 1)


def check_access(sheet_id: str) -> None:
    """Відкриває таблицю ДО збору: якщо доступу немає — падаємо, не витративши views."""
    _client().open_by_key(sheet_id)


def read_tab(sheet_id: str, title: str) -> pd.DataFrame:
    ws = _client().open_by_key(sheet_id).worksheet(title)
    # numericise_ignore=["all"]: читаємо як рядки, щоб ID не перетворились на числа
    return pd.DataFrame(ws.get_all_records(numericise_ignore=["all"]))


# ---- службова вкладка: час останнього успішного оновлення ----
META_TAB = "Службове"


def read_meta(sheet_id: str) -> dict:
    try:
        ws = _client().open_by_key(sheet_id).worksheet(META_TAB)
    except gspread.WorksheetNotFound:
        return {}
    return {row[0]: row[1] for row in ws.get_all_values() if len(row) >= 2}


def write_meta(sheet_id: str, meta: dict) -> None:
    book = _client().open_by_key(sheet_id)
    try:
        ws = book.worksheet(META_TAB)
    except gspread.WorksheetNotFound:
        ws = book.add_worksheet(META_TAB, rows=10, cols=2)
    ws.clear()
    ws.update([[k, str(v)] for k, v in meta.items()], value_input_option="RAW")
