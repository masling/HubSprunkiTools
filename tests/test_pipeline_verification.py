import unittest

from lib.pipeline import _strip_cloudflare_beacon


class CloudflareVerificationTests(unittest.TestCase):
    def test_strips_only_cloudflare_browser_insights_beacon(self):
        original = (
            b'<script src="/result-bridge.js?v=1" defer></script>\n'
            b'<script src="/a.js"></script>\n</body>\n</html>\n'
        )
        served = (
            b'<script src="/result-bridge.js?v=1" defer></script>\n'
            b'<script src="/a.js"></script>\n'
            b'<script defer src="https://static.cloudflareinsights.com/'
            b'beacon.min.js/v123" integrity="sha512-test" '
            b'data-cf-beacon=\'{"token":"abc"}\' crossorigin="anonymous"></script>\n'
            b'</body>\n</html>\n'
        )
        self.assertEqual(_strip_cloudflare_beacon(served), original)

    def test_keeps_unrelated_scripts(self):
        html = (
            b'<script src="https://example.com/beacon.min.js/v123" '
            b'data-cf-beacon="x"></script>\n</body>'
        )
        self.assertEqual(_strip_cloudflare_beacon(html), html)


if __name__ == "__main__":
    unittest.main()
