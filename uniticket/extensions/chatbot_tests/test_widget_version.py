"""L'indirizzo del widget ha la versione del file: cambia quando cambia il contenuto, così il browser lo riscarica."""

import os
import tempfile
from pathlib import Path

from django.template import Context, Template
from django.test import SimpleTestCase, override_settings


class WidgetVersionTest(SimpleTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / "chat").mkdir()
        self.file = self.root / "chat" / "prova.js"

    def render(self, name: str = "chat/prova.js") -> str:
        with override_settings(STATICFILES_DIRS=[str(self.root)]):
            return Template("{% load assistant_static %}{% versioned_static name %}").render(Context({"name": name}))

    def write(self, content: str, modified: int):
        self.file.write_text(content)
        os.utime(self.file, ns=(modified, modified))

    def test_url_has_the_version_of_the_content(self):
        self.write("console.log(1)", 1_000_000_000)
        first = self.render()
        self.assertRegex(first, r"chat/prova\.js\?v=[0-9a-f]{12}$")
        self.assertEqual(self.render(), first)

        self.write("console.log(2)", 2_000_000_000)
        self.assertNotEqual(self.render(), first)

    def test_missing_file_keeps_the_plain_url(self):
        self.assertRegex(self.render("chat/manca.js"), r"chat/manca\.js$")

    def test_widget_template_uses_versioned_urls(self):
        html = Path(__file__).parents[1] / "assistant" / "templates" / "widget" / "widget.html"
        text = html.read_text(encoding="utf-8")
        self.assertIn("{% versioned_static 'chat/vendor/assistant-ui.js' %}", text)
        self.assertIn("{% versioned_static 'chat/vendor/assistant-ui.css' %}", text)
        self.assertNotIn("?v=", text)
