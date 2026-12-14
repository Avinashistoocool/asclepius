"""Tests for scripts/rulecheck.py and scripts/install_hooks.py (stdlib unittest)."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import rulecheck as rc  # noqa: E402


def ids(findings, sev=None):
    return sorted({f.check for f in findings if sev is None or f.severity == sev})


FLEET = """drones:
  - {name: S1, sysid: 1, video: {type: walksnail-hd, channel: 1}}
  - {name: D1, sysid: 2, video: {type: %s, channel: %s}}
"""


class FleetTests(unittest.TestCase):
    def test_all_video_ok(self):
        self.assertEqual(rc.check_file("config/f.yaml", FLEET % ("analog", 5843)), [])

    def test_none_video_is_risk(self):
        f = rc.check_file("config/f.yaml", FLEET % ("none", 0))
        self.assertEqual([(x.check, x.severity) for x in f], [("R8.14-VIDEO", "RISK")])

    def test_no_video_anywhere_is_fail(self):
        y = "drones:\n  - name: A\n    sysid: 1\n  - name: B\n    sysid: 2\n    video: {type: none}\n"
        self.assertIn("R8.14-VIDEO", ids(rc.check_file("f.yaml", y), "FAIL"))

    def test_rf_band(self):
        self.assertEqual(ids(rc.check_file("f.yaml", FLEET % ("analog", 5658))), ["RF-BAND"])
        self.assertEqual(ids(rc.check_file("f.yaml", FLEET % ("analog", 5880))), ["RF-BAND"])

    def test_duplicate_sysid_and_single_drone(self):
        y = "drones:\n  - {name: A, sysid: 1, video: {type: analog}}\n  - {name: B, sysid: 1, video: {type: analog}}\n"
        self.assertEqual(ids(rc.check_file("f.yaml", y), "FAIL"), ["FLEET-SYSID"])
        y1 = "drones:\n  - {name: A, sysid: 1, video: {type: analog}}\n"
        self.assertEqual(ids(rc.check_file("f.yaml", y1), "FAIL"), ["R8.8-DRONES"])

    def test_yaml_block_in_markdown(self):
        md = "text\n```yaml\n" + FLEET % ("none", 0) + "```\n"
        f = rc.check_file("docs/software/X.md", md)
        self.assertEqual([(x.check, x.line) for x in f], [("R8.14-VIDEO", 5)])

    def test_allow_pragma(self):
        y = FLEET % ("none", 0)
        y = y.replace("channel: 0}}", "channel: 0}}  # rulecheck: allow R8.14-VIDEO bench rig")
        self.assertEqual(rc.check_file("f.yaml", y), [])


class CodeTests(unittest.TestCase):
    def test_command_allowlist(self):
        self.assertEqual(rc.check_file("gcs/ui.py", 'COMMANDS = ("RECALL", "ABORT")\n'), [])
        f = rc.check_file("gcs/ui.py", 'COMMANDS = ("RTL", "LOITER")\n')
        self.assertEqual(ids(f, "FAIL"), ["A1180-CMD"])

    def test_offline(self):
        self.assertEqual(ids(rc.check_file("gcs/a.js", 'L.tileLayer("https://tile.openstreetmap.org/{z}")'),
                             "FAIL"), ["OFFLINE"])
        ok = ('fetch("http://localhost:8000/x"); ws = "ws://127.0.0.1:9";\n'
              '<svg xmlns="http://www.w3.org/2000/svg">\n// see https://example.com\n')
        self.assertEqual(rc.check_file("gcs/a.html", ok), [])
        link = '<a href="https://github.com/x">repo</a>'
        self.assertEqual(ids(rc.check_file("gcs/a.html", link), "RISK"), ["OFFLINE"])
        self.assertEqual(rc.check_file("docs/index.html", 'src="https://fonts.googleapis.com/x"'), [])


class DocTests(unittest.TestCase):
    def doc(self, text, path="docs/architecture/X.md"):
        return rc.check_file(path, text)

    def test_companion(self):
        self.assertEqual(ids(self.doc("Detection runs on the companion computer."), "FAIL"), ["NO-COMPANION"])
        self.assertEqual(self.doc("There is no companion computer or RPi on the drones."), [])
        self.assertEqual(self.doc("See the companion paper for the proofs."), [])
        self.assertEqual(ids(self.doc("Runs on a Jetson.", "notes/x.md"), "RISK"), ["NO-COMPANION"])

    def test_wrapped_negation(self):
        self.assertEqual(self.doc("Tiles are cached. Nothing uses\n  internet or cloud at runtime."), [])

    def test_gcs_and_operator(self):
        self.assertEqual(ids(self.doc("A second GCS shows video.")), ["R8.13-GCS"])
        self.assertEqual(self.doc("Never a second GCS."), [])
        self.assertEqual(ids(self.doc("Two operators sit at C2.")), ["A1217-OPERATOR"])
        self.assertEqual(ids(self.doc("The operator restarts the planner.")), ["A1180-CMD"])
        self.assertEqual(self.doc("An operator restart costs −50, so Vishnu does it."), [])

    def test_rule_cite(self):
        self.assertEqual(ids(self.doc("Rule 8.14 requires a single GCS.")), ["RULE-CITE"])
        self.assertEqual(self.doc("Rule 8.13 requires a single GCS."), [])

    def test_drop_zone(self):
        self.assertEqual(ids(self.doc("Zone A ≤ 1.5 m earns 20.")), ["DROP-ZONE"])
        self.assertEqual(self.doc("Zone A ≤ 1 m, Zone B ≤ 2 m, Zone C ≤ 3 m."), [])
        self.assertEqual(ids(self.doc("aim offset 1.2 m"), "FAIL"), ["DROP-ZONE"])
        self.assertEqual(ids(self.doc("aim offset 0.7 m"), "RISK"), ["DROP-ZONE"])
        self.assertEqual(self.doc("aim offset 0.3 m"), [])

    def test_pad_auw_recall(self):
        self.assertEqual(ids(self.doc("a 10 × 10 ft pad")), ["R8.10-PAD"])
        self.assertEqual(self.doc("the 12 × 12 ft pad"), [])
        self.assertEqual(ids(self.doc("Fleet AUW 26.1 kg"), "FAIL"), ["R8.9-AUW"])
        self.assertEqual(ids(self.doc("Fleet AUW 23.0 kg"), "RISK"), ["R8.9-AUW"])
        self.assertEqual(self.doc("Fleet AUW 16.27 kg (limit ≤ 25 kg)"), [])
        self.assertEqual(ids(self.doc("recall at T+31:00"), "FAIL"), ["R4.41-TIME"])
        self.assertEqual(ids(self.doc("recall at T+20:00"), "RISK"), ["R4.41-TIME"])
        self.assertEqual(self.doc("recall at T+14:00"), [])

    def test_bom(self):
        csv_ok = "item,qty,mass_g\nframe,8,1500\nbattery,8,500\n"
        self.assertEqual(rc.check_file("hw/bom.csv", csv_ok), [])
        csv_bad = "item,qty,mass_kg\nframe,8,2.5\nbattery,8,1\n"
        self.assertEqual(ids(rc.check_file("hw/bom.csv", csv_bad), "FAIL"), ["R8.9-AUW"])

    def test_self_excluded(self):
        self.assertEqual(rc.check_file("docs/compliance/RULES_MATRIX.md", "a second GCS"), [])


class DriftTests(unittest.TestCase):
    def test_drift_py_and_yaml(self):
        self.assertEqual(rc.check_file("sanjeevani/x.py", "AIM_OFFSET_M = 0.3\nKEEPOUT_M = 8.0\n"), [])
        f = rc.check_file("sanjeevani/x.py", "AIM_OFFSET_M = 0.7  # old\nRELEASE_ALT_M = 4\n")
        self.assertEqual([(x.check, x.line) for x in f], [("ARCH-DRIFT", 1), ("ARCH-DRIFT", 2)])
        f = rc.check_file("config/p.yaml", "mission: {fence_margin_m: 8, keepout_m: 8.0}\n")
        self.assertEqual(len(f), 1)
        self.assertIn("D6", f[0].message)
        self.assertEqual(rc.check_file("docs/software/x.md", "fence_margin_m: 8"), [])

    def test_velocity_alignment(self):
        f = rc.check_file("sanjeevani/a.py", "m.set_position_target_local_ned_send(vx=1.0)\n")
        self.assertEqual(ids(f, "FAIL"), ["ARCH-DRIFT"])


@unittest.skipUnless(shutil.which("git"), "git not available")
class GitModeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.git("init", "-q")
        self.git("config", "user.email", "t@example.com")
        self.git("config", "user.name", "t")
        self.git("config", "core.autocrlf", "false")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def git(self, *a):
        return subprocess.run(["git", *a], cwd=self.tmp, capture_output=True, text=True, check=True).stdout

    def write(self, path, text):
        full = os.path.join(self.tmp, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)

    def test_staged_blocks_only_staged_fails(self):
        self.write("docs/architecture/old.md", "Runs on the companion computer.\n")
        self.git("add", ".")
        self.git("commit", "-qm", "base", "--no-verify")
        self.write("docs/architecture/new.md", "All good, 12 × 12 ft pad.\n")
        self.git("add", "docs/architecture/new.md")
        _, blocking = rc.run("staged", cwd=self.tmp)
        self.assertEqual(blocking, [])
        _, blocking = rc.run("staged", cwd=self.tmp, block_all=True)
        self.assertEqual([f.check for f in blocking], ["NO-COMPANION"])
        # the index, not the working tree, is checked
        self.write("docs/architecture/new.md", "A second GCS.\n")
        _, blocking = rc.run("staged", cwd=self.tmp)
        self.assertEqual(blocking, [])
        self.git("add", "docs/architecture/new.md")
        _, blocking = rc.run("staged", cwd=self.tmp)
        self.assertEqual([f.check for f in blocking], ["R8.13-GCS"])

    def test_ref_mode(self):
        self.write("config/f.yaml", FLEET % ("analog", 5658))
        self.git("add", ".")
        self.git("commit", "-qm", "x", "--no-verify")
        findings, blocking = rc.run("ref", ref="HEAD", cwd=self.tmp)
        self.assertIn("RF-BAND", ids(findings))
        self.assertEqual(blocking, [])

    def test_hook_install_and_uninstall(self):
        script = os.path.join(ROOT, "scripts", "install_hooks.py")
        hook = os.path.join(self.tmp, ".git", "hooks", "pre-commit")
        self.write(".git/hooks/pre-commit", "#!/bin/sh\necho old\n")
        out = subprocess.run([sys.executable, script], cwd=self.tmp, capture_output=True, text=True, check=True)
        self.assertIn("previous hook saved", out.stdout)
        with open(hook, encoding="utf-8") as fh:
            self.assertIn("rulecheck.py\" --staged", fh.read())
        subprocess.run([sys.executable, script, "--uninstall"], cwd=self.tmp, check=True, capture_output=True)
        with open(hook, encoding="utf-8") as fh:
            self.assertIn("echo old", fh.read())


if __name__ == "__main__":
    unittest.main()
