"""Check the alternatives a mail reader receives, including the link or code it can use."""

import re
from email import policy
from email.parser import BytesParser
from html.parser import HTMLParser
from unittest.mock import patch

from django.core import mail
from django.test import TestCase, override_settings

from accounts import mail as account_mail
from accounts.models import User


class EmailBody(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.urls = []
        self.fragments = []
        self.in_body = False
        self.feed(html)
        self.close()
        self.text = " ".join(self.fragments)

    def handle_starttag(self, tag, attrs):
        if tag == "body":
            self.in_body = True
        if tag == "a":
            self.urls.append(dict(attrs).get("href"))

    def handle_data(self, data):
        if self.in_body:
            self.fragments.append(data)


@override_settings(SSO_BASE_URL="https://accounts.example.test")
class MailContentTests(TestCase):
    def alternatives(self, recipient, language, duration):
        self.assertEqual(len(mail.outbox), 1)
        sent = mail.outbox[0]
        message = BytesParser(policy=policy.default).parsebytes(sent.message().as_bytes())
        self.assertEqual(message["To"], recipient)
        self.assertEqual(message.get_content_type(), "multipart/alternative")
        parts = list(message.iter_parts())
        self.assertEqual([part.get_content_type() for part in parts], ["text/plain", "text/html"])
        text, html = (part.get_content() for part in parts)
        self.assertEqual(text, sent.body)
        self.assertIn(f'<html lang="{language}"', html)
        self.assertIn(f"<title>{sent.subject}</title>", html)
        self.assertNotIn(recipient, text)
        self.assertNotIn(recipient, html)
        body = EmailBody(html)
        self.assertIn(duration, text)
        self.assertIn(duration, body.text)
        return text, body

    def assert_action(self, text, html, path):
        urls = re.findall(r"https?://\S+", text)
        self.assertEqual(len(urls), 1)
        self.assertTrue(urls[0].startswith("https://accounts.example.test" + path))
        self.assertEqual(html.urls, urls)

    def test_registration_and_resend_share_the_confirmation_flow(self):
        self.client.post("/language/", {"language": "ja"})
        address = "new@example.test"
        self.client.post(
            "/register/",
            {
                "username": "newPlayer",
                "nickname": "New",
                "email": address,
                "password1": "Rhythm!Dev4279",
                "password2": "Rhythm!Dev4279",
            },
        )
        text, html = self.alternatives(address, "ja", "30 分")
        self.assert_action(text, html, "/verify/")
        mail.outbox.clear()
        self.client.post("/language/", {"language": "en"})
        self.client.post("/resend-verification/", {"email": address})
        text, html = self.alternatives(address, "ja", "30 分")
        self.assert_action(text, html, "/verify/")

    def test_code_keeps_leading_zeroes_and_has_no_link(self):
        user = User.objects.create_user(
            username="player", email="code@example.test", email_verified=True, preferred_language="en"
        )
        with patch("accounts.email_login.secrets.randbelow", return_value=1234):
            self.client.post("/login/email/", {"email": user.email, "next": "/sessions/"})
        text, html = self.alternatives(user.email, "en", "10 minutes")
        self.assertEqual(html.urls, [])
        for body in (text, html.text):
            self.assertEqual(re.findall(r"\b\d{6}\b", body), ["001234"])
            self.assertNotIn("/sessions/", body)
        self.assertNotIn("001234", mail.outbox[0].subject)

    @override_settings(PASSWORD_RESET_TIMEOUT=1200)
    def test_reset_uses_the_configured_origin_and_timeout(self):
        user = User.objects.create_user(
            username="player", email="reset@example.test", email_verified=True, preferred_language="ko"
        )
        self.client.post("/password/reset/", {"email": user.email})
        text, html = self.alternatives(user.email, "ko", "20분")
        self.assert_action(text, html, "/password/reset/")
        self.assertIn("새 비밀번호", html.text)

    def test_link_is_escaped_only_in_html(self):
        url = "https://accounts.example.test/verify/sample/?a=1&b=2"
        for kind in ("verify", "reset"):
            with self.subTest(kind=kind):
                _, text, html = account_mail.render(
                    "zh-hans", {"url": url, "minutes": 30}, **account_mail.template_names(kind)
                )
                self.assertIn(url, text)
                self.assertIn("?a=1&amp;b=2", html)
                self.assertEqual(EmailBody(html).urls, [url])
