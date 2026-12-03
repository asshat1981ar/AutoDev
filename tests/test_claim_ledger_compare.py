import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from scripts import claim_ledger_compare as cl
from scripts import check_harness_drift as drift

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "claim_ledger_compare.py"
MAP_PATH = ROOT / "scripts" / "boundary_map.json"
BOUNDARY_MAP = cl.load_map(MAP_PATH)

NO_IMPACT = """## Trust-boundary impact

- [x] No trusted execution or authorization changes
- [ ] Trusted-boundary impact present (check all applicable categories below)
  - [ ] ForgeCore / Workspace / AuthorizationGrant changed
  - [ ] MCP / HTTP / SSE / RPC boundary changed
  - [ ] Protocol identity / provenance / evidence changed
  - [ ] Kotlin Multiplatform boundary changed

### Commands run

python -m unittest discover -s tests
"""


def impact_body(*checked: str, commands: bool = True) -> str:
    labels = [
        "ForgeCore / Workspace / AuthorizationGrant changed",
        "MCP / HTTP / SSE / RPC boundary changed",
        "Protocol identity / provenance / evidence changed",
        "Kotlin Multiplatform boundary changed",
    ]
    nested = "\n".join(f"  - [{'x' if label in checked else ' '}] {label}" for label in labels)
    body = (
        "## Trust-boundary impact\n\n"
        "- [ ] No trusted execution or authorization changes\n"
        "- [x] Trusted-boundary impact present (check all applicable categories below)\n"
        f"{nested}\n\n"
    )
    if commands:
        body += "### Commands run\n\ncargo test --workspace\n"
    return body


FORGE = "ForgeCore / Workspace / AuthorizationGrant changed"
KMP = "Kotlin Multiplatform boundary changed"
FORGE_FILE = "crates/forge-core/src/policy.rs"


class VerdictTests(unittest.TestCase):
    def evaluate(self, body, changed, patch=""):
        return cl.evaluate(body, changed, BOUNDARY_MAP, patch)

    def test_honest_pr_passes(self):
        result = self.evaluate(NO_IMPACT, ["README.md", "tests/test_x.py"])
        self.assertEqual(result["verdict"], "PASS")
        self.assertEqual(result["declared"], "none")
        self.assertEqual(result["derived"], "none")

    def test_boundary_lie_fails(self):
        result = self.evaluate(NO_IMPACT, [FORGE_FILE])
        self.assertEqual(result["verdict"], "FAIL")
        self.assertIn("forgecore", result["fails"][0])
        self.assertEqual(result["derived"], "forgecore")

    def test_declared_one_box_touched_another_fails(self):
        result = self.evaluate(impact_body(KMP), [FORGE_FILE])
        self.assertEqual(result["verdict"], "FAIL")
        self.assertIn("forgecore", result["fails"][0])

    def test_correct_declaration_passes(self):
        result = self.evaluate(impact_body(FORGE), [FORGE_FILE])
        self.assertEqual(result["verdict"], "PASS")

    def test_over_declared_warns(self):
        result = self.evaluate(impact_body(FORGE, KMP), [FORGE_FILE])
        self.assertEqual(result["verdict"], "WARN")
        self.assertTrue(any("not touched: kmp" in w for w in result["warns"]))

    def test_missing_commands_warns_only(self):
        result = self.evaluate(impact_body(FORGE, commands=False), [FORGE_FILE])
        self.assertEqual(result["verdict"], "WARN")
        self.assertEqual(result["fails"], [])

    def test_missing_declaration_with_boundary_touched_fails(self):
        self.assertEqual(self.evaluate(None, [FORGE_FILE])["verdict"], "FAIL")
        self.assertEqual(self.evaluate("no template here", [FORGE_FILE])["verdict"], "FAIL")

    def test_unmapped_forge_import_warns(self):
        patch = (
            "diff --git a/crates/autodev-eval/src/lib.rs b/crates/autodev-eval/src/lib.rs\n"
            "+++ b/crates/autodev-eval/src/lib.rs\n"
            "+use forge_core::policy::Rule;\n"
        )
        result = self.evaluate(NO_IMPACT, ["crates/autodev-eval/src/lib.rs"], patch)
        self.assertEqual(result["verdict"], "WARN")
        self.assertTrue(any("unmapped boundary candidate" in w for w in result["warns"]))

    def test_edited_sequence_has_no_cached_verdict(self):
        changed = [FORGE_FILE]
        lie = self.evaluate(NO_IMPACT, changed)["verdict"]
        truth = self.evaluate(impact_body(FORGE), changed)["verdict"]
        lie_again = self.evaluate(NO_IMPACT, changed)["verdict"]
        self.assertEqual((lie, truth, lie_again), ("FAIL", "PASS", "FAIL"))


