# Фото книг на внешнем диске VDSina

План перевода фотографий книг с Яндекс Object Storage на собственный диск VPS
(VDSina) с отдачей по постоянным публичным ссылкам для маркетплейсов.

## 1. Что получится

- Файлы лежат на внешнем диске VPS, например `/mnt/photos/media/book_photos/...`.
- Ссылка в карточке книги: `https://media.example.ru/media/book_photos/q0007/<uuid>.jpg`.
- Ссылку отдаёт **наш nginx**, а не VDSina: домен, TLS, кеш и доступность
  полностью на нашей стороне.
- Код приложения менять почти не нужно: `photos` уже умеет хранить
  относительный путь `book_photos/...`, а `resolve_photo_url()` разворачивает
  его через `MEDIA_BASE_URL`.

## 2. Схема

```
Django (gunicorn)  --пишет файлы-->  /mnt/photos/media/book_photos/<папка>/<uuid>.jpg
                                                |
                                    nginx: location /media/
                                                |
                         https://media.example.ru/media/book_photos/...
                                                |
                                     Ozon / Авито / ВК (скачивают по HTTP)
```

Ключевое отличие от S3: **никакого CDN и репликации**. Доступность ссылки =
доступность VPS + примонтированность диска + живой DNS.

## 3. План по шагам

| № | Шаг | Результат проверки |
|---|-----|--------------------|
| 0 | Купить/подключить внешний диск в панели VDSina, привязать к VPS | виден в `lsblk` |
| 1 | Разметить и смонтировать диск в `/mnt/photos` (fstab с `nofail`) | `df -h /mnt/photos` |
| 2 | Создать каталоги `media/book_photos`, выставить владельца/права | `ls -la /mnt/photos/media` |
| 3 | Настроить nginx: `location /media/` только на чтение, `GET/HEAD` | `nginx -t`, `curl -I` → 200 |
| 4 | Выпустить сертификат на домен (`certbot`), включить https | `curl -I https://...` |
| 5 | Задать `MEDIA_BASE_URL` (абсолютный https), `MEDIA_ROOT` на диск, `PHOTO_S3_ENABLED=False` | `manage.py check` |
| 6 | Перенести существующие фото (см. п. 7 — отдельная задача) | ссылки в БД относительные |
| 7 | Проверить отдачу: тип, кеш, Range, отсутствие листинга | чек-лист из п. 8 |
| 8 | Настроить бэкап диска и мониторинг 404 по `/media/` | тестовое восстановление |
| 9 | Прогнать импорт в Ozon на 1 книге | карточка с фото без ошибок |

## 4. Монтирование диска (Ubuntu/Debian)

```bash
# 1. Смотрим, как называется новый диск (например /dev/vdb)
lsblk -f

# 2. Файловая система создаётся ОДИН раз, только на пустом диске.
#    mkfs уничтожает данные — проверить имя устройства дважды!
mkfs.ext4 -L photos /dev/vdb1

# 3. Точка монтирования
mkdir -p /mnt/photos

# 4. Узнаём UUID
blkid /dev/vdb1

# 5. Прописываем в /etc/fstab (nofail — чтобы сервер грузился без диска)
#    UUID=<uuid>  /mnt/photos  ext4  defaults,nofail,noatime  0  2

# 6. Монтируем и проверяем
mount -a
df -h /mnt/photos

# 7. Каталоги и права: писать должен пользователь, под которым работает Django,
#    читать — nginx (www-data). Если gunicorn работает под www-data,
#    владельца менять не нужно.
mkdir -p /mnt/photos/media/book_photos
chown -R www-data:www-data /mnt/photos/media
chmod -R u=rwX,g=rX,o=rX /mnt/photos/media
```

Важно: `noatime` снижает износ диска, `nofail` не даёт серверу уйти в
emergency mode, если диск отвалился.

## 5. nginx: отдача фото

Файл `/etc/nginx/sites-available/media.example.ru` (домен заменить на свой):

