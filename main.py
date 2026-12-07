"""Запуск одним рядком:  python main.py
Тест без API:          python main.py --offline tests/fixtures/sample_items.json
"""
import argparse
import logging
import sys
from datetime import datetime, time
from pathlib import Path

import yaml
from dotenv import load_dotenv

from src.collector import AuthError, QuotaError
from src.pipeline import KYIV, run

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


def main() -> int:
    ap = argparse.ArgumentParser(description="Збір і рейтинг креативів конкурентів з tyver.io")
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--offline", help="JSON з items замість запиту до API (для тесту)")
    ap.add_argument("--once-per-morning", action="store_true",
                    help="не збирати, якщо дані вже оновлені сьогодні після 05:00 (для розкладу)")
    args = ap.parse_args()

    load_dotenv()
    cfg = yaml.safe_load(Path(args.config).read_text(encoding="utf-8"))
    try:
        since = None
        if args.once_per_morning:
            since = datetime.combine(datetime.now(KYIV).date(), time(5, 0), tzinfo=KYIV)
        run(cfg, args.offline, since)
    except (AuthError, QuotaError, RuntimeError) as e:
        logging.error(str(e))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
