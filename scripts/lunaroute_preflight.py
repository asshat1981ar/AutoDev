"""Optional read-only Phase 3 LunaRoute preflight; no network or execution authority."""
import argparse
import json
import sys
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bridge", type=Path, required=True)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("tasks", type=Path)
    args = parser.parse_args()
    bridge = args.bridge.expanduser().resolve(strict=True)
    if not (bridge / "phase3" / "preflight.py").is_file():
        parser.error("Install reviewed LunaRoute Phase 3 r2 package first")
    if args.tasks.stat().st_size > 65536:
        parser.error("Task manifest exceeds 64 KiB")
    sys.path.insert(0, str(bridge))
    from phase3.preflight import plan_read_only
    result = plan_read_only(args.db.expanduser(), "autodev", json.loads(args.tasks.read_text(encoding="utf-8")))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