```nginx
# HTTP -> HTTPS, чтобы не было «смешанных» ссылок в карточках
server {
    listen 80;
    listen [::]:80;
    server_name media.example.ru;
    return 301 https://$host$request_uri;
}

server {
    listen 443 ssl;
    listen [::]:443 ssl;
    # nginx >= 1.25.1: директива отдельно. На старых версиях строку убрать,
    # а listen записать так: listen 443 ssl http2; / listen [::]:443 ssl http2;
    http2 on;
    server_name media.example.ru;

    # сертификат Let's Encrypt (выпускается certbot --nginx отдельным шагом)
    ssl_certificate     /etc/letsencrypt/live/media.example.ru/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/media.example.ru/privkey.pem;
    ssl_protocols TLSv1.2 TLSv1.3;

    # не светим версию nginx
    server_tokens off;

    # файлы берём прямо с внешнего диска
    root /mnt/photos;

    # не отдаём скрытые файлы (.env, .htaccess и т.п.)
    location ~ /\. { deny all; }

    # Листинг каталогов закрыт: /media/ и /media/book_photos/ не должны
    # отдавать оглавление — маркетплейсу нужен только сам файл.
    location /media/ {
        autoindex off;
        try_files $uri =404;

        # только чтение: запрещаем PUT/POST/DELETE снаружи
        limit_except GET HEAD { deny all; }

        # типы задаём явно: без этого часть клиентов получит octet-stream
        types {
            image/jpeg jpg jpeg;
            image/png  png;
            image/webp webp;
        }
        default_type application/octet-stream;

        # Имя объекта неизменно (uuid) -> кешируем навсегда, как это делал бакет.
        # Используем только add_header (без expires), иначе nginx пришлёт
        # два заголовка Cache-Control одновременно.
        add_header Cache-Control "public, max-age=31536000, immutable" always;

        # базовые заголовки безопасности
        add_header X-Content-Type-Options "nosniff" always;

        # фото не сжимаем — jpeg/webp уже сжаты
        gzip off;

        # эффективная отдача с диска и из кеша дескрипторов
        sendfile on;
        tcp_nopush on;
        open_file_cache max=2000 inactive=60s;
        open_file_cache_valid 30s;

        # крупные фото не обрезаем
        client_max_body_size 20m;
    }

    # всё остальное на этом домене не нужно
    location / {
        return 404;
    }
}
```

Включение и проверка:

```bash
ln -s /etc/nginx/sites-available/media.example.ru /etc/nginx/sites-enabled/
nginx -t                # синтаксис
systemctl reload nginx
```

## 6. Настройки Django

В текущем коде (`shop_admin/settings.py`, ветка `yaFoto`) всё нужное уже есть:

```python
MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'
MEDIA_BASE_URL = config('MEDIA_BASE_URL', default=MEDIA_URL)          # база публичных ссылок
PHOTO_S3_ENABLED = config('PHOTO_S3_ENABLED', default=False, cast=bool)
```

`resolve_photo_url()` разворачивает относительный путь `book_photos/...`
именно через `MEDIA_BASE_URL`, поэтому **правки кода не требуются** —
достаточно `.env`:

```dotenv
# база публичных ссылок: только абсолютный https, иначе маркетплейс
# получит относительный путь и не сможет скачать фото
MEDIA_BASE_URL=https://media.example.ru/media/

# облако выключаем: загрузка пойдёт в MEDIA_ROOT, в photos попадёт
# относительный путь book_photos/<папка>/<uuid>.jpg
PHOTO_S3_ENABLED=False
```

Остаётся один момент: `MEDIA_ROOT` жёстко равен `BASE_DIR / 'media'`.
Варианты, от самого безопасного:

1. **Симлинк** (код не меняется):
```bash
cd /srv/ready
mv media media.bak           # сначала перенести старые файлы на диск!
ln -s /mnt/photos/media media
```
2. **bind-mount** в `/etc/fstab` (прозрачно для приложения):
```
/mnt/photos/media  /srv/ready/media  none  bind,nofail  0  0
```
3. Правка settings на `MEDIA_ROOT = config('MEDIA_ROOT', default=BASE_DIR / 'media')` —
   1 строка, но это изменение конфига проекта, нужно согласование.

Проверка после правок:

```bash
python manage.py check
python manage.py shell -c "from django.conf import settings as s; \
print(s.MEDIA_ROOT); print(s.MEDIA_BASE_URL); print(s.PHOTO_S3_ENABLED)"
# MEDIA_ROOT должен указывать на внешний диск,
# MEDIA_BASE_URL — начинаться с https://
```


## 7. Перенос уже загруженных фото из облака (отдельная задача)

Сейчас в БД лежат два вида значений: абсолютные `https://storage.yandexcloud.net/...`
и относительные `book_photos/...`. Для переезда на диск нужно:

1. Скачать объекты из бакета в `/mnt/photos/media/`, сохранив ключ как путь
   (`book_photos/q0007/<uuid>.jpg`).
