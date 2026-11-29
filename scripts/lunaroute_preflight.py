"""Optional offline LunaRoute Phase 2 preflight. No network, provider mutation or execution authority.
Boundary: docs/architecture/model-fabric.md and skill-routing.md: advisory preflight after DispatchPlan and before ModelProvider selection; ForgeCore retains all ExecutionAuthority and approval checks.
Requires the separately installed and reviewed LunaRoute Phase 2 bridge.
Usage: python scripts/lunaroute_preflight.py --bridge ~/lunaroute-phase2 --db ~/.lunaroute-router.sqlite tasks.json
"""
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
    if not (bridge / "phase2.py").is_file() or not (bridge / "integrations" / "projects.py").is_file():
        parser.error("Install the reviewed LunaRoute Phase 2 package first")
    if args.tasks.stat().st_size > 65536:
        parser.error("Task manifest exceeds 64 KiB")
    sys.path.insert(0, str(bridge))
    from phase2 import Store
    from integrations.projects import project_plan
    store = Store(args.db.expanduser())
    try:
        result = project_plan(store, "autodev", json.loads(args.tasks.read_text(encoding="utf-8")))
        print(json.dumps(result, indent=2))
    finally:
        store.close()

if __name__ == "__main__":
    main()
