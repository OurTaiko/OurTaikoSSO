"""Notices a business backend has sent to an account's email.

The backend names the account and brings the text in the account center's languages; it never
learns the address. The account reads its preferred language, with the English version below
when that is another one, since the preference is Chinese until someone changes it.

A mail has an ID of the backend's own. It is recorded in the transaction that sends it, so a
request repeated because its answer was lost sends nothing, and one that failed may be repeated.
"""

import re
import smtplib

from django.conf import settings
from django.db import IntegrityError, transaction
from django.http import JsonResponse

from . import mail
from .api import problem, service_endpoint
from .models import ServiceMail, User
from .security import allow_attempt

MESSAGE_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
USER_ID = re.compile(r"[0-9a-f]{32}")
FALLBACK = "en"
MAX_SUBJECT, MAX_BODY = 200, 4000
# How many notices an account is sent in an hour at most, whatever the service.
HOURLY = 20


def valid_text(value):
    return (
        isinstance(value, dict)
        and set(value) == {"subject", "body"}
        and all(isinstance(v, str) and v.strip() for v in value.values())
        and len(value["subject"]) <= MAX_SUBJECT
        and len(value["body"]) <= MAX_BODY
        # A mail's subject is one line; anything after a line break would be another header.
        and len(value["subject"].splitlines()) == 1
    )


def valid_texts(texts):
    return (
        isinstance(texts, dict)
        and FALLBACK in texts
        and set(texts) <= {code for code, _name in settings.LANGUAGES}
        and all(valid_text(value) for value in texts.values())
    )


def composed(texts, language):
    """The subject and body for someone who prefers `language`."""
    english = texts[FALLBACK]
    own = texts.get(language, english)
    if own is english:
        return english["subject"], english["body"]
    return own["subject"], own["body"] + "\n\n" + "-" * 40 + "\n\n" + english["body"]


@service_endpoint("allow_mail")
def send(request, client, body):
    message_id, user_id, texts = body.get("id"), body.get("userId"), body.get("texts")
    if (
        set(body) != {"id", "userId", "texts"}
        or not isinstance(message_id, str)
        or not MESSAGE_ID.fullmatch(message_id)
        or not isinstance(user_id, str)
        or not USER_ID.fullmatch(user_id)
        or not valid_texts(texts)
    ):
        return problem(400, "REQUEST_INVALID", "需要 id、userId 和 texts（至少有英文的 subject 与 body）")
    sent = JsonResponse({"ok": True})
    if ServiceMail.objects.filter(application=client, message_id=message_id).exists():
        return sent
    user = User.objects.filter(pk=user_id, is_active=True).first()
    if user is None:
        return problem(404, "USER_NOT_FOUND", "账号不存在")
    if not user.email or not user.email_verified:
        return problem(409, "EMAIL_UNVERIFIED", "账号没有已验证的邮箱")
    if not allow_attempt("service-mail:" + user.pk, HOURLY, 3600):
        response = problem(429, "RATE_LIMITED", "给这个账号的邮件过多，请稍后重试")
        response["Retry-After"] = "3600"
        return response
    subject, text = composed(texts, user.preferred_language)
    try:
        # The row is there only when the mail was sent: a failure takes it back. The same
        # request made twice at once waits here for the first, and then finds it done.
        with transaction.atomic():
            ServiceMail.objects.create(application=client, message_id=message_id, user=user)
            mail.deliver("notice", user.email, subject, text)
    except IntegrityError:
        return sent
    except (OSError, smtplib.SMTPException):
        return problem(503, "MAIL_UNAVAILABLE", "邮件暂时发不出去，请稍后重试")
    return sent
