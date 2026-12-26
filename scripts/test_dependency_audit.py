import unittest
from datetime import timedelta
from unittest.mock import patch

from dependency_audit import ADVISORY, ALIAS, EXPIRES, evaluate, uses_feature


class AuditPolicyTests(unittest.TestCase):
    def setUp(self):
        self.advisory = {"id": ADVISORY, "aliases": [ALIAS], "fix_versions": []}
        self.dep = {"name": "pillow", "version": "13.0.0", "vulns": [self.advisory]}
        self.report = {"dependencies": [self.dep]}
        self.before = EXPIRES - timedelta(seconds=1)

    @patch("builtins.print")
    def test_warning_and_cutoff(self, output):
        self.assertEqual(evaluate(self.report, 1, self.before, False), 0)
        self.assertIn("::warning::", output.call_args_list[0].args[0])
        self.assertEqual(evaluate(self.report, 1, EXPIRES, False), 1)
        self.assertEqual(evaluate(self.report, 1, self.before, True), 1)
        self.advisory["fix_versions"] = ["13.0.1"]
        self.assertEqual(evaluate(self.report, 1, self.before, False), 1)
        self.dep["vulns"] = []
        self.assertEqual(evaluate(self.report, 0, EXPIRES, True), 0)

    @patch("builtins.print")
    def test_other_findings_block(self, output):
        self.dep["name"] = "other"
        self.report["dependencies"].append({"name": "pillow", "vulns": []})
        self.assertEqual(evaluate(self.report, 1, self.before, False), 1)
        self.dep["name"] = "pillow"
        self.dep["version"] = "13.0.1"
        self.assertEqual(evaluate(self.report, 1, self.before, False), 1)
        self.dep["version"] = "13.0.0"
        self.dep["vulns"].append(dict(self.advisory, id="another"))
        self.assertEqual(evaluate(self.report, 1, self.before, False), 1)

    def test_failed_audit(self):
        for report in ({"dependencies": []}, {"dependencies": [{"name": "pillow", "skip_reason": "offline"}]}):
            with self.assertRaises(RuntimeError):
                evaluate(report, 1, self.before, False)

    def test_import_guard(self):
        feature = "Image" + "Math"
        for code in ("import PIL." + feature, "from PIL import " + feature + " as m",
                     "from PIL import " + "*", "import_module('PIL." + feature + "')",
                     "import PIL._imaging" + "math"):
            self.assertTrue(uses_feature(code))
        self.assertFalse(uses_feature("from PIL import Image"))
