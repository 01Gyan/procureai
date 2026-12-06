"""``python -m app.workers [--once] [--poll SECONDS]`` — see app/workers/__init__.py."""

from __future__ import annotations

import argparse
import logging
import time

from app.db.session import SessionLocal
from app.workers import logger, process_one, worker_id


def main() -> None:
    ap = argparse.ArgumentParser(description="ProcureAI specialist worker")
    ap.add_argument("--once", action="store_true", help="drain the queue once, then exit")
    ap.add_argument("--poll", type=float, default=5.0, help="idle poll interval in seconds")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    wid = worker_id()
    logger.info("worker %s started", wid)
    while True:
        with SessionLocal() as db:
            if process_one(db, wid=wid):
                continue
        if args.once:
            return
        time.sleep(args.poll)


if __name__ == "__main__":
    main()
