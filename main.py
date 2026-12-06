"""Запуск одним рядком:  python main.py
Тест без API:          python main.py --offline tests/fixtures/sample_items.json
"""
import argparse
import logging
import sys
from pathlib import Path

import yaml
from dotenv import load_dotenv

from src.collector import AuthError, QuotaError
from src.pipeline import run

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


def main() -> int:
    ap = argparse.ArgumentParser(description="Збір і рейтинг креативів конкурентів з tyver.io")
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--offline", help="JSON з items замість запиту до API (для тесту)")
    args = ap.parse_args()

    load_dotenv()
    cfg = yaml.safe_load(Path(args.config).read_text(encoding="utf-8"))
    try:
        run(cfg, args.offline)
    except (AuthError, QuotaError, RuntimeError) as e:
        logging.error(str(e))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
