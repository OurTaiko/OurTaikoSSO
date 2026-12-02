import json
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from accounts.openapi import build

DOCUMENT = Path(settings.BASE_DIR) / "docs" / "openapi.json"


def rendered():
    return json.dumps(build(), ensure_ascii=False, indent=2) + "\n"


class Command(BaseCommand):
    help = "Write the OpenAPI document of the account center's interface (docs/openapi.json) from its routes."

    def add_arguments(self, parser):
        parser.add_argument("-o", "--output", default=str(DOCUMENT), help="file to write, or - for standard output")
        parser.add_argument("--check", action="store_true", help="write nothing; fail if the file is out of date")

    def handle(self, *args, output, check, **options):
        document = rendered()
        if output == "-":
            self.stdout.write(document, ending="")
            return
        path = Path(output)
        if check:
            if not path.exists() or path.read_text(encoding="utf-8") != document:
                raise CommandError(f"{path} is out of date; run manage.py export_openapi")
            return
        path.write_text(document, encoding="utf-8")
        self.stdout.write(f"wrote {path}")
