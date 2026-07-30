import sys
import tempfile
import unittest
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS_DIR))

from lib.html_processor import A_JS_TAG, MIX_BRIDGE_TAG, process_game_html, validate_game_html


def packaged_game_html(script_src=None):
    if script_src:
        game_script = f'<script src="{script_src}"></script>'
    else:
        game_script = """<script>
const sanitizerFixture = "<html><body>fixture</body></html>";
const scaffolding = new Scaffolding.Scaffolding();
vm.loadProject("project-data");
</script>"""
    return f"""<!doctype html>
<html>
<head><title>Old title</title></head>
<body>
  <div id="loading"><h1 class="loading-text">Old loading title</h1></div>
  {game_script}
</body>
</html>"""


class HtmlProcessorTests(unittest.TestCase):
    def test_existing_result_bridge_is_upgraded(self):
        source = (
            '<html><head></head><body>'
            '<script src="/result-bridge.js?v=1" defer></script>'
            '<script>window.game = true</script></body></html>'
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "index.html"
            path.write_text(source)
            changes = process_game_html(path, "test-game", "Test Game")
            processed = path.read_text()
        self.assertIn("result bridge updated", changes)
        self.assertEqual(processed.count('/result-bridge.js?v=8'), 1)
        self.assertNotIn('/result-bridge.js?v=1', processed)

    def test_misplaced_attribution_is_repositioned_at_real_body_end(self):
        source = (
            '<html><head></head><body><script>'
            'const template = "</body>";'
            '</script><script src="/a.js?v=old"></script>'
            '<main>Game</main></body></html>'
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "index.html"
            path.write_text(source)
            changes = process_game_html(path, "test-game", "Test Game")
            processed = path.read_text()
        self.assertIn("a.js repositioned", changes)
        self.assertEqual(processed.count('/a.js?v=20260715a'), 1)
        self.assertGreater(processed.rfind('/a.js?v=20260715a'), processed.rfind('const template'))

    def process(self, html, title="New & <Safe> Title"):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        html_path = Path(temp_dir.name) / "index.html"
        html_path.write_text(html, encoding="utf-8")
        changes = process_game_html(html_path, "test-game", title)
        return html_path.read_text(encoding="utf-8"), changes

    def test_inline_body_string_does_not_receive_injected_tags(self):
        original = packaged_game_html()
        processed, _ = self.process(original)

        self.assertIn('const sanitizerFixture = "<html><body>fixture</body></html>";', processed)
        self.assertIn("const scaffolding = new Scaffolding.Scaffolding();", processed)
        self.assertNotIn('<script src="/script.js"></script>', processed)
        self.assertIn(MIX_BRIDGE_TAG, processed)
        self.assertNotIn("defer", MIX_BRIDGE_TAG)
        self.assertLess(processed.index(MIX_BRIDGE_TAG), processed.index("const sanitizerFixture"))
        self.assertGreater(processed.rfind(A_JS_TAG), processed.rfind("</script>", 0, processed.rfind(A_JS_TAG)))
        self.assertLess(processed.rfind(A_JS_TAG), processed.lower().rfind("</body>"))
        self.assertTrue(validate_game_html(processed, require_attribution=True))
        self.assertTrue(
            validate_game_html(
                processed,
                require_attribution=True,
                require_mix_bridge=True,
            )
        )

    def test_existing_external_script_is_preserved(self):
        processed, _ = self.process(packaged_game_html("script.js"))
        self.assertIn('<script src="script.js"></script>', processed)
        self.assertNotIn('<script src="/script.js"></script>', processed)

    def test_title_is_html_escaped(self):
        processed, _ = self.process(packaged_game_html())
        self.assertIn("<title>New &amp; &lt;Safe&gt; Title</title>", processed)
        self.assertIn(
            '<h1 class="loading-text">New &amp; &lt;Safe&gt; Title</h1>',
            processed,
        )

    def test_processing_is_idempotent(self):
        first, _ = self.process(packaged_game_html(), title="Stable")
        second, changes = self.process(first, title="Stable")
        self.assertEqual(first, second)
        self.assertEqual([], changes)

    def test_validator_can_require_result_bridge(self):
        with self.assertRaisesRegex(ValueError, "result bridge"):
            validate_game_html(
                packaged_game_html() + A_JS_TAG,
                require_attribution=True,
                require_mix_bridge=True,
            )

    def test_validator_rejects_startup_code_cut_out_of_script(self):
        original = packaged_game_html()
        broken = original.replace(
            "</body>",
            '  <script src="/a.js"></script>\n</body>',
            1,
        )
        with self.assertRaises(ValueError):
            validate_game_html(broken, require_attribution=True)


if __name__ == "__main__":
    unittest.main()
