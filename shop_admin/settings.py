from pathlib import Path
from decouple import config, Csv

BASE_DIR = Path(__file__).resolve().parent.parent

# ──────────────────────────────────────────────
# Security
# ──────────────────────────────────────────────
SECRET_KEY = config('SECRET_KEY')
DEBUG = config('DEBUG', default=False, cast=bool)
# Явный список обязателен: без переменной окружения пускаем только локальные
# адреса. На проде ALLOWED_HOSTS задан в .env (домен + IP сервера).
ALLOWED_HOSTS = config('ALLOWED_HOSTS', default='localhost,127.0.0.1', cast=Csv())
CSRF_TRUSTED_ORIGINS = config('CSRF_TRUSTED_ORIGINS', default='', cast=Csv())

# nginx терминирует TLS и передаёт схему в X-Forwarded-Proto. Без этой строки
# Django считает запрос http и ломает CSRF-проверку и абсолютные ссылки.
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

# ──────────────────────────────────────────────
# Applications
# ──────────────────────────────────────────────
INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'admin_panel',
    'storefront',  # витрина «Горы книг»: /api/ и страницы из knigi/dist
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    # gzip только для витрины и /api/: в админке CSRF-токены, сжимать их лишний риск
    'storefront.middleware.StorefrontGZipMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'shop_admin.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'shop_admin.wsgi.application'

# ──────────────────────────────────────────────
# Database
# ──────────────────────────────────────────────
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': config('DB_NAME', default='shop_admin_db'),
        'USER': config('DB_USER', default='postgres'),
        'PASSWORD': config('DB_PASSWORD'),
        'HOST': config('DB_HOST', default='localhost'),
        'PORT': config('DB_PORT', default='5432'),
    }
}

# ──────────────────────────────────────────────
# Password validation
# ──────────────────────────────────────────────
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

# ──────────────────────────────────────────────
# Internationalization
# ──────────────────────────────────────────────
LANGUAGE_CODE = 'ru-ru'
TIME_ZONE = 'Europe/Moscow'
USE_I18N = True
USE_TZ = True

# ──────────────────────────────────────────────
# Cache
# ──────────────────────────────────────────────
# Используется фильтром TopPublisherFilter (admin.py), чтобы не считать
# агрегат по 726 тыс. строк на каждый рендер сайдбара админки.
# Кэш локальный для процесса: у каждого воркера gunicorn свой, поэтому список
# издательств пересчитывается не чаще раза в CACHE_TTL на воркер.
# Для перехода на Redis достаточно поменять BACKEND и LOCATION — код не меняется.
CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
        'LOCATION': 'ready-admin-cache',
        'TIMEOUT': 300,
    }
}

# ──────────────────────────────────────────────
# Static & Media
# ──────────────────────────────────────────────
STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'

MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'
MEDIA_BASE_URL = config('MEDIA_BASE_URL', default=MEDIA_URL)

# ──────────────────────────────────────────────
# Yandex Object Storage (S3-совместимый) — фото книг
# ──────────────────────────────────────────────
# Бакет в Яндекс Облаке: анонимное чтение объектов разрешено (требование Ozon),
# запись — только по статическим ключам сервисного аккаунта.
# Пока PHOTO_S3_ENABLED=False, фото сохраняются локально, как раньше.
# Ключи читаются только из .env: в репозитории их быть не должно.
PHOTO_S3_ENABLED = config('PHOTO_S3_ENABLED', default=False, cast=bool)
YC_S3_BUCKET = config('YC_S3_BUCKET', default='')
YC_S3_ACCESS_KEY = config('YC_S3_ACCESS_KEY', default='')
YC_S3_SECRET_KEY = config('YC_S3_SECRET_KEY', default='')
# Эндпоинт S3 API Яндекс Облака (не путать с публичным URL бакета).
YC_S3_ENDPOINT = config('YC_S3_ENDPOINT', default='https://storage.yandexcloud.net')
YC_S3_REGION = config('YC_S3_REGION', default='ru-central1')
# База для публичных ссылок вида https://<bucket>.storage.yandexcloud.net/<key>.
# Вынесена в настройку, чтобы при смене бакета/эндпоинта править только .env.
YC_S3_PUBLIC_BASE_URL = config(
    'YC_S3_PUBLIC_BASE_URL',
    default=f'{YC_S3_ENDPOINT}/{YC_S3_BUCKET}' if YC_S3_BUCKET else '',
)
# Таймаут одного запроса и число повторов — сеть до облака не должна вешать админку.
YC_S3_TIMEOUT = config('YC_S3_TIMEOUT', default=15, cast=int)
YC_S3_MAX_ATTEMPTS = config('YC_S3_MAX_ATTEMPTS', default=3, cast=int)

