"""Binding a bilibili account by a code in its signature; bilibili itself is never called."""
import time
from unittest import mock

import requests
from django.test import Client, TestCase, override_settings

from accounts import bilibili
from accounts.models import SocialAccount, User

UID = "208259"


def answer(body, status=200):
    response = mock.Mock(status_code=status)
    response.json.return_value = body
    return response


def card(sign, mid=UID, name="太鼓の人"):
    return answer({"code": 0, "data": {"card": {"mid": mid, "name": name, "sign": sign}}})


@override_settings(BILIBILI_LINK_ENABLED=True)
class BilibiliLinkTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="owner", nickname="Owner", password="OnlySynthetic123!")
        self.other = User.objects.create_user(username="other", nickname="Other", password="OnlySynthetic456!")
        self.client.force_login(self.user)

    def start(self, uid=UID, client=None):
        return (client or self.client).post("/link/bilibili/", {"action": "start", "uid": uid})

    def verify(self, reply, client=None):
        with mock.patch("accounts.bilibili.requests.get", return_value=reply) as get:
            response = (client or self.client).post("/link/bilibili/", {"action": "verify"})
        return response, get

    def code(self, client=None):
        return (client or self.client).session[bilibili.SESSION_KEY]["code"]

    def test_parse_uid(self):
        for text, uid in [
            ("208259", "208259"),
            (" UID:208259 ", "208259"),
            ("uid：208259", "208259"),
            ("https://space.bilibili.com/208259", "208259"),
            ("space.bilibili.com/208259/dynamic?spm=1", "208259"),
            ("000208259", "208259"),
        ]:
            self.assertEqual(bilibili.parse_uid(text), uid, text)
        for text in ["", "0", "abc", "-5", "https://evil.example/208259", "space.bilibili.com/", "9" * 20,
                     str(2**63), "208259 extra"]:
            self.assertIsNone(bilibili.parse_uid(text), text)

    def test_binds_after_the_code_is_in_the_signature(self):
        key = self.client.session.session_key
        self.assertRedirects(self.start("https://space.bilibili.com/" + UID), "/link/bilibili/")
        code = self.code()
        self.assertRegex(code, r"\AOurTaiko-[2-9A-HJKMNP-Z]{8}\Z")
        page = self.client.get("/link/bilibili/")
        self.assertContains(page, code)
        self.assertContains(page, "UID " + UID)
        self.assertEqual(page["Cache-Control"].count("no-store"), 1)

        response, get = self.verify(card("太鼓 " + code + " どん"))
        self.assertRedirects(response, "/connections/", fetch_redirect_response=False)
        self.assertEqual(get.call_args.args, (bilibili.CARD_URL,))
        self.assertEqual(get.call_args.kwargs["params"]["mid"], UID)
        self.assertIs(get.call_args.kwargs["allow_redirects"], False)
        self.assertTrue(get.call_args.kwargs["timeout"])
        link = SocialAccount.objects.get()
        self.assertEqual((link.user, link.provider, link.external_id, link.display_name),
                         (self.user, "bilibili", UID, "太鼓の人"))
        self.assertNotIn(bilibili.SESSION_KEY, self.client.session)
        self.assertEqual(self.client.session.session_key, key)
        shown = self.client.get("/connections/")
        self.assertContains(shown, "太鼓の人")
        self.assertContains(shown, "/link/bilibili/unlink/")

    def test_signature_without_the_code_binds_nothing_and_may_be_retried(self):
        self.start()
        code = self.code()
        response, _get = self.verify(card("こんにちは"))
        self.assertEqual(response.status_code, 400)
        self.assertContains(response, code, status_code=400)
        response, _get = self.verify(card(code.lower()))
        self.assertEqual(response.status_code, 400)
        self.assertFalse(SocialAccount.objects.exists())
        response, _get = self.verify(card(code))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(SocialAccount.objects.count(), 1)

    def test_unreadable_card_keeps_the_code(self):
        self.start()
        code = self.code()
        replies = [
            answer({"code": -352, "message": "-352"}),
            answer({"code": -412}, status=412),
            answer({"code": 0, "data": None}),
            answer({"code": 0, "data": {"card": {"mid": "999", "name": "x", "sign": code}}}),
            answer({"code": 0, "data": {"card": {"mid": UID, "name": "x", "sign": None}}}),
            answer(["not", "an", "object"]),
        ]
        for reply in replies:
            response, _get = self.verify(reply)
            self.assertEqual(response.status_code, 503, reply.json.return_value)
        for error in [requests.ConnectionError("down"), requests.Timeout("slow"), ValueError("not json")]:
            with mock.patch("accounts.bilibili.requests.get", side_effect=error):
                self.assertEqual(self.client.post("/link/bilibili/", {"action": "verify"}).status_code, 503)
        self.assertEqual(self.code(), code)
        self.assertFalse(SocialAccount.objects.exists())

    def test_unknown_uid_ends_the_attempt(self):
        self.start()
        response, _get = self.verify(answer({"code": -404, "message": "啥都木有", "data": None}))
        self.assertEqual(response.status_code, 400)
        self.assertNotIn(bilibili.SESSION_KEY, self.client.session)

    def test_bad_uid_and_cancel(self):
        self.assertEqual(self.start("not a uid").status_code, 400)
        self.assertNotIn(bilibili.SESSION_KEY, self.client.session)
        self.start()
        self.assertRedirects(self.client.post("/link/bilibili/", {"action": "cancel"}), "/link/bilibili/")
        self.assertNotIn(bilibili.SESSION_KEY, self.client.session)
        with mock.patch("accounts.bilibili.requests.get") as get:
            self.assertEqual(self.client.post("/link/bilibili/", {"action": "verify"}).status_code, 400)
        get.assert_not_called()
        self.assertEqual(self.client.post("/link/bilibili/", {"action": "other"}).status_code, 404)

    def test_expired_code_is_not_checked(self):
        self.start()
        session = self.client.session
        session[bilibili.SESSION_KEY]["expires"] = int(time.time()) - 1
        session.save()
        with mock.patch("accounts.bilibili.requests.get") as get:
            self.assertEqual(self.client.post("/link/bilibili/", {"action": "verify"}).status_code, 400)
        get.assert_not_called()
        self.assertFalse(SocialAccount.objects.exists())

    def test_code_of_another_account_is_dropped(self):
        self.start()
        session = self.client.session
        session[bilibili.SESSION_KEY]["user"] = self.other.pk
        session.save()
        with mock.patch("accounts.bilibili.requests.get") as get:
            self.assertEqual(self.client.post("/link/bilibili/", {"action": "verify"}).status_code, 400)
        get.assert_not_called()

    def test_checks_per_code_are_limited(self):
        self.start()
        for _attempt in range(bilibili.MAX_CHECKS):
            response, _get = self.verify(card("nothing"))
            self.assertEqual(response.status_code, 400)
        response, get = self.verify(card(self.client.session[bilibili.SESSION_KEY]["code"]))
        self.assertEqual(response.status_code, 429)
        get.assert_not_called()
        self.assertFalse(SocialAccount.objects.exists())

    def test_starts_are_rate_limited(self):
        for _attempt in range(10):
            self.assertEqual(self.start().status_code, 302)
        self.assertEqual(self.start().status_code, 429)

    def test_one_to_one_in_both_directions(self):
        SocialAccount.objects.create(user=self.other, provider="bilibili", external_id=UID, display_name="x")
        self.start()
        response, _get = self.verify(card(self.code()))
        self.assertEqual(response.status_code, 409)
        self.assertNotIn(bilibili.SESSION_KEY, self.client.session)
        self.assertEqual(SocialAccount.objects.get().user, self.other)

        theirs = Client()
        theirs.force_login(self.other)
        self.assertEqual(self.start("777", client=theirs).status_code, 409)
        self.assertNotIn(bilibili.SESSION_KEY, theirs.session)

    def test_binding_made_elsewhere_during_the_attempt(self):
        self.start()
        SocialAccount.objects.create(user=self.user, provider="bilibili", external_id="777", display_name="x")
        response, _get = self.verify(card(self.code()))
        self.assertEqual(response.status_code, 409)
        self.assertEqual(SocialAccount.objects.get().external_id, "777")

    def test_unlink_removes_only_the_own_binding(self):
        SocialAccount.objects.create(user=self.user, provider="bilibili", external_id=UID, display_name="x")
        SocialAccount.objects.create(user=self.other, provider="bilibili", external_id="777", display_name="y")
        self.assertEqual(self.client.get("/link/bilibili/unlink/").status_code, 405)
        self.assertRedirects(self.client.post("/link/bilibili/unlink/"), "/connections/",
                             fetch_redirect_response=False)
        self.assertEqual(SocialAccount.objects.get().user, self.other)
        self.assertEqual(self.client.post("/link/bilibili/unlink/").status_code, 302)
        self.assertEqual(self.start().status_code, 302)

    def test_requires_sign_in_and_csrf(self):
        anonymous = Client()
        self.assertEqual(anonymous.get("/link/bilibili/").status_code, 302)
        self.assertEqual(anonymous.post("/link/bilibili/unlink/").status_code, 302)
        strict = Client(enforce_csrf_checks=True)
        strict.force_login(self.user)
        self.assertEqual(strict.post("/link/bilibili/", {"action": "start", "uid": UID}).status_code, 403)
        self.assertEqual(strict.post("/link/bilibili/unlink/").status_code, 403)

    def test_deleting_the_account_removes_the_binding(self):
        SocialAccount.objects.create(user=self.user, provider="bilibili", external_id=UID, display_name="x")
        self.user.delete()
        self.assertFalse(SocialAccount.objects.exists())


class BilibiliLinkDisabledTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="owner", nickname="Owner", password="OnlySynthetic123!")
        self.client.force_login(self.user)

    def test_off_by_default(self):
        self.assertEqual(self.client.get("/link/bilibili/").status_code, 404)
        self.assertEqual(self.client.post("/link/bilibili/", {"action": "start", "uid": UID}).status_code, 404)
        self.assertNotContains(self.client.get("/connections/"), "/link/bilibili/")

    def test_existing_binding_can_still_be_removed(self):
        SocialAccount.objects.create(user=self.user, provider="bilibili", external_id=UID, display_name="x")
        self.assertContains(self.client.get("/connections/"), "/link/bilibili/unlink/")
        self.client.post("/link/bilibili/unlink/")
        self.assertFalse(SocialAccount.objects.exists())


@override_settings(BILIBILI_LINK_ENABLED=True)
class BilibiliLinkLanguageTests(TestCase):
    def test_pages_follow_the_account_language(self):
        words = {"en": "Link a bilibili account", "ja": "bilibili アカウントを連携", "ko": "bilibili 계정 연결"}
        for language, title in words.items():
            user = User.objects.create_user(
                username="lang" + language, nickname="L", password="OnlySynthetic123!", preferred_language=language
            )
            client = Client()
            client.force_login(user)
            self.assertContains(client.get("/link/bilibili/"), title)
            client.post("/link/bilibili/", {"action": "start", "uid": UID})
            self.assertNotContains(client.get("/link/bilibili/"), "验证码")
            self.assertNotContains(client.get("/connections/"), "社交账号")
