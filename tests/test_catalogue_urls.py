"""Non-ASCII catalogue entries must not interrupt the weekly report."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.parse import quote

from tools import check_links


class CatalogueURLs(unittest.TestCase):
    def test_kostroma_unicode_path_is_encoded_for_http(self):
        catalogue = json.loads(check_links.CAT.read_text(encoding="utf-8"))
        url = next(s["url"] for s in catalogue if s["id"] == "kostroma_diocesan_press")
        with patch.object(check_links.urllib.request, "urlopen") as get:
            get.return_value.__enter__.return_value.status = 200
            self.assertEqual(check_links.check(url), ("ok", 200))
        request = get.call_args.args[0]
        self.assertEqual(request.selector, quote("/периодические-издания"))

    def test_idn_port_existing_escapes_and_search_query_are_preserved(self):
        url = "https://пример.рф:8443/архив%20А?q=Иван+Иванов&ref=%2F#фрагмент"
        self.assertEqual(check_links._request_url(url),
                         "https://xn--e1afmkfd.xn--p1ai:8443/" + quote("архив") + "%20" + quote("А")
                         + "?q=" + quote("Иван") + "+" + quote("Иванов") + "&ref=%2F")

    def test_invalid_redirect_is_reported_alongside_other_results(self):
        with tempfile.TemporaryDirectory() as work:
            catalogue = Path(work) / "sources.json"
            report = Path(work) / "report.json"
            catalogue.write_text(json.dumps([{"id": "bad", "url": "https://example.org/bad"},
                                             {"id": "good", "url": "https://example.org/good"}]))

            def open_url(request, timeout):
                if request.selector == "/bad":
                    raise check_links.InvalidURL("invalid redirect")
                response = MagicMock()
                response.__enter__.return_value.status = 200
                return response

            with patch.object(check_links, "CAT", catalogue), patch("sys.argv", ["check_links", "--json", str(report)]), \
                    patch.object(check_links.urllib.request, "urlopen", side_effect=open_url), \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(check_links.main(), 1)
            bad, good = json.loads(report.read_text())
            self.assertEqual(bad[2], "dead")
            self.assertIn("invalid redirect", bad[3])
            self.assertEqual(good[2:], ["ok", 200])