# ──────────────────────────────────────────────
# Витрина «Горы книг» (приложение storefront)
# ──────────────────────────────────────────────
# Готовая сборка статической витрины: HTML со встроенными CSS/JS/шрифтами.
# Пересобрать: cd knigi && node scripts/build-site.js
SHOWCASE_DIST_DIR = config('SHOWCASE_DIST_DIR', default=str(BASE_DIR / 'knigi' / 'dist'))
# 0 — отдавать с no-cache (разработка); на проде nginx ставит свой max-age.
SHOWCASE_MAX_AGE = config('SHOWCASE_MAX_AGE', default=0, cast=int)

# Каталог витрины: размер страницы и потолок (сервер слабый — 1 vCPU).
# Витрина показывает по 30 книг, «Показать ещё» добавляет ещё 30 (PAGE_LIMIT в knigi/assets/js/shop.js).
STOREFRONT_PAGE_SIZE = config('STOREFRONT_PAGE_SIZE', default=30, cast=int)
STOREFRONT_MAX_PAGE_SIZE = config('STOREFRONT_MAX_PAGE_SIZE', default=60, cast=int)
# Сколько секунд кэшировать списки жанров/сохранности (LocMemCache, свой у воркера).
STOREFRONT_CACHE_TTL = config('STOREFRONT_CACHE_TTL', default=300, cast=int)
# Кэш готовых ответов каталога. Ключ привязан к отпечатку каталога
# (число видимых книг + max(updated_at)), так что правка в админке сбрасывает
# кэш сразу; TTL — предохранитель для массовых queryset.update().
# 300 с — согласовано с TTL API в deploy/varnish-ready.vcl (тест сверяет).
STOREFRONT_CATALOG_CACHE_TTL = config('STOREFRONT_CATALOG_CACHE_TTL', default=300, cast=int)
# Кэш самого отпечатка каталога (COUNT + MAX(updated_at)): Book.save()/delete()
# сбрасывают его в своём воркере (LocMem у каждого воркера свой), остальные
# воркеры и массовые queryset.update()/QuerySet.delete() ждут этот TTL.
STOREFRONT_FINGERPRINT_TTL = config('STOREFRONT_FINGERPRINT_TTL', default=30, cast=int)
# Антиспам: заказов и подписок с одного IP в минуту.
STOREFRONT_ORDER_RATE_LIMIT = config('STOREFRONT_ORDER_RATE_LIMIT', default=5, cast=int)

