from pathlib import Path
import tempfile
import unittest

import koth_constraints as constraints
import koth_git as kg


class KothConstraintTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        kg.git(self.root, "init", "-q")
        self.write({"src/main.py": "import math\nclass Layer:\n    pass\ndef source():\n    return 1\ndef consume():\n    return source()\n",
                    "src/helper.js": "export const value = 1;\n"})
        kg.git(self.root, "add", ".")
        kg.git(self.root, "commit", "-qm", "seed")
        self.seed = kg.text(self.root, "rev-parse", "HEAD")
        self.contract = {"workspace": str(self.root), "seed": self.seed, "scope": ["src"],
                         "metrics": [{"name": "latency", "direction": "min"}]}
        self.score = {"eligible": True, "metrics": {"latency": 8}}

    def tearDown(self):
        self.directory.cleanup()

    def write(self, files):
        for name, value in files.items():
            path = self.root / name
            if value is None:
                path.unlink(missing_ok=True)
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(value)

    def candidate(self, files):
        kg.git(self.root, "reset", "--hard", self.seed)
        self.write(files)
        kg.git(self.root, "add", "-A")
        kg.git(self.root, "commit", "-qm", "candidate")
        return kg.text(self.root, "rev-parse", "HEAD")

    def choose(self, slot=0, attempt=0, score=None):
        return constraints.choose(self.contract, self.seed, score or self.score, slot, attempt)

    def test_slots_and_attempts_rotate_concrete_constraints(self):
        self.assertEqual([self.choose(attempt=i)["kind"] for i in range(5)], list(constraints.KINDS))
        self.assertEqual(self.choose(slot=2, attempt=3)["kind"], "half_lines")
        self.assertEqual(self.choose(2)["name"], "Layer")
        self.assertEqual(self.choose(3)["caller"], "consume")
        self.assertEqual(self.choose(4)["target"], 4)
        self.assertEqual(self.choose(4, score={"metrics": {"latency": 0}})["kind"], "half_lines")

    def test_half_lines_counts_scoped_nonblank_code(self):
        bound = self.choose()
        self.assertEqual(bound["max_lines"], 4)
        self.assertIsNotNone(constraints.violation(self.contract, self.seed, bound))
        candidate = self.candidate({"src/main.py": "\n\ndef source(): return 1\n\n"})
        self.assertIsNone(constraints.violation(self.contract, candidate, bound))

    def test_new_python_and_literal_js_imports_are_rejected(self):
        bound = self.choose(1)
        self.assertEqual(bound["imports"], ["math"])
        candidate = self.candidate({"src/main.py": (self.root / "src/main.py").read_text() + "import os\n"})
        self.assertIn("os", constraints.violation(self.contract, candidate, bound))
        candidate = self.candidate({"src/helper.js": 'import value from "new-module";\nexport {value};\n'})
        self.assertIn("new-module", constraints.violation(self.contract, candidate, bound))
        candidate = self.candidate({"src/helper.js": "const loaded = import(moduleName);\n"})
        self.assertIn("cannot be verified", constraints.violation(self.contract, candidate, bound))
        candidate = self.candidate({"src/helper.js": '''// import value from "new-module";
export const label = "require('another-module')";
'''})
        self.assertIsNone(constraints.violation(self.contract, candidate, bound))

    def test_named_layer_removal_is_verified_from_python_ast(self):
        bound = self.choose(2)
        self.assertIn("named definition remains", constraints.violation(self.contract, self.seed, bound))
        candidate = self.candidate({"src/main.py": "import math\ndef source():\n    return 1\ndef consume():\n    return source()\n"})
        self.assertIsNone(constraints.violation(self.contract, candidate, bound))

    def test_flow_requires_exclusive_reversal_of_named_call_edge(self):
        bound = self.choose(3)
        self.assertIsNotNone(constraints.violation(self.contract, self.seed, bound))
        candidate = self.candidate({"src/main.py": "def source():\n    return consume()\ndef consume():\n    return 1\n"})
        self.assertIsNone(constraints.violation(self.contract, candidate, bound))
        candidate = self.candidate({"src/main.py": "def source():\n    return consume()\ndef consume():\n    return source()\n"})
        self.assertIsNotNone(constraints.violation(self.contract, candidate, bound))

    def test_primary_target_uses_cached_score_and_fingerprint_normalizes_declaration(self):
        bound = self.choose(4)
        self.assertIsNone(constraints.violation(self.contract, self.seed, bound))
        self.assertIsNotNone(constraints.violation(self.contract, self.seed, bound, self.score))
        self.assertIsNone(constraints.violation(self.contract, self.seed, bound, {"metrics": {"latency": 4}}))
        self.assertEqual(constraints.fingerprint("  Pull   Index\n"), constraints.fingerprint("pull index"))
        self.assertNotEqual(constraints.fingerprint("pull index"), constraints.fingerprint("push index"))

    def test_unsupported_anchors_rotate_and_module_path_removal_is_concrete(self):
        seed = self.candidate({"src/main.py": None, "src/helper.js": "export const value = 1;\n",
                               "src/other.js": "export const other = 2;\n"})
        contract = {**self.contract, "seed": seed}
        layer = constraints.choose(contract, seed, self.score, 2, 0)
        self.assertEqual(layer["kind"], "remove_layer")
        self.assertNotIn("name", layer)
        self.assertIn("named module path remains", constraints.violation(contract, seed, layer))
        self.write({layer["path"]: None})
        kg.git(self.root, "add", "-A")
        kg.git(self.root, "commit", "-qm", "remove module")
        candidate = kg.text(self.root, "rev-parse", "HEAD")
        self.assertIsNone(constraints.violation(contract, candidate, layer))
        self.assertEqual(constraints.choose(contract, seed, self.score, 3, 0)["kind"], "double_primary")


if __name__ == "__main__":
    unittest.main()
