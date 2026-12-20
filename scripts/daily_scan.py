"""Optional: run the full scan every day at a set time (APScheduler).

Run:  python -m scripts.daily_scan --at 09:00            # keeps running; Ctrl+C to stop
      python -m scripts.daily_scan --at 09:00 --once     # wait for the next 09:00, scan once, exit

When Telegram is set up, approvers get a summary after each scan (/pending shows the items).
Nothing is ever posted automatically.
"""
from __future__ import annotations

import argparse
import re
import sys

import config
from core.logging_setup import get_logger

log = get_logger("daily_scan")


def parse_time(text: str) -> tuple[int, int]:
    m = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", text.strip())
    if not m:
        raise argparse.ArgumentTypeError("use 24-hour HH:MM, e.g. 09:00")
    return int(m.group(1)), int(m.group(2))


def scan_job(max_reels: int | None = None) -> None:
    from graph import run_pipeline, summarize

    try:
        state = run_pipeline(emit=lambda m: log.info(m), max_reels=max_reels)
        log.info("Daily scan finished: %s", {k: v for k, v in summarize(state).items() if not isinstance(v, (list, dict))})
    except Exception as exc:  # noqa: BLE001 - keep the scheduler alive
        log.error("Daily scan failed: %s", exc)


def main(argv: list[str] | None = None) -> int:
    from apscheduler.schedulers.blocking import BlockingScheduler
    from apscheduler.triggers.cron import CronTrigger

    p = argparse.ArgumentParser(description="Run the TrendReel scan every day.")
    p.add_argument("--at", type=parse_time, default=(9, 0), help="local time, HH:MM (default 09:00)")
    p.add_argument("--max-reels", type=int, default=None)
    p.add_argument("--once", action="store_true", help="exit after the next scan")
    args = p.parse_args(argv)
    config.ensure_dirs()
    hour, minute = args.at
    sched = BlockingScheduler()

    def job():
        scan_job(args.max_reels)
        if args.once:
            sched.shutdown(wait=False)

    sched.add_job(job, CronTrigger(hour=hour, minute=minute), id="daily_scan", max_instances=1,
                  coalesce=True, misfire_grace_time=3600)
    print(f"⏰ Daily scan scheduled for {hour:02d}:{minute:02d} every day. Ctrl+C to stop.")
    try:
        sched.start()
    except (KeyboardInterrupt, SystemExit):
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
