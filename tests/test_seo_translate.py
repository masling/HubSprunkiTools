import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from lib import seo_translate


class SeoTranslateTests(unittest.TestCase):
    @patch("lib.seo_translate.subprocess.run")
    @patch("lib.seo_translate._find_translation_node", return_value=Path("/opt/node/bin/node"))
    def test_accepts_completed_translation_job(self, find_node, run):
        run.return_value = SimpleNamespace(returncode=0, stdout='{"status": "completed"}', stderr="")

        success, _ = seo_translate.trigger_translation("game-id", ["de"], max_attempts=1)

        self.assertTrue(success)
        self.assertEqual(run.call_args.args[0][:2], ["/opt/node/bin/node", str(seo_translate.HUBSPRUNKI_DIR / "node_modules" / "tsx" / "dist" / "cli.mjs")])

    @patch("lib.seo_translate.subprocess.run")
    @patch("lib.seo_translate._find_translation_node", return_value=Path("/opt/node/bin/node"))
    def test_rejects_non_completed_translation_job(self, find_node, run):
        run.return_value = SimpleNamespace(returncode=0, stdout='{"status": "review_required"}', stderr="")

        success, output = seo_translate.trigger_translation("game-id", ["de"], max_attempts=1)

        self.assertFalse(success)
        self.assertIn("review_required", output)

    @patch("lib.seo_translate.subprocess.run")
    @patch("lib.seo_translate._find_translation_node", return_value=Path("/opt/node/bin/node"))
    def test_runs_locales_in_one_concurrent_batch(self, find_node, run):
        run.return_value = SimpleNamespace(returncode=0, stdout='{"status": "completed"}', stderr="")

        success, _ = seo_translate.trigger_translation("game-id", ["de", "ja"], max_attempts=1)

        self.assertTrue(success)
        self.assertEqual(run.call_count, 1)
        command = run.call_args.args[0]
        self.assertEqual(command[command.index("--locales") + 1], "de,ja")

    @patch("lib.seo_translate.subprocess.run")
    @patch("lib.seo_translate._find_translation_node", return_value=Path("/opt/node/bin/node"))
    def test_uses_a_long_outer_safety_timeout(self, find_node, run):
        run.return_value = SimpleNamespace(returncode=0, stdout='{"status": "completed"}', stderr="")

        success, _ = seo_translate.trigger_translation("game-id", ["de", "fr", "es", "it", "ja"])

        self.assertTrue(success)
        self.assertEqual(run.call_args.kwargs["timeout"], 2400)

    @patch("lib.seo_translate.subprocess.run")
    @patch("lib.seo_translate._find_translation_node", return_value=Path("/opt/node/bin/node"))
    def test_does_not_duplicate_node_retries_by_default(self, find_node, run):
        run.return_value = SimpleNamespace(
            returncode=0,
            stdout='{"status": "review_required"}',
            stderr="provider retries exhausted",
        )

        success, _ = seo_translate.trigger_translation("game-id", ["de", "ja"])

        self.assertFalse(success)
        self.assertEqual(run.call_count, 1)

    @patch("lib.seo_translate.subprocess.run")
    @patch("lib.seo_translate._find_translation_node", return_value=Path("/opt/node/bin/node"))
    def test_retries_a_transient_batch_failure(self, find_node, run):
        run.side_effect = [
            SimpleNamespace(returncode=0, stdout='{"status": "review_required"}', stderr="fetch failed"),
            SimpleNamespace(returncode=0, stdout='{"status": "completed"}', stderr=""),
        ]

        success, _ = seo_translate.trigger_translation("game-id", ["ja"], max_attempts=2)

        self.assertTrue(success)
        self.assertEqual(run.call_count, 2)


if __name__ == "__main__":
    unittest.main()
