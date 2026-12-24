"""Тесты правила рекомендаций «Магазин → Рекомендации» (админка).

Проверяем модель-синглтон RecommendationRule, строку «Рекомендации» в группе
«Магазин», форму с галочками признаков и кнопкой «Сохранить», а также что
сохранённое правило реально меняет подбор «Похожих книг» на витрине.

Запуск:
    venv/bin/python manage.py test admin_panel.tests_recommendations_admin
"""

from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.test import TestCase

from admin_panel.models import (
    RECOMMENDATION_PRICE_CHOICES,
    RECOMMENDATION_PRICE_STEP,
    RecommendationRule,
)
from storefront.recommendations import active_rule

# Все подписи признаков из формы админки (требование человека 2026-12-19)
FEATURE_LABELS = (
    'Автор', 'Автор на обложке', 'Издательство', 'Год издания', 'Серия',
    'Сохранность', 'Направление', 'Тип переплёта', 'Тип бумаги',
    'Язык издания', 'Переводчик', 'Целевая аудитория', 'Возрастные ограничения',
)


class RecommendationRuleModelTests(TestCase):
    """Модель правила: дефолты, синглтон, проверки, подпись правила."""

    def setUp(self):
        cache.clear()

    def test_defaults_all_features_on_price_30(self):
        rule = RecommendationRule.get_active()

        self.assertEqual(rule.pk, 1, 'правило живёт под pk=1 (singleton)')
        for name in RecommendationRule.FEATURE_FIELDS:
            self.assertTrue(getattr(rule, name), 'признак по умолчанию включён: ' + name)
        self.assertEqual(rule.price_percent, 30)

    def test_price_choices_step_10(self):
        values = [value for value, _label in RECOMMENDATION_PRICE_CHOICES]

        self.assertEqual(values[0], 0, 'первый вариант — «Не учитывать»')
        self.assertEqual(values[1:], [10, 20, 30, 40, 50, 60, 70, 80, 90, 100])
        for value in values[1:]:
            self.assertEqual(value % RECOMMENDATION_PRICE_STEP, 0)

    def test_get_active_returns_same_singleton(self):
        first = RecommendationRule.get_active()
        first.series = False
        first.save()
        second = RecommendationRule.get_active()

        self.assertEqual(first.pk, second.pk)
        self.assertFalse(second.series, 'сохранённое правило не прочиталось')
        self.assertEqual(RecommendationRule.objects.count(), 1)

    def test_save_keeps_single_row(self):
        RecommendationRule.get_active()
        extra = RecommendationRule(author=False)
        extra.save()

        self.assertEqual(RecommendationRule.objects.count(), 1)

    def test_clean_requires_at_least_one_criterion(self):
        rule = RecommendationRule.get_active()
        for name in RecommendationRule.FEATURE_FIELDS:
            setattr(rule, name, False)
        rule.price_percent = 0

        with self.assertRaises(ValidationError):
            rule.full_clean()

        # Достаточно одного признака — правило валидно
        rule.author = True
        rule.full_clean()

    def test_clean_rejects_price_not_step_10(self):
        rule = RecommendationRule.get_active()
        rule.price_percent = 25

        with self.assertRaises(ValidationError):
            rule.full_clean()

    def test_snapshot_signature_changes_with_rule(self):
        rule = RecommendationRule.get_active()
        before = rule.snapshot()['signature']
        rule.genre = False
        rule.save()
        after = rule.snapshot()['signature']

        self.assertNotEqual(before, after, 'подпись правила должна меняться')
        self.assertEqual(active_rule()['signature'], after,
                         'кэш должен сброситься после сохранения правила')


