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
# Витрина «Горы книг» (приложение storefront)
# ──────────────────────────────────────────────
# Готовая сборка статической витрины: HTML со встроенными CSS/JS/шрифтами.
# Пересобрать: cd knigi && node scripts/build-site.js
SHOWCASE_DIST_DIR = config('SHOWCASE_DIST_DIR', default=str(BASE_DIR / 'knigi' / 'dist'))
# 0 — отдавать с no-cache (разработка); на проде nginx ставит свой max-age.
SHOWCASE_MAX_AGE = config('SHOWCASE_MAX_AGE', default=0, cast=int)

# Каталог витрины: размер страницы и потолок (сервер слабый — 1 vCPU).
STOREFRONT_PAGE_SIZE = config('STOREFRONT_PAGE_SIZE', default=24, cast=int)
STOREFRONT_MAX_PAGE_SIZE = config('STOREFRONT_MAX_PAGE_SIZE', default=60, cast=int)
# Сколько секунд кэшировать списки жанров/сохранности (LocMemCache, свой у воркера).
STOREFRONT_CACHE_TTL = config('STOREFRONT_CACHE_TTL', default=300, cast=int)
# Антиспам: заказов и подписок с одного IP в минуту.
STOREFRONT_ORDER_RATE_LIMIT = config('STOREFRONT_ORDER_RATE_LIMIT', default=5, cast=int)

# ──────────────────────────────────────────────
# Ozon (закомментировано — интеграция с Ozon Seller API отключена)
# ──────────────────────────────────────────────
# OZON_SHOP_ID = config('OZON_SHOP_ID', default='')

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