class CliTests(unittest.TestCase):
    def run_cli(self, body, changed, mode, draft=False, fork=False, patch=None):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            event = {
                "pull_request": {
                    "body": body,
                    "draft": draft,
                    "head": {"repo": {"full_name": "someone/fork" if fork else "o/r"}},
                }
            }
            (tmp / "event.json").write_text(json.dumps(event), encoding="utf-8")
            (tmp / "changed.txt").write_text("\n".join(changed) + "\n", encoding="utf-8")
            cmd = [
                sys.executable, "-I", str(SCRIPT),
                "--event", str(tmp / "event.json"),
                "--map", str(MAP_PATH),
                "--changed-files", str(tmp / "changed.txt"),
                "--mode", mode,
                "--summary", str(tmp / "summary.md"),
                "--ledger", str(tmp / "ledger.json"),
            ]
            proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
            ledger_path = tmp / "ledger.json"
            ledger = json.loads(ledger_path.read_text()) if ledger_path.exists() else None
            summary = (tmp / "summary.md").read_text() if (tmp / "summary.md").exists() else ""
            return proc, ledger, summary

    def test_warn_mode_never_blocks(self):
        proc, ledger, _ = self.run_cli(NO_IMPACT, [FORGE_FILE], "warn")
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(ledger["verdict"], "FAIL")
        self.assertIn("::warning::", proc.stdout)

    def test_enforce_mode_blocks_lie_only(self):
        self.assertEqual(self.run_cli(NO_IMPACT, [FORGE_FILE], "enforce")[0].returncode, 1)
        self.assertEqual(self.run_cli(impact_body(FORGE), [FORGE_FILE], "enforce")[0].returncode, 0)
        self.assertEqual(self.run_cli(impact_body(FORGE, KMP), [FORGE_FILE], "enforce")[0].returncode, 0)

    def test_draft_and_fork_inputs_still_yield_verdict(self):
        for kwargs in ({"draft": True}, {"fork": True}):
            proc, ledger, _ = self.run_cli(NO_IMPACT, [FORGE_FILE], "enforce", **kwargs)
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(ledger["verdict"], "FAIL")

    def test_summary_first_line_is_phone_friendly(self):
        _, _, summary = self.run_cli(NO_IMPACT, [FORGE_FILE], "warn")
        self.assertEqual(summary.splitlines()[0], "declared: none | derived: forgecore")

    def test_ledger_has_hashes_and_counts_only(self):
        _, ledger, _ = self.run_cli(NO_IMPACT, [FORGE_FILE], "warn")
        dumped = json.dumps(ledger)
        self.assertNotIn("policy.rs", dumped)
        self.assertNotIn("No trusted execution", dumped)
        self.assertEqual(len(ledger["body_sha256"]), 64)
        self.assertEqual(len(ledger["changed_files_sha256"]), 64)

    def test_crash_exits_2_not_1(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "event.json"
            bad.write_text("{not json", encoding="utf-8")
            (Path(tmp) / "c.txt").write_text("", encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, "-I", str(SCRIPT), "--event", str(bad), "--map", str(MAP_PATH),
                 "--changed-files", str(Path(tmp) / "c.txt"), "--mode", "enforce"],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(proc.returncode, 2)

    def test_imports_come_from_the_script_directory(self):
        self.assertEqual(cl.TRUSTED_SCRIPTS, ROOT / "scripts")
        self.assertIn(str(cl.TRUSTED_SCRIPTS), sys.path)


class DriftTests(unittest.TestCase):
    def test_label_table_matches_pr_template(self):
        template = (ROOT / ".github" / "PULL_REQUEST_TEMPLATE.md").read_text(encoding="utf-8")
        nested = [
            line.strip()[6:].strip()
            for line in template.splitlines()
            if line.startswith("  - [ ] ") and line.rstrip().endswith("changed")
        ]
        self.assertEqual(len(nested), 4)
        for label in nested:
            self.assertIn(label, cl.LABEL_TABLE)
        self.assertEqual(set(cl.LABEL_TABLE), set(nested))
        for top in ("No trusted execution or authorization changes", "Trusted-boundary impact present"):
            self.assertIn(top, template)

    def test_real_boundary_map_matches_agents_md(self):
        errors: list[str] = []
        drift.check_boundary_map(errors, False)
        self.assertEqual(errors, [])

    def test_map_drift_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            drifted = Path(tmp) / "map.json"
            drifted.write_text(json.dumps({"forgecore": ["crates/not-in-agents/src/**"]}), encoding="utf-8")
            errors: list[str] = []
            drift.check_boundary_map(errors, False, drifted)
            self.assertTrue(any("not in AGENTS.md" in e for e in errors))

    def test_protocol_entry_is_not_compared(self):
        with tempfile.TemporaryDirectory() as tmp:
            only_protocol = Path(tmp) / "map.json"
            only_protocol.write_text(json.dumps({"protocol": ["totally/new/**"]}), encoding="utf-8")
            errors: list[str] = []
            drift.check_boundary_map(errors, False, only_protocol)
            self.assertEqual(errors, [])


class EmitJsonTests(unittest.TestCase):
    def test_two_argument_form_still_works(self):
        with tempfile.TemporaryDirectory() as tmp:
            event = Path(tmp) / "e.json"
            event.write_text(json.dumps({"pull_request": {"body": NO_IMPACT}}), encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "validate_pr_evidence.py"), str(event)],
                capture_output=True, text=True, check=False,
            )
            self.assertIn(proc.returncode, (0, 1))
            self.assertNotEqual(proc.returncode, 2)

    def test_emit_json_writes_declaration(self):
        with tempfile.TemporaryDirectory() as tmp:
            event = Path(tmp) / "e.json"
            out = Path(tmp) / "d.json"
            event.write_text(json.dumps({"pull_request": {"body": impact_body(FORGE)}}), encoding="utf-8")
            subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "validate_pr_evidence.py"), str(event), "--emit-json", str(out)],
                capture_output=True, text=True, check=False,
            )
            declared = json.loads(out.read_text())
            self.assertTrue(declared["parse_ok"])
            self.assertEqual(declared["categories"], [FORGE])


if __name__ == "__main__":
    unittest.main()
