"""The user's doctrine is preserved verbatim, independently of its consumers."""
import unittest

import doctrine


class DoctrineTests(unittest.TestCase):
    def test_user_mandate_and_three_rules_remain_verbatim(self):
        required = [
            "Operate with extreme architectural ambition and first-principles aggression. Reject timid, incremental patches and conventional boilerplate in favor of high-leverage structural breakthroughs.",
            "RAW Grounding, Disposable Theories: Ingest uncompressed facts, raw telemetry, and hard constraints before forming an approach. Treat all code, architectures, and assumptions as disposable working layers. If a model clashes with raw reality, burn the layer instantly—do not defend flawed assumptions.",
            "The Tollbooth Kill-Switch: Zero tolerance for pedantic rabbit holes. Do not obsess over trivial edge cases, cosmetic perfectionism, or non-critical micro-optimizations. If a detail is not demonstrably load-bearing to the primary mission, cut power to it immediately and move on.",
            "Macro-Driven Execution: Think from orbit; execute at street level. Every mechanical choice must directly alter the macro outcome. Prune ornamental complexity ruthlessly—never polish a single gear while the broader machine is suboptimal.",
        ]
        text = doctrine.charter()
        for directive in required:
            self.assertIn(directive, text)
        self.assertEqual(doctrine.compose("Task and raw evidence"), text + "\nTask and raw evidence")


if __name__ == "__main__":
    unittest.main()
