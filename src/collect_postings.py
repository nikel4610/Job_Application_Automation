"""Collect local postings and search filtered job boards."""

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

if not __package__:  # Support python src/collect_postings.py as well as -m.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.collection.ingest import collect
from src.job_store import DATA, SITES


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--discover", type=Path, metavar="CONFIG")
    mode.add_argument("--import-files", nargs="+", type=Path, metavar="PATH")
    parser.add_argument("--sites", nargs="+", choices=SITES, default=SITES)
    parser.add_argument("--details", type=int, default=0, help="Number of new Saramin pages to check")
    args = parser.parse_args()
    if args.details < 0 or (args.details and not args.discover):
        parser.error("--details requires discovery and a nonnegative count")
    if args.discover:
        config = json.loads(args.discover.read_text(encoding="utf-8-sig"))
        from src.collection.site_search import discover

        report = discover(config, args.sites, args.details, DATA)
        folder = DATA / "discovery"
        folder.mkdir(exist_ok=True)
        output = folder / datetime.now().strftime("%Y%m%d-%H%M%S-%f.json")
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
        for run in report["searches"]:
            print(run["platform"], run["status"], run.get("count"), run.get("reason", ""))
        print(output, len(report["items"]))
        return int(
            any(run["status"] == "error" for run in report["searches"])
            or any(row["status"] == "detail_error" for row in report["items"])
        )
    paths = []
    for arg in args.import_files:
        if not arg.is_dir():
            paths.append(arg)
            continue
        for path in sorted(arg.iterdir()):
            if path.suffix.lower() in (".html", ".htm") or (
                path.suffix.lower() == ".json"
                and not any(path.with_suffix(ext).exists() for ext in (".html", ".htm"))
            ):
                paths.append(path)
    if not paths:
        parser.error("no_inputs")
    results = list(collect(paths, DATA / "collected"))
    for result in results:
        print(json.dumps(result, ensure_ascii=False))
    return int(any(row["status"] in ("error", "stale") for row in results))


if __name__ == "__main__":
    raise SystemExit(main())