# ──────────────────────────────────────────────
# 5Post (FivePost): доставка в постамат/ПВЗ
# ──────────────────────────────────────────────
# Пока FIVEPOST_ENABLED=False, способ «5Post» скрыт на витрине, а API
# отклоняет заказы с delivery='fivepost'. Включать после получения договора,
# API key и проверки на тестовом контуре.
FIVEPOST_ENABLED = config('FIVEPOST_ENABLED', default=False, cast=bool)
# Тестовая среда 5Post: https://api-preprod-omni.x5.ru
# Продуктивная:    https://api-omni.x5.ru (ключи для сред разные!)
FIVEPOST_API_URL = config('FIVEPOST_API_URL', default='https://api-preprod-omni.x5.ru')
FIVEPOST_API_KEY = config('FIVEPOST_API_KEY', default='')
# Фиксированные значения из документа API 5Post (POST jwt-generate-claims)
FIVEPOST_JWT_SUBJECT = config('FIVEPOST_JWT_SUBJECT', default='OpenAPI')
FIVEPOST_JWT_AUDIENCE = config('FIVEPOST_JWT_AUDIENCE', default='A122019!')
# partnerLocationId склада, созданного через POST /api/v1/warehouse и
# согласованного с менеджером 5Post; идёт в заказ как senderLocation
FIVEPOST_WAREHOUSE_LOCATION_ID = config('FIVEPOST_WAREHOUSE_LOCATION_ID', default='')
# Данные склада для разового создания через POST /api/v1/warehouse.
# После создания partnerLocationId остаётся в FIVEPOST_WAREHOUSE_LOCATION_ID
# и идёт в заказы как senderLocation; UUID склада 5Post нужен менеджеру
# для связки склада партнёра с РЦ.
FIVEPOST_WAREHOUSE_NAME = config('FIVEPOST_WAREHOUSE_NAME', default='')
FIVEPOST_WAREHOUSE_COUNTRY_ID = config('FIVEPOST_WAREHOUSE_COUNTRY_ID', default='RU')
FIVEPOST_WAREHOUSE_REGION_CODE = config('FIVEPOST_WAREHOUSE_REGION_CODE', default='')
FIVEPOST_WAREHOUSE_FEDERAL_DISTRICT = config(
    'FIVEPOST_WAREHOUSE_FEDERAL_DISTRICT', default='',
)
FIVEPOST_WAREHOUSE_REGION = config('FIVEPOST_WAREHOUSE_REGION', default='')
FIVEPOST_WAREHOUSE_INDEX = config('FIVEPOST_WAREHOUSE_INDEX', default='')
FIVEPOST_WAREHOUSE_CITY = config('FIVEPOST_WAREHOUSE_CITY', default='')
FIVEPOST_WAREHOUSE_STREET = config('FIVEPOST_WAREHOUSE_STREET', default='')
FIVEPOST_WAREHOUSE_HOUSE_NUMBER = config(
    'FIVEPOST_WAREHOUSE_HOUSE_NUMBER', default='',
)
FIVEPOST_WAREHOUSE_COORDINATES = config(
    'FIVEPOST_WAREHOUSE_COORDINATES', default='',
)
FIVEPOST_WAREHOUSE_CONTACT_PHONE = config(
    'FIVEPOST_WAREHOUSE_CONTACT_PHONE', default='',
)
FIVEPOST_WAREHOUSE_TIMEZONE = config(
    'FIVEPOST_WAREHOUSE_TIMEZONE', default='+03:00',
)
FIVEPOST_WAREHOUSE_OPEN_DAYS = config(
    'FIVEPOST_WAREHOUSE_OPEN_DAYS', default='1,2,3,4,5,6,7',
)
FIVEPOST_WAREHOUSE_OPEN_FROM = config(
    'FIVEPOST_WAREHOUSE_OPEN_FROM', default='09:00:00',
)
FIVEPOST_WAREHOUSE_OPEN_TILL = config(
    'FIVEPOST_WAREHOUSE_OPEN_TILL', default='18:00:00',
)
FIVEPOST_BRAND_NAME = config('FIVEPOST_BRAND_NAME', default='Горы книг')
FIVEPOST_UNDELIVERABLE_OPTION = config('FIVEPOST_UNDELIVERABLE_OPTION', default='RETURN')
# Оплата: по решению человека от 24.12.2026 заказ предоплачен
FIVEPOST_PREPAID = config('FIVEPOST_PREPAID', default=True, cast=bool)
FIVEPOST_PAYMENT_TYPE = config('FIVEPOST_PAYMENT_TYPE', default='CASHLESS')
# НДС: по решению человека от 24.12.2026 — 0% (cargoes.vat/productValues.vat)
FIVEPOST_VAT = config('FIVEPOST_VAT', default=0, cast=int)
# Габариты/вес по умолчанию, если у книги не заполнены поля Book:
# вес в граммах (в API переводим в миллиграммы ×1000), размеры в мм.
FIVEPOST_DEFAULT_WEIGHT_G = config('FIVEPOST_DEFAULT_WEIGHT_G', default=500, cast=int)
FIVEPOST_DEFAULT_LENGTH_MM = config('FIVEPOST_DEFAULT_LENGTH_MM', default=200, cast=int)
FIVEPOST_DEFAULT_WIDTH_MM = config('FIVEPOST_DEFAULT_WIDTH_MM', default=130, cast=int)
FIVEPOST_DEFAULT_HEIGHT_MM = config('FIVEPOST_DEFAULT_HEIGHT_MM', default=30, cast=int)
FIVEPOST_TIMEOUT = config('FIVEPOST_TIMEOUT', default=10, cast=int)
FIVEPOST_RETRIES = config('FIVEPOST_RETRIES', default=1, cast=int)
FIVEPOST_POINTS_TTL = config('FIVEPOST_POINTS_TTL', default=86400, cast=int)
FIVEPOST_POINTS_SYNC_ENABLED = config('FIVEPOST_POINTS_SYNC_ENABLED', default=True, cast=bool)
FIVEPOST_STATUS_SYNC_MINUTES = config('FIVEPOST_STATUS_SYNC_MINUTES', default=60, cast=int)
# Публичный ключ и URL скрипта виджета 5Post (выдаёт аналитик 5Post).
# Ключ виджета НЕ секретный (используется в браузере) и не равен API key.
FIVEPOST_WIDGET_API_KEY = config('FIVEPOST_WIDGET_API_KEY', default='')
FIVEPOST_WIDGET_SCRIPT_URL = config('FIVEPOST_WIDGET_SCRIPT_URL', default='')
# Секретный токен для callback ORDER_STATUS (если 5Post его подключит)
FIVEPOST_WEBHOOK_TOKEN = config('FIVEPOST_WEBHOOK_TOKEN', default='')