2. Заменить в `Book.photos` абсолютные ссылки на относительные пути.
3. Проверить, что каждая ссылка открывается через новый домен.

Пункты 1–2 требуют новой management-команды (обратной к существующей
`upload_book_photos`) — без согласования код не меняем.

## 8. Чек-лист проверки (обязательно перед импортом в Ozon)

```bash
HOST=https://media.example.ru
KEY=/media/book_photos/q0007/<uuid>.jpg

# 1. Код ответа и тип
curl -s -o /dev/null -w '%{http_code} %{content_type}\n' "$HOST$KEY"
# ожидаем: 200 image/jpeg

# 2. Заголовки кеша и безопасности
curl -sI "$HOST$KEY" | grep -i -E 'cache-control|content-type|x-content-type'
# ожидаем: public, max-age=31536000, immutable / image/jpeg / nosniff

# 3. HEAD (некоторые маркетплейсы проверяют размер до скачивания)
curl -sI -X HEAD "$HOST$KEY" | head -1
# ожидаем: HTTP/2 200

# 4. Range-запрос (докачка)
curl -s -o /dev/null -w '%{http_code}\n' -r 0-99 "$HOST$KEY"
# ожидаем: 206

# 5. Листинг закрыт
curl -s -o /dev/null -w '%{http_code}\n' "$HOST/media/"
curl -s -o /dev/null -w '%{http_code}\n' "$HOST/media/book_photos/"
# ожидаем: 403 или 404, но не 200

# 6. Запись снаружи запрещена
curl -s -o /dev/null -w '%{http_code}\n' -X PUT --data 'x' "$HOST$KEY"
# ожидаем: 405 или 403
```

Требования маркетплейсов, которые закрывает конфиг:

- [x] прямая ссылка на файл без редиректов и авторизации;
- [x] `https` с валидным сертификатом;
- [x] корректный `Content-Type` (`image/jpeg/png/webp`);
- [x] отсутствие капчи, JS и cookies-гейтов;
- [x] лимит размера ≥ 10–15 МБ (`client_max_body_size 20m`);
- [x] стабильный URL (uuid в имени + immutable-кеш).

## 9. Риски и что делать

| Риск | Последствие | Мера |
|---|---|---|
| VPS недоступен | новые импорты не скачают фото | второй сервер/резервный домен, мониторинг |
| Диск отмонтирован | 404 по всем ссылкам | `nofail` в fstab + алерт на `mountpoint -q` |
| Диск умер | потеря фото | nightly `rsync` на другой диск/облако |
| Сменили домен | ссылки в Ozon битые | не менять домен; при смене — перезаливка фото |
| Случайно удалили файл | 404 у одной карточки | бэкап + восстановление по ключу |
| Диск переполнен | загрузка падает | алерт по `df` (порог 85%) |

Минимальный мониторинг (cron, раз в 5 минут):

```bash
# диск примонтирован и файл отдаётся
mountpoint -q /mnt/photos || echo 'ALERT: диск не примонтирован'
[ "$(curl -s -o /dev/null -w '%{http_code}' https://media.example.ru/media/)" = "403" ] \
  || echo 'ALERT: /media/ отвечает не так'
df --output=pcent /mnt/photos | tail -1 | tr -dc '0-9' | awk '$1>85{print "ALERT: диск заполнен"}'
```

## 10. Откат на Object Storage

Переход обратимый: `PHOTO_S3_ENABLED=True` + `MEDIA_BASE_URL` на прежнее значение,
затем существующая команда переноса локальных файлов в бакет:

```bash
python manage.py upload_book_photos --dry-run   # посмотреть, что перенесётся
python manage.py upload_book_photos             # идемпотентный перенос
```

Абсолютные ссылки в БД при этом продолжают работать, относительные — тоже
(через `MEDIA_BASE_URL`), поэтому откат не ломает уже сохранённые карточки.

## 11. Порядок действий (кратко)

1. Диск примонтирован в `/mnt/photos`, права `www-data`.
2. `nginx -t` + `reload`, сертификат выпущен.
3. `.env`: `MEDIA_BASE_URL=https://<домен>/media/`, `PHOTO_S3_ENABLED=False`,
   `MEDIA_ROOT` — симлинк или bind-mount на `/mnt/photos/media`.
4. Загрузить тестовое фото через админку → проверить ссылку по чек-листу п. 8.
5. Настроить бэкап и мониторинг (п. 9).
6. Только после этого переносить исторические фото (п. 7).

