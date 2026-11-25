import argparse
from contextlib import contextmanager
import logging
import os
import sys

from src.collect import ROOT, collect


@contextmanager
def run_lock():
    with (ROOT / "logs/run.lock").open("a+b") as handle:
        handle.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def main():
    parser = argparse.ArgumentParser(description="ALZZA AI 평택시 상권 분석")
    parser.add_argument("command", choices=["collect", "build", "all"], default="all", nargs="?")
    parser.add_argument("--strict", action="store_true", help="원격 수집 실패 시 빌드 생략")
    args = parser.parse_args()
    try:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
    except ImportError:
        pass
    (ROOT / "logs").mkdir(exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", handlers=[
        logging.FileHandler(ROOT / "logs/alzza.log", encoding="utf-8"), logging.StreamHandler()])
    try:
        with run_lock():
            failures = collect() if args.command in {"collect", "all"} else {}
            if failures and (args.strict or args.command == "collect"):
                return 2
            if args.command not in {"build", "all"}:
                return 0
            from src.build import build
            build()
    except Exception:
        logging.exception("실행 실패")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