# ──────────────────────────────────────────────
# Почта для писем покупателю (трек/статус 5Post и подтверждение заказа)
# ──────────────────────────────────────────────
# В DEBUG письма печатаются в консоль; на проде по умолчанию SMTP (чтобы
# забытая переменная не превратила отправку в молчаливую запись в лог).
# В тестах Django сам подменяет backend на locmem.
EMAIL_BACKEND = config(
    'EMAIL_BACKEND',
    default=(
        'django.core.mail.backends.console.EmailBackend'
        if DEBUG else 'django.core.mail.backends.smtp.EmailBackend'
    ),
)
EMAIL_HOST = config('EMAIL_HOST', default='')
EMAIL_PORT = config('EMAIL_PORT', default=587, cast=int)
EMAIL_HOST_USER = config('EMAIL_HOST_USER', default='')
EMAIL_HOST_PASSWORD = config('EMAIL_HOST_PASSWORD', default='')
EMAIL_USE_TLS = config('EMAIL_USE_TLS', default=True, cast=bool)
EMAIL_USE_SSL = config('EMAIL_USE_SSL', default=False, cast=bool)
EMAIL_TIMEOUT = config('EMAIL_TIMEOUT', default=10, cast=int)
DEFAULT_FROM_EMAIL = config('DEFAULT_FROM_EMAIL', default='noreply@goraknig.ru')

# ──────────────────────────────────────────────
# Ozon (закомментировано — интеграция с Ozon Seller API отключена)
# ──────────────────────────────────────────────
# OZON_SHOP_ID = config('OZON_SHOP_ID', default='')

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
