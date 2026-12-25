"""Тесты раскладки проекта: скрипты и manage.py лежат в FFFFAILSSSS/.

Проверяем инвариант переноса: в корне проекта нет `.py`-файлов, все
CLI-скрипты и `manage.py` лежат в `FFFFAILSSSS/`, а `manage.py` из этой папки
по-прежнему запускает Django-команды (добавляет корень проекта в `sys.path`).

Тесты статические + один безопасный запуск `manage.py check` (без БД и сети).
"""

import os
import subprocess
import sys
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

BASE_DIR = Path(settings.BASE_DIR)
MOVED_DIR = BASE_DIR / 'FFFFAILSSSS'

# Скрипты, которые обязаны лежать в FFFFAILSSSS/ после переноса из корня.
EXPECTED_SCRIPTS = {
    '__init__.py',
    'manage.py',
    'attach_ozon_photos.py',
    'extract_dims.py',
    'fill_dims_from_prod.py',
    'fill_people_from_prod.py',
    'fix_modern_all.py',
    'fix_modern_books.py',
    'fix_modern_fast.py',
    'import_ast.py',
    'import_books.py',
    'import_eksmo_books.py',
    'import_ozon_books.py',
    'merge_json.py',
    'report_book_dims.py',
    'split_dimensions_fields.py',
    'tests_book_dims.py',
}


class ProjectLayoutTests(SimpleTestCase):
    """Корень проекта чист от .py, все скрипты — в FFFFAILSSSS/."""

    def test_root_has_no_py_files(self):
        # В корне не должно остаться ни одного .py: все перенесены в FFFFAILSSSS/.
        root_py = sorted(p.name for p in BASE_DIR.glob('*.py'))
        self.assertEqual(root_py, [])

    def test_moved_folder_contains_all_scripts(self):
        # Папка переноса существует и содержит полный набор скриптов.
        self.assertTrue(MOVED_DIR.is_dir())
        actual = {p.name for p in MOVED_DIR.glob('*.py')}
        self.assertTrue(EXPECTED_SCRIPTS.issubset(actual), EXPECTED_SCRIPTS - actual)

    def test_manage_py_adds_project_root_to_sys_path(self):
        # manage.py должен сам добавлять корень проекта в sys.path, иначе
        # shop_admin.settings не найдётся при запуске из другой папки.
        text = (MOVED_DIR / 'manage.py').read_text(encoding='utf-8')
        self.assertIn('PROJECT_ROOT', text)
        self.assertIn('sys.path.insert', text)

    def test_django_scripts_add_project_root_to_sys_path(self):
        # Каждый скрипт с django.setup() обязан добавлять корень в sys.path:
        # иначе после переноса в FFFFAILSSSS/ он упадёт на импорте настроек.
        for name in sorted(EXPECTED_SCRIPTS):
            path = MOVED_DIR / name
            text = path.read_text(encoding='utf-8')
            if 'django.setup()' not in text:
                continue
            with self.subTest(script=name):
                self.assertIn('sys.path.insert', text)

    def test_manage_py_check_runs_from_new_location(self):
        # Реальный запуск: python FFFFAILSSSS/manage.py check из корня проекта.
        env = os.environ.copy()
        env.setdefault('DB_USER', 'postgres')
        result = subprocess.run(
            [sys.executable, str(MOVED_DIR / 'manage.py'), 'check'],
            cwd=str(BASE_DIR), env=env, capture_output=True, text=True, timeout=120,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('no issues', result.stdout)
