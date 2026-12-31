import base64
import unittest
from email.message import EmailMessage

from email_render import sanitize_email
from providers import _parse_full, GraphAdapter, ProviderError

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jfV0AAAAASUVORK5CYII=")

class EmailRenderTests(unittest.TestCase):
    def test_sanitized_layout_and_remote_images(self):
        source = """<head><title>Hidden</title><base href="http://bad.test"></head><body>
        <table cellpadding="10"><tr><td style="color: #123; background-image: url(https://bad.test); padding: 12px"><b>Hi &amp; bye</b></td></tr></table>
        <script>steal()</script><svg><script>bad()</script></svg><form action="https://bad.test"><input></form>
        <img src="https://example.test/photo.png?a=1&amp;b=2" srcset="https://bad.test/pixel" onerror="steal()">
        <img src="http://example.test/insecure"><img src="data:image/svg+xml;base64,PHN2Zz4=">
        <a href="javascript:alert(1)">Bad</a><a href="https://example.test/hello">Good</a></body>"""
        html, count = sanitize_email(source)
        self.assertEqual(count, 1)
        for expected in ('<table cellpadding="10">', '<b>Hi &amp; bye</b>', 'color:#123;padding:12px',
                         'data-harbor-remote-src="https://example.test/photo.png?a=1&amp;b=2"', 'target="_blank"', 'rel="noopener noreferrer"'):
            self.assertIn(expected, html)
        for forbidden in ("<script", "steal()", "<svg", "<form", "srcset", "onerror", "background-image", "javascript:", "data:image/svg", ' src="https:', "bad.test", "Hidden"):
            self.assertNotIn(forbidden, html)

    def test_mime_alternative_and_inline_cid(self):
        m = EmailMessage()
        m.set_content("Plain fallback")
        m.add_alternative('<h2>Styled</h2><img src="cid:Logo%40Example">', subtype="html")
        m.get_payload()[1].add_related(PNG, maintype="image", subtype="png", cid="<logo@example>")
        detail, _ = _parse_full(m.as_bytes())
        self.assertIn("Plain fallback", detail["body"])
        self.assertIn("logo@example", detail["inline_images"])
        html, count = sanitize_email(detail["html_raw"], detail["inline_images"])
        self.assertEqual(count, 0)
        self.assertIn('<h2>Styled</h2><img src="data:image/png;base64,', html)

    def test_cid_invalid_data_is_rejected(self):
        result, count = sanitize_email('<img src="cid:evil"><img src="data:image/png;base64,SGVsbG8=">', {"evil":"data:image/svg+xml;base64,PHN2Zz4="})
        self.assertNotIn(' src=', result)
        self.assertEqual(count, 0)

    def test_graph_inline_only_and_missing_image(self):
        adapter = GraphAdapter({"id":"offline", "access_token":"mock-token"})
        calls = []
        def request(path, method="GET", payload=None, binary=False, body_type="text", timeout=25):
            calls.append((path, body_type))
            if "/attachments?" in path:
                return {"value":[{"id":"inline","contentType":"image/png","size":len(PNG),"isInline":True,"contentId":"<pic@local>"},
                                 {"id":"missing","contentType":"image/png","size":len(PNG),"isInline":True,"contentId":"other"}]}
            if path.endswith("/inline/$value"):
                return PNG
            if path.endswith("/missing/$value"):
                raise ProviderError("Missing image")
            return {"body":{"contentType":"html","content":'<p>Hi</p><img src="cid:Pic%40local"><img src="cid:other">'}, "hasAttachments":False}
        adapter._request = request
        result = adapter.read({"_graph_id":"fake"})
        self.assertEqual(calls[0][1], "html")
        self.assertEqual(list(result["inline_images"]), ["pic@local"])
        self.assertIn("could not load", result["attachments_error"])
        self.assertIn("Hi", result["body"])
        self.assertTrue(any("/attachments?" in call[0] for call in calls))
        html, count = sanitize_email(result["html_raw"], result["inline_images"])
        self.assertIn("data:image/png;base64,", html)
        self.assertEqual(count, 0)

    def test_reject_oversize_and_external_css(self):
        self.assertEqual(sanitize_email("x"*1048577), ("", 0))
        html, _ = sanitize_email('<style>@import "https://bad.test"</style><p style="background-color:red; font-size:14px; color:var(--x);background-image:url(x)">Hi</p>')
        self.assertEqual(html, '<p style="background-color:red;font-size:14px">Hi</p>')

    def test_graph_attachment_failure_preserves_message_body(self):
        adapter = GraphAdapter({"id":"offline", "access_token":"mock-token"})
        def request(path, **kwargs):
            if "/attachments?" in path:
                raise ProviderError("Temporary attachment error")
            return {"body":{"contentType":"html","content":"<p>Still readable</p>"}, "hasAttachments":True}
        adapter._request = request
        result = adapter.read({"_graph_id":"fake"})
        self.assertEqual(result["body"], "Still readable")
        self.assertIn("could not load", result["attachments_error"])

if __name__ == "__main__":
    unittest.main()
