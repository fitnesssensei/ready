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
# Ozon (закомментировано — интеграция с Ozon Seller API отключена)
# ──────────────────────────────────────────────
# OZON_SHOP_ID = config('OZON_SHOP_ID', default='')

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
