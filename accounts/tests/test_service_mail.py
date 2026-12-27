import smtplib
from datetime import timedelta
from io import StringIO
from unittest import mock

from django.core import mail as outbox
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from oauth2_provider.models import Application

from accounts.models import ApplicationAccess, ServiceMail, User

KEY = "n" * 64
TEXTS = {
    "zh-hans": {"subject": "谱面已移除", "body": "你的谱面已移除。"},
    "en": {"subject": "Chart removed", "body": "Your chart was removed."},
}


class ServiceMailTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="player",
            nickname="玩家",
            email="player@example.test",
            email_verified=True,
            password="Testing!4279",
            preferred_language="en",
        )
        self.site = self.application("site", allow_mail=True)

    def application(self, client_id, **access):
        app = Application.objects.create(
            name=client_id,
            client_id=client_id,
            client_secret=KEY,
            client_type="confidential",
            authorization_grant_type="authorization-code",
            algorithm="RS256",
            redirect_uris="https://example.test/callback",
        )
        ApplicationAccess.objects.create(application=app, **access)
        return app

    def ask(self, client_id="site", **changes):
        return self.client.post(
            "/internal/v1/users/mail",
            {"id": "mail-1", "userId": self.user.pk, "texts": TEXTS} | changes,
            content_type="application/json",
            HTTP_X_SERVICE_ID=client_id,
            HTTP_X_SERVICE_KEY=KEY,
        )

    def assertProblem(self, response, status, code):
        self.assertEqual((response.status_code, response.json()["code"]), (status, code))
        self.assertEqual(outbox.outbox, [])

    def test_the_account_is_written_to_in_its_language_and_the_service_learns_no_address(self):
        response = self.ask()
        self.assertEqual((response.status_code, response.json()), (200, {"ok": True}))
        sent = outbox.outbox[0]
        self.assertEqual((sent.to, sent.subject, sent.body), (["player@example.test"], "Chart removed", "Your chart was removed."))

    def test_another_language_has_the_english_version_below(self):
        User.objects.update(preferred_language="zh-hans")
        self.ask()
        self.assertEqual(outbox.outbox[0].subject, "谱面已移除")
        first, second = outbox.outbox[0].body.split("-" * 40)
        self.assertEqual((first.strip(), second.strip()), ("你的谱面已移除。", "Your chart was removed."))

    def test_a_language_without_a_text_reads_english(self):
        User.objects.update(preferred_language="ko")
        self.ask()
        self.assertEqual((outbox.outbox[0].subject, outbox.outbox[0].body), ("Chart removed", "Your chart was removed."))

    def test_a_subject_keeps_what_song_titles_have(self):
        subject = "「夏祭り\u3000２０００」 👨\u200d👩\u200d👧"
        self.assertEqual(self.ask(texts={"en": {"subject": subject, "body": "b"}}).status_code, 200)
        self.assertEqual(outbox.outbox[0].subject, subject)

    def test_one_id_is_sent_once_for_each_service(self):
        self.application("other", allow_mail=True)
        for _ in range(2):
            self.assertEqual(self.ask().status_code, 200)
        self.assertEqual(len(outbox.outbox), 1)
        self.assertEqual(self.ask("other").status_code, 200)
        self.assertEqual(self.ask(id="mail-2").status_code, 200)
        self.assertEqual(len(outbox.outbox), 3)

    def test_a_mail_that_failed_may_be_asked_for_again(self):
        for failure in (OSError("no route"), smtplib.SMTPServerDisconnected("gone")):
            with mock.patch("accounts.mail.deliver", side_effect=failure):
                self.assertProblem(self.ask(), 503, "MAIL_UNAVAILABLE")
            self.assertFalse(ServiceMail.objects.exists())
        self.assertEqual(self.ask().status_code, 200)
        self.assertEqual(len(outbox.outbox), 1)

    def test_who_cannot_be_written_to(self):
        self.assertProblem(self.ask(userId="0" * 32), 404, "USER_NOT_FOUND")
        User.objects.update(email_verified=False)
        self.assertProblem(self.ask(), 409, "EMAIL_UNVERIFIED")
        User.objects.update(email_verified=True, email="")
        self.assertProblem(self.ask(), 409, "EMAIL_UNVERIFIED")
        User.objects.update(email="player@example.test", is_active=False)
        self.assertProblem(self.ask(), 404, "USER_NOT_FOUND")

    def test_a_service_needs_the_capability(self):
        self.application("plain", allow_profiles=True)
        self.assertProblem(self.ask("plain"), 403, "SERVICE_FORBIDDEN")

    def test_malformed_requests(self):
        english = TEXTS["en"]
        for changes in (
            {"id": ""},
            {"id": "a b"},
            {"id": 1},
            {"userId": "x"},
            {"extra": 1},
            {"texts": {}},
            {"texts": {"zh-hans": TEXTS["zh-hans"]}},
            {"texts": {"en": english, "fr": english}},
            {"texts": {"en": english | {"subject": "One\nBcc: x@example.test"}}},
            {"texts": {"en": english | {"subject": "s" * 201}}},
            {"texts": {"en": english | {"body": " "}}},
            {"texts": {"en": english | {"body": "b" * 4001}}},
            {"texts": {"en": english | {"html": "<b>"}}},
        ):
            with self.subTest(changes=changes):
                self.assertProblem(self.ask(**changes), 400, "REQUEST_INVALID")

    def test_an_account_is_sent_so_many_an_hour(self):
        for n in range(20):
            self.assertEqual(self.ask(id=f"mail-{n}").status_code, 200)
        response = self.ask(id="one-more")
        self.assertEqual((response.status_code, response["Retry-After"]), (429, "3600"))
        # One already sent is still answered as sent.
        self.assertEqual(self.ask(id="mail-3").status_code, 200)
        self.assertEqual(len(outbox.outbox), 20)

    def test_the_record_is_forgotten_in_time(self):
        self.ask()
        self.ask(id="old")
        ServiceMail.objects.filter(message_id="old").update(sent_at=timezone.now() - timedelta(days=91))
        call_command("cleanup_auth", stdout=StringIO())
        self.assertEqual(list(ServiceMail.objects.values_list("message_id", flat=True)), ["mail-1"])