class RecommendationRuleAdminTests(TestCase):
    """Админка: строка «Рекомендации» в «Магазине», форма и сохранение."""

    CHANGE_URL = '/admin/admin_panel/recommendationrule/1/change/'

    def setUp(self):
        cache.clear()
        User.objects.create_superuser('root', 'root@example.com', 'secret12345')
        self.client.login(username='root', password='secret12345')

    def test_index_has_recommendations_row_in_shop_group(self):
        html = self.client.get('/admin/').content.decode('utf-8')

        self.assertIn('Магазин', html)
        self.assertIn('Рекомендации', html, 'в группе «Магазин» нет строки «Рекомендации»')
        self.assertIn('/admin/admin_panel/recommendationrule/', html,
                      'строка «Рекомендации» должна вести в админку правила')

    def test_changelist_redirects_to_rule_form(self):
        response = self.client.get('/admin/admin_panel/recommendationrule/')

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], self.CHANGE_URL)
        self.assertEqual(RecommendationRule.objects.count(), 1,
                         'правило создаётся с дефолтами при первом открытии')

    def test_form_has_all_checkboxes_and_price_select(self):
        RecommendationRule.get_active()

        response = self.client.get(self.CHANGE_URL)

        self.assertEqual(response.status_code, 200)
        html = response.content.decode('utf-8')
        # Галочки: 13 признаков + поле-чекбокс не нужно, считаем по name
        for name in RecommendationRule.FEATURE_FIELDS:
            self.assertIn(f'name="{name}"', html, 'нет поля-галочки ' + name)
        for label in FEATURE_LABELS:
            self.assertIn(label, html, 'нет подписи признака ' + label)
        # Цена: выпадающий список с шагом 10% и «Не учитывать»
        self.assertIn('name="price_percent"', html)
        for value in ('0', '10', '20', '100'):
            self.assertIn(f'value="{value}"', html)
        # Кнопка сохранения — стандартная кнопка админки
        self.assertIn('name="_save"', html)

    def test_form_includes_large_controls_css(self):
        """На странице правила подключён крупный CSS: галочки, подписи, список цены."""
        RecommendationRule.get_active()

        html = self.client.get(self.CHANGE_URL).content.decode('utf-8')

        self.assertIn('admin_panel/css/recommendation_rule.css', html,
                      'CSS крупной формы не подключён')
        css_path = (Path(settings.BASE_DIR) / 'admin_panel' / 'static'
                    / 'admin_panel' / 'css' / 'recommendation_rule.css')
        css = css_path.read_text(encoding='utf-8')
        # Проверяем по регуляркам, чтобы тест не зависел от переносов строк
        self.assertRegex(css, r'width:\s*26px', 'галочка должна быть крупной (26px)')
        self.assertRegex(css, r'height:\s*26px', 'галочка должна быть крупной (26px)')
        self.assertRegex(css, r'font-size:\s*20px', 'подписи и список цены крупнее')
        self.assertRegex(css, r'select#id_price_percent\s*\{[^}]*min-width:\s*280px',
                         'выпадающий список цены крупный')
        self.assertRegex(css, r'\.vCheckboxLabel\s*\{[^}]*width:\s*auto',
                         'подписи не должны упираться в стандартные 160px')
        self.assertIn('grid-template-columns: repeat(2', css, 'признаки в две колонки')
        self.assertIn('@media (max-width: 720px)', css, 'одна колонка на телефоне')

    def test_change_form_opens_directly_after_migration(self):
        """Запись правила создаётся миграцией: форма открывается без changelist."""
        # Никаких get_active() заранее — в свежей базе запись уже есть
        self.assertEqual(RecommendationRule.objects.count(), 1,
                         'миграция 0105 должна создавать правило с дефолтами')

        response = self.client.get(self.CHANGE_URL)

        self.assertEqual(response.status_code, 200)

    def test_staff_without_permission_gets_403(self):
        """Staff без прав на модель не может ни открыть, ни сохранить правило."""
        from django.contrib.auth.models import User as AuthUser
        AuthUser.objects.create_user('staff', 'staff@example.com', 'secret12345',
                                     is_staff=True)
        self.client.logout()
        self.client.login(username='staff', password='secret12345')

        self.assertEqual(
            self.client.get('/admin/admin_panel/recommendationrule/').status_code, 403)
        self.assertEqual(self.client.get(self.CHANGE_URL).status_code, 403)
        self.assertEqual(
            self.client.post(self.CHANGE_URL,
                             {'genre': 'on', 'price_percent': '10'}).status_code,
            403)
        # GET без прав ничего не создал и не изменил
        self.assertEqual(RecommendationRule.objects.count(), 1)

    def test_add_and_delete_urls_are_closed(self):
        RecommendationRule.get_active()

        self.assertEqual(
            self.client.get('/admin/admin_panel/recommendationrule/add/').status_code, 403)
        self.assertEqual(
            self.client.get('/admin/admin_panel/recommendationrule/1/delete/').status_code,
            403)

    def test_other_admin_pages_do_not_load_recommendation_css(self):
        """CSS крупной формы не течёт в остальную админку."""
        RecommendationRule.get_active()

        html = self.client.get('/admin/admin_panel/order/').content.decode('utf-8')

        self.assertNotIn('recommendation_rule.css', html)

    def test_post_saves_only_checked_features_and_price(self):
        RecommendationRule.get_active()
        data = {
            # Отмечены два признака из 13 — «хоть один / хоть несколько»
            'author': 'on',
            'genre': 'on',
            'price_percent': '50',
            '_save': 'Сохранить',
        }

        response = self.client.post(self.CHANGE_URL, data)

        self.assertEqual(response.status_code, 302)
        rule = RecommendationRule.get_active()
        self.assertTrue(rule.author)
        self.assertTrue(rule.genre)
        self.assertEqual(rule.price_percent, 50)
        for name in RecommendationRule.FEATURE_FIELDS:
            if name not in ('author', 'genre'):
                self.assertFalse(getattr(rule, name), 'снятая галочка сохранилась: ' + name)

    def test_post_all_features_checked(self):
        RecommendationRule.get_active()
        data = {name: 'on' for name in RecommendationRule.FEATURE_FIELDS}
        data['price_percent'] = '0'
        data['_save'] = 'Сохранить'

        response = self.client.post(self.CHANGE_URL, data)

        self.assertEqual(response.status_code, 302)
        rule = RecommendationRule.get_active()
        for name in RecommendationRule.FEATURE_FIELDS:
            self.assertTrue(getattr(rule, name), 'включённый признак не сохранился: ' + name)
        self.assertEqual(rule.price_percent, 0, '«Не учитывать» у цены должен сохраняться')

    def test_post_without_any_criterion_shows_error(self):
        RecommendationRule.get_active()
        data = {'price_percent': '0', '_save': 'Сохранить'}

        response = self.client.post(self.CHANGE_URL, data)

        self.assertEqual(response.status_code, 200, 'форма с ошибкой должна вернуться')
        html = response.content.decode('utf-8')
        self.assertIn('Выберите хотя бы один признак', html)
        rule = RecommendationRule.get_active()
        self.assertTrue(rule.author, 'невалидное правило не должно сохраниться')

    def test_rule_change_changes_recommendations_api(self):
        """Сохранение правила в админке сразу меняет выдачу «Похожих книг»."""
        from storefront.tests import make_book

        source = make_book(title='Источник', author='Автор А', genre='classic',
                           publisher='П1', publication_year=1900, price=1000)
        by_author = make_book(title='Тот же автор', author='Автор А', genre='comic',
                              publisher='П2', publication_year=2001, price=90000)
        by_genre = make_book(title='Тот же жанр', author='Автор Б', genre='classic',
                             publisher='П3', publication_year=2002, price=91000)
        RecommendationRule.get_active()
        url = f'/api/books/{source.pk}/recommendations/?limit=1'

        first = self.client.get(url)
        self.assertEqual([row['id'] for row in first.json()['results']], [by_author.pk])

        # В админке оставили только «Направление» и нажали «Сохранить»
        self.client.post(self.CHANGE_URL, {'genre': 'on', 'price_percent': '0',
                                           '_save': 'Сохранить'})
        second = self.client.get(url)

        self.assertEqual([row['id'] for row in second.json()['results']], [by_genre.pk],
                         'после смены правила подбор должен идти по направлению')
        self.assertNotEqual(first['ETag'], second['ETag'],
                            'ETag рекомендаций должен измениться вместе с правилом')

