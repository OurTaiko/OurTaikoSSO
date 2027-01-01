import json
from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from accounts import openapi
from accounts.management.commands.export_openapi import DOCUMENT, rendered

METHODS = {"get", "post"}


class OpenAPIDocumentTests(TestCase):
    def test_committed_document_is_what_the_routes_export(self):
        self.assertEqual(
            DOCUMENT.read_text(encoding="utf-8"),
            rendered(),
            "docs/openapi.json is out of date; run manage.py export_openapi",
        )
        call_command("export_openapi", "--check")

    def test_every_decorated_route_is_documented_with_its_method(self):
        paths = openapi.build()["paths"]
        decorated = {route: view for route, view in openapi._routes() if hasattr(view, "api")}
        self.assertGreater(len(decorated), 15)
        for route, view in decorated.items():
            with self.subTest(route=route):
                self.assertEqual(set(paths["/" + route]), {view.api["method"].lower()})
                # The other method is refused, and the refusal names the documented one.
                other = self.client.get if view.api["method"] == "POST" else self.client.post
                response = other("/" + route)
                self.assertEqual(response.status_code, 405)
                self.assertEqual(response["Allow"], view.api["method"])

    def test_a_route_without_a_description_stops_the_export(self):
        described = dict(openapi.OPERATIONS)
        del described["internal/v1/game/revoke"]
        with mock.patch.object(openapi, "OPERATIONS", described), self.assertRaisesMessage(
            LookupError, "internal/v1/game/revoke"
        ):
            openapi.build()

    def test_a_description_without_a_route_stops_the_export(self):
        described = openapi.OPERATIONS | {"internal/v1/gone": openapi.OPERATIONS["internal/v1/game/revoke"]}
        with mock.patch.object(openapi, "OPERATIONS", described), self.assertRaisesMessage(
            LookupError, "internal/v1/gone"
        ):
            openapi.build()

    def test_document_is_well_formed(self):
        document = json.loads(rendered())
        names = []
        for path, item in document["paths"].items():
            self.assertTrue(set(item) <= METHODS, path)
            for operation in item.values():
                names.append(operation["operationId"])
                self.assertIn(operation["tags"][0], {tag["name"] for tag in document["tags"]})
                for requirement in operation["security"]:
                    self.assertTrue(set(requirement) <= set(document["components"]["securitySchemes"]))
            for name in set(path.replace("}", "{").split("{")[1::2]):
                declared = {p["name"] for o in item.values() for p in o.get("parameters", []) if p["in"] == "path"}
                self.assertIn(name, declared)
        self.assertEqual(len(names), len(set(names)))
        schemas = document["components"]["schemas"]

        def references(node):
            if isinstance(node, dict):
                if "$ref" in node:
                    yield node["$ref"]
                for value in node.values():
                    yield from references(value)
            elif isinstance(node, list):
                for value in node:
                    yield from references(value)

        for reference in references(document):
            self.assertIn(reference.removeprefix("#/components/schemas/"), schemas)

    def test_check_fails_on_a_stale_file(self):
        with self.assertRaises(CommandError):
            call_command("export_openapi", "--check", "-o", "/nonexistent/openapi.json", stdout=StringIO())
