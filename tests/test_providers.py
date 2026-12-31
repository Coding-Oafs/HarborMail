import base64
import hashlib
import imaplib
import json
import unittest
from contextlib import contextmanager
from email.message import EmailMessage
from unittest.mock import patch

import providers


def account(provider, **kw):
    return {"id": "test-account", "email": "a@example.org", "label": "Test", "provider": provider,
            "auth": "password", "password": "abcdefghijklmnop" if provider == "gmail" else "example", **kw}


class ProviderTests(unittest.TestCase):
    def test_gmail_app_password_normalizes_pasted_groupings(self):
        self.assertEqual(providers.normalize_gmail_app_password("abcd\u00a0efgh\tijkl\u200bm n o p\ufeff"), "abcdefghijklmnop")
        for invalid in ("short-example", "abcdefghijklmnopq", "abcdefghijklmno!", "abcdefghijklmnñp"):
            with self.assertRaises(providers.ProviderAuthError) as exc:
                providers.normalize_gmail_app_password(invalid)
            self.assertNotIn(invalid, str(exc.exception))

    def test_gmail_prefers_advertised_sasl_plain(self):
        class Conn:
            capabilities = ("IMAP4REV1", "AUTH=PLAIN")
            def authenticate(self, mechanism, respond):
                self.mechanism = mechanism
                self.response = respond(b"")
                self.next_response = respond(b"")
            def login(self, username, password): self.login_args = (username, password)
        adapter = providers.create_adapter(account("gmail", password="abcd efgh\u00a0ijkl mnop"))
        conn = Conn()
        adapter._imap_login(conn)
        self.assertEqual((conn.mechanism, conn.response, conn.next_response), ("PLAIN", b"\x00a@example.org\x00abcdefghijklmnop", b""))
        self.assertFalse(hasattr(conn, "login_args"))
        conn.capabilities = ("IMAP4REV1",)
        adapter._imap_login(conn)
        self.assertEqual(conn.login_args, ("a@example.org", "abcdefghijklmnop"))
        conn.capabilities = ("IMAP4REV1", "LOGINDISABLED")
        with self.assertRaisesRegex(providers.ProviderAuthError, "Google OAuth"):
            adapter._imap_login(conn)

    def test_gmail_auth_rejection_safe_diagnostics_no_retry(self):
        adapter = providers.create_adapter(account("gmail"))
        class Conn:
            capabilities = ("AUTH=PLAIN",)
            attempts = 0
            def authenticate(self, *a):
                self.attempts += 1
                raise imaplib.IMAP4.error("[AUTHENTICATIONFAILED] invalid credentials PRIVATE_FIXTURE")
            def login(self, *a): self.attempts += 1
            def logout(self): pass
        conn = Conn()
        with patch("providers.imaplib.IMAP4_SSL", return_value=conn):
            with self.assertRaisesRegex(providers.ProviderAuthError, "AUTHENTICATIONFAILED") as exc:
                with adapter._imap(): pass
        self.assertEqual(conn.attempts, 1)
        self.assertNotIn("PRIVATE_FIXTURE", str(exc.exception))
        self.assertIn("browser security check", str(providers.gmail_auth_error("[ALERT] Please log in via your web browser")))
        self.assertIn("app-specific password", str(providers.gmail_auth_error("[ALERT] Application-specific password required")))
        self.assertIn("OAuth authorization", str(providers.gmail_auth_error("[AUTHENTICATIONFAILED]", True)))

    def test_transports(self):
        self.assertEqual(providers.create_adapter(account("gmail")).imap_host, "imap.gmail.com")
        self.assertEqual(providers.create_adapter(account("icloud")).smtp_host, "smtp.mail.me.com")
        self.assertIsInstance(providers.create_adapter(account("outlook", access_token="offline-test")), providers.GraphAdapter)
        with self.assertRaises(providers.ProviderError):
            providers.create_adapter(account("proton"))
        bridge = providers.create_adapter(account("proton", bridge_cert="00" * 32, imap_port=1149, smtp_port=1030, imap_host="bad.example"))
        self.assertEqual(bridge.imap_host, "127.0.0.1")
        self.assertEqual(bridge.imap_port, 1149)

    def test_bridge_pin(self):
        class Sock:
            def getpeercert(self, binary_form=False):
                self.assertion = binary_form
                return b"offline-only-cert"
        sock = Sock()
        fingerprint = hashlib.sha256(b"offline-only-cert").hexdigest()
        providers._pin_socket(sock, providers._bridge_pin(fingerprint))
        self.assertTrue(sock.assertion)
        with self.assertRaises(providers.ProviderError):
            providers._pin_socket(sock, providers._bridge_pin("00" * 32))

    def test_safe_plain_text_and_attachments(self):
        msg = EmailMessage()
        msg["Subject"] = "Test"
        msg["From"] = "Person <p@example.org>"
        msg["Reply-To"] = "different@example.org"
        msg.set_content("<p>Hello &amp; goodbye</p><script>steal()</script><img src='https://example.invalid/pixel'>", subtype="html")
        msg.add_attachment(b"test bytes", maintype="application", subtype="octet-stream", filename="report.txt")
        detail, attachments = providers._parse_full(msg.as_bytes())
        self.assertEqual(detail["body"], "Hello & goodbye")
        self.assertEqual(detail["reply_to"], "different@example.org")
        self.assertEqual(detail["attachments"][0]["name"], "report.txt")
        self.assertEqual(attachments[0][3], b"test bytes")

    def test_folder_special_use_and_fetch_parser(self):
        rows = [b'(\\HasNoChildren \\Sent) "/" "Sent Mail"', b'(\\HasNoChildren \\All) "/" "[Gmail]/All Mail"', b'(\\Trash) "/" Trash', b'(\\Noselect) "/" Parent']
        self.assertEqual(providers._folder_list(rows), {"inbox": "INBOX", "sent": "Sent Mail", "archive": "[Gmail]/All Mail", "trash": "Trash"})
        header = b"From: Example <from@example.org>\r\nTo: to@example.org\r\nSubject: Test\r\nDate: Wed, 30 Dec 2026 12:00:00 +0000\r\nContent-Type: text/plain\r\n\r\n"
        fetch = [(b"4 (UID 42 FLAGS (\\Seen \\Flagged) RFC822.SIZE 256 BODY[HEADER.FIELDS (DATE FROM TO SUBJECT)] {98}", header), (b" BODY[TEXT]<0> {11}", b"Hello world"), b")"]
        record = providers._fetch_records(fetch)[0]
        self.assertEqual(providers._match_int(record["meta"], b"UID"), 42)
        self.assertEqual(providers._find_literal(record, "header"), header)
        self.assertEqual(providers._snippet(header, providers._find_literal(record, "text")), "Hello world")

    def test_imap_sync_and_move(self):
        class MockIMAP:
            capabilities = ("IMAP4REV1", "X-GM-EXT-1", "UIDPLUS")
            def __init__(self): self.calls = []
            def list(self): return "OK", [b'(\\All) "/" "[Gmail]/All Mail"']
            def select(self, mailbox, readonly=True): self.calls.append(("select", mailbox, readonly)); return "OK", [b"1"]
            def response(self, name): return name, [b"777"]
            def uid(self, verb, *args):
                self.calls.append((verb, args))
                if verb == "SEARCH": return "OK", [b"12"]
                if verb == "FETCH":
                    return "OK", [(b"1 (UID 12 FLAGS (\\Seen) RFC822.SIZE 120 BODY[HEADER.FIELDS (DATE FROM TO SUBJECT)] {100}", b"From: Friend <friend@example.org>\r\nTo: a@example.org\r\nSubject: Hi\r\nDate: Wed, 30 Dec 2026 12:00:00 +0000\r\nContent-Type: text/plain\r\n\r\n"), (b" BODY[TEXT]<0> {2}", b"Hi"), b")"]
                return "OK", [None]
        adapter = providers.create_adapter(account("gmail"))
        conn = MockIMAP()
        @contextmanager
        def fake(): yield conn
        adapter._imap = fake
        items = adapter.sync()
        self.assertEqual(len(items), 2)
        inbox = items[0]
        self.assertEqual(inbox["folder"], "inbox")
        self.assertEqual(inbox["_uidvalidity"], "777")
        self.assertEqual(inbox["sender_email"], "friend@example.org")
        self.assertEqual(inbox["snippet"], "Hi")
        self.assertTrue(inbox["read"])
        self.assertTrue(any(x[0] == "SEARCH" and "X-GM-RAW" in x[1] for x in conn.calls))
        adapter.move(inbox, "archive")
        self.assertIn(("STORE", ("12", "-X-GM-LABELS", "(\\Inbox)")), conn.calls)

    def test_graph_send_reply_and_attachment(self):
        adapter = providers.create_adapter(account("outlook", access_token="offline-test"))
        calls = []
        def graph(path, method="GET", payload=None, binary=False):
            calls.append((path, method, payload, binary))
            return {"id": "draft-id"} if path.endswith("/createReply") else {}
        adapter._request = graph
        adapter.send({"to": ["friend@example.org"], "cc": ["other@example.org"], "subject": "Re: Hi", "body": "Hi again", "attachments": [{"name": "test.txt", "type": "text/plain", "data": base64.b64encode(b"test").decode()}]}, {"_graph_id": "message/id"})
        self.assertEqual(calls[0][0], "/me/messages/message%2Fid/createReply")
        self.assertEqual(calls[1][1], "PATCH")
        self.assertEqual(calls[1][2]["toRecipients"][0]["emailAddress"]["address"], "friend@example.org")
        self.assertEqual(calls[2][2]["contentBytes"], "dGVzdA==")
        self.assertEqual(calls[3][:2], ("/me/messages/draft-id/send", "POST"))

    def test_smtp_reply_headers_and_recipient_validation(self):
        adapter = providers.create_adapter(account("gmail"))
        sent = []
        class FakeSMTP:
            def send_message(self, msg, from_addr, to_addrs):
                sent.append((msg, from_addr, to_addrs)); return {}
        @contextmanager
        def fake(): yield FakeSMTP()
        adapter._smtp = fake
        adapter.send({"to": ["friend@example.org"], "subject": "Re: Hi", "body": "Hello"}, {"_message_id": "<a@b>", "_references": "<c@d>"})
        self.assertEqual(str(sent[0][0]["In-Reply-To"]), "<a@b>")
        self.assertEqual(str(sent[0][0]["References"]), "<c@d> <a@b>")
        self.assertEqual(sent[0][2], ["friend@example.org"])
        with self.assertRaises(providers.ProviderError):
            adapter.send({"to": "friend@example.org\nBcc: other@example.org", "body": "bad"})


if __name__ == "__main__":
    unittest.main()
