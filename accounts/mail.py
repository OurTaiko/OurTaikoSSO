"""Outgoing mail, one sender per kind of message.

Verification links, sign-in codes, password resets and services' notices each leave from the
address configured for them (EMAIL_SENDERS in settings). The SMTP connection logs in as that address, which is what
providers that bind credentials to the sender address, Alibaba Cloud DirectMail among them,
require. Callers keep handling OSError and smtplib.SMTPException themselves.
"""

from django.conf import settings
from django.core.mail import EmailMultiAlternatives, get_connection
from django.template.loader import render_to_string
from django.utils import translation


def sender(kind):
    return settings.EMAIL_SENDERS[kind]


def connection(kind):
    configured = sender(kind)
    return get_connection(username=configured["username"], password=configured["password"])


def template_names(kind):
    """Use the same template arguments as Django's PasswordResetForm.save()."""
    base = f"accounts/email/{kind}"
    return {
        "subject_template_name": f"{base}_subject.txt",
        "email_template_name": f"{base}.txt",
        "html_email_template_name": f"{base}.html",
    }


def render(language, context, *, subject_template_name, email_template_name, html_email_template_name):
    """Render the subject and both bodies together, independent of the browser language."""
    with translation.override(language):
        subject = "".join(render_to_string(subject_template_name).splitlines())
        text = render_to_string(email_template_name, context)
        html = render_to_string(html_email_template_name, {**context, "subject": subject})
    return subject, text, html


def deliver(kind, to, subject, text, html=None):
    """Send a mail whose words are already written, with an HTML version if there is one."""
    message = EmailMultiAlternatives(
        subject, text, sender(kind)["from_email"], [to], connection=connection(kind)
    )
    if html is not None:
        message.attach_alternative(html, "text/html")
    message.send()


def send(kind, to, language, context, **templates):
    """Send one of the account center's own mails, written by its templates."""
    subject, text, html = render(language, context, **(templates or template_names(kind)))
    deliver(kind, to, subject, text, html)
