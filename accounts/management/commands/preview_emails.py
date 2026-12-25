"""Render the account emails without touching users, tokens or the mail backend."""

from django.conf import settings
from django.core.management.base import BaseCommand

from accounts import mail
from accounts.email_login import CODE_SECONDS
from accounts.views import VERIFICATION_SECONDS


class Command(BaseCommand):
    help = "Write sample HTML and plain-text emails to .data/email-previews/ for all supported languages."

    def handle(self, *args, **options):
        samples = {
            "verify": {
                "url": "https://sso.example.test/verify/sample/",
                "minutes": VERIFICATION_SECONDS // 60,
            },
            "login_code": {"code": "028614", "minutes": CODE_SECONDS // 60},
            "reset": {
                "url": "https://sso.example.test/password/reset/sample/preview/",
                "minutes": settings.PASSWORD_RESET_TIMEOUT // 60,
            },
        }
        root = settings.BASE_DIR / ".data" / "email-previews"
        for language, _ in settings.LANGUAGES:
            directory = root / language
            directory.mkdir(parents=True, exist_ok=True)
            for kind, context in samples.items():
                _, text, html = mail.render(language, context, **mail.template_names(kind))
                (directory / f"{kind}.html").write_text(html, encoding="utf-8")
                (directory / f"{kind}.txt").write_text(text, encoding="utf-8")
        self.stdout.write(f"Wrote email previews to {root}")
