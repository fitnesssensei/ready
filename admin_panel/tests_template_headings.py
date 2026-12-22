"""Проверка структуры шаблона админки: заголовок h1 — первое содержимое main.

Правило заголовков: основной контент страницы начинается с h1, ниже идут h2.
Раньше h1 лежал в <header> до <main>, а сам <main> начинался с h2.
"""

import re
from pathlib import Path

from django.test import SimpleTestCase

# Путь к базовому шаблону админки относительно этого файла тестов
TEMPLATE = Path(__file__).resolve().parent / "templates" / "admin_panel" / "base.html"


class AdminTemplateHeadingsTests(SimpleTestCase):
    """Структура base.html: один main, h1 первым, вложенного main нет."""

    def test_h1_first_inside_main(self):
        html = TEMPLATE.read_text(encoding="utf-8")
        # Комментарии убираем: в них тоже встречаются теги
        html = re.sub(r"<!--[\s\S]*?-->", "", html)
        body = html.split("<body>", 1)[1]

        # Первый заголовок документа — h1, и он стоит внутри <main>
        first_heading = re.search(r"<h([1-6])\b", body)
        self.assertIsNotNone(first_heading, "в шаблоне нет заголовков")
        self.assertEqual(first_heading.group(1), "1", "первый заголовок должен быть h1")
        self.assertLess(
            body.index("<main>"),
            first_heading.start(),
            "h1 должен находиться внутри main, а не до него",
        )

    def test_single_main_and_content_is_div(self):
        html = TEMPLATE.read_text(encoding="utf-8")
        # Вложенных main быть не должно: старый <main class="main-content">
        # стал обычным div, иначе в документе два main
        self.assertEqual(html.count("<main"), 1, "в шаблоне должен быть один main")
        self.assertEqual(html.count("</main>"), 1, "у main должен быть один закрывающий тег")
        self.assertRegex(
            html,
            r'<div class="main-content">',
            "блок содержимого должен быть div внутри единственного main",
        )
