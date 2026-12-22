"""
Константы каталога книг (данные из class Book в admin_panel/models.py).

Списки choices и строковые дефолты вынесены из модели Book в отдельный модуль,
чтобы модель не содержала данных. Класс Book ссылается на эти константы.
Для обратной совместимости атрибуты SOURCE_* сохранены и как атрибуты класса Book.
"""

# --- Источники книг ---
SOURCE_MANUAL = 'manual'
SOURCE_EKSMO = 'eksmo'
SOURCE_AST = 'ast'
SOURCE_OZON = 'ozon'

SOURCE_CHOICES = [
    (SOURCE_MANUAL, 'Админка'),
    (SOURCE_EKSMO, 'Импорт Эксмо'),
    (SOURCE_AST, 'Импорт АСТ'),
    (SOURCE_OZON, 'Импорт Ozon'),
]

# --- Типы переплёта ---
COVER_TYPES = [
    ('hard', 'Твердый переплет'),
    ('soft', 'Мягкая обложка'),
    ('softSuper', 'Мягкая обложка, суперобложка'),
    ('klapan', 'Обложка с клапанами'),
    ('klapanSuper', 'Обложка с клапанами, суперобложка'),
    ('poluKozha', 'Полукожаный переплет'),
    ('hardSuper', 'Твердый переплет, суперобложка'),
    ('textile', 'Тканевый переплет'),
    ('textileSuper', 'Тканевый переплет, суперобложка'),
    ('block', 'Блок для переплета'),
    ('Bumvinyl', 'Бумвинил'),
    ('integral', 'Интегральный переплет'),
    ('integralSuper', 'Интегральный переплет, суперобложка'),
    ('leather', 'Кожаный переплет'),
    ('sheet', 'Листовое издание'),
    ('copper', 'Медный переплет'),
]

# --- Ставки НДС ---
VAT_RATES = [
    ('0', 'Без НДС'),
    ('10', '10%'),
    ('20', '20%'),
]

# --- Направление (жанр) ---
GENRE = [
    ('antic', 'Античная литература'),
    ('artbook', 'Артбук'),
    ('astrolog', 'Астрология'),
    ('business', 'Бизнес'),
    ('biography', 'Биография'),
    ('boevic', 'Боевик'),
    ('beauty_health', 'Красота и здоровье'),
    ('classic', 'Классики литературы'),
    ('comic', 'Комикс'),
    ('cooking', 'Кулинария'),
    ('drama', 'Драматургия'),
    ('detective', 'Детектив'),
    ('military', 'Военное дело'),
    ('graphic_novel', 'Графический роман'),
    ('home_garden', 'Дом и сад'),
    ('early_childhood', 'Дошкольное развитие детей'),
    ('fable', 'Басни'),
    ('information_technology', 'Информационные технологии'),
    ('art_culture', 'Искусство и культура'),
    ('history', 'История'),
    ('romance', 'Любовный роман'),
    ('manga', 'Манга'),
    ('manhwa', 'Манхва'),
    ('manhua', 'Маньхуа'),
    ('medicine', 'Медицина'),
    ('memoirs', 'Мемуары'),
    ('mystery', 'Мистика'),
    ('modern', 'Современная литература'),
    ('young_adult', 'Молодежная и подростковая литература (Young Adult)'),
    ('scientific', 'Научная и научно-популярная литература'),
    ('satire', 'Сатира, юмор'),
    ('sovetsk', 'Советские писатели'),
    ('pedagogy', 'Педагогика и логопедия'),
    ('politics', 'Политика и политология'),
    ('university', 'Пособие для вузов, ссузов, аспирантуры'),
    ('foreign_language', 'Пособие для изучения иностранных языков'),
    ('exam_prepEGE', 'Пособие для подготовки к ЕГЭ'),
    ('exam_prepOGE', 'Пособие для подготовки к ОГЭ'),
    ('exam_prepVPR', 'Пособие для подготовки к итоговому тестированию и ВПР'),
    ('school', 'Пособие для школы'),
    ('poetry', 'Поэзия'),
    ('law', 'Право и юриспруденция'),
    ('adventure', 'Приключения'),
    ('prose', 'Проза'),
    ('psychology', 'Психология'),
    ('journalism', 'Публицистика'),
    ('travel', 'Путешествия и туризм'),
    ('ranobe', 'Ранобэ'),
    ('religion', 'Религия'),
    ('self_development', 'Саморазвитие'),
    ('dictionary', 'Словарь'),
    ('sports', 'Спорт'),
    ('thriller', 'Триллер'),
    ('horror', 'Ужасы'),
    ('fantastic', 'Фантастика'),
    ('fantasy', 'Фэнтези'),
    ('hobby_creativity', 'Хобби и творчество'),
    ('hudozhka', 'Художественная'),
    ('esoterica_spirituality', 'Эзотерика и духовные практики'),
    ('economics_finance', 'Экономика и финансы'),
    ('encyclopedia_reference', 'Энциклопедия, справочник'),
    ('epic_folklore', 'Эпос и фольклор'),
]


# --- Целевая аудитория ---
TARGET_AUDIENCE = [
    ('for adults', 'Для взрослых'),
    ('for children', 'Для детей'),
]

# --- Возрастные ограничения ---
AGE_RESTRICTIONS = [
    ('18+', '18+'),
    ('16+', '16+'),
    ('12+', '12+'),
    ('10+', '10+'),
    ('9+', '9+'),
    ('8+', '8+'),
    ('7+', '7+'),
    ('6+', '6+'),
    ('5+', '5+'),
    ('4+', '4+'),
    ('3+', '3+'),
    ('2+', '2+'),
    ('1+', '1+'),
    ('0+', '0+'),
]

# --- Признак 18+ ---
IS_ADULT = [
    ('yes', 'Да'),
    ('no', 'Нет'),
]

# --- Язык издания ---
LANGUAGE_CHOICES = [
    ('russian', 'Русский'),
    ('old_russian', 'Старорусский'),
    ('english', 'Английский'),
    ('french', 'Французский'),
    ('german', 'Немецкий'),
    ('italian', 'Итальянский'),
    ('spanish', 'Испанский'),
    ('turkish', 'Турецкий'),
    ('chinese', 'Китайский'),
    ('korean', 'Корейский'),
    ('greek', 'Греческий'),
    ('portuguese', 'Португальский'),
    ('arabic', 'Арабский'),
    ('japanese', 'Японский'),
    ('vietnamese', 'Вьетнамский'),
    ('thai', 'Тайский'),
    ('ukrainian', 'Украинский'),
    ('polish', 'Польский'),
    ('czech', 'Чешский'),
    ('hungarian', 'Венгерский'),
    ('romanian', 'Румынский'),
    ('latin', 'Латинский'),
    ('other', 'Другой'),
]

# --- Сохранность ---
CONDITION_CHOICES = [
    ('excellent', 'Отличная'),
    ('good', 'Хорошая'),
    ('veriGood', 'Очень хорошая'),
    ('satisfactorily', 'Удовлетворительная'),
    ('bad', 'Плохая'),
]

# --- Тип книги ---
BOOK_TYPE = [
    ('printed book', 'Печатная книга'),
    ('second', 'Second-hand книга'),
    ('bookinist', 'Букинистика'),
    ('print_on_demand', 'Печать по требованию'),
]

# --- Тип бумаги ---
PAPER_TYPES = [
    ('offset', 'Офсетная'),
    ('art', 'Художественная'),
    ('newsprint', 'Газетная'),
    ('recycled', 'Макулатурная'),
    ('kremovaya', 'Кремовая'),
    ('design', 'Дизайнерская'),
    ('karton', 'Картон'),
    ('coated', 'Мелованная глянцевая'),
    ('coatedMat', 'Мелованная матовая'),
    ('kartograf', 'Картографическая'),
    ('vtorichka', 'Вторичной переработки'),
    ('vlaga', 'Влагостойкая'),
    ('puhlaya', 'Пухлая'),
    ('samokley', 'Самоклеющаяся'),
    ('tipograf', 'Типографская'),
]

# --- Статусы заказа витрины («Горы книг») ---
ORDER_STATUS_NEW = 'new'
ORDER_STATUS = [
    (ORDER_STATUS_NEW, 'Новый'),
    ('confirmed', 'Подтверждён'),
    ('shipped', 'Отправлен'),
    ('done', 'Выполнен'),
    ('cancelled', 'Отменён'),
]

# --- Способы получения заказа (значения совпадают с select в knigi) ---
DELIVERY_CHOICES = [
    ('courier', 'Курьер по Сочи'),
    ('post', 'Почта России'),
    ('pickup', 'Самовывоз: Сочи, Дагомыс'),
]


# --- Строковые дефолты полей ---
DEFAULT_SOURCE = SOURCE_MANUAL
DEFAULT_GENRE = 'fantastic'
DEFAULT_COVER_TYPE = 'hard'
DEFAULT_BOOK_TYPE = 'printed book'
DEFAULT_PAPER_TYPE = 'offset'
DEFAULT_LANGUAGE = 'russian'
DEFAULT_CONDITION = 'good'
DEFAULT_IS_ADULT = 'yes'
DEFAULT_AGE_RESTRICTION = '18+'
DEFAULT_TARGET_AUDIENCE = 'for children'
DEFAULT_VAT_RATE = '0'
DEFAULT_TNVED_CODE = (
    '4901100000 - Книги, брошюры, листовки и аналогичные печатные издания '
    'в виде отдельных листов, сфальцованные или несфальцованные'
)

# --- Лимит фотографий книги ---
# Единственный источник истины: админка (save_model) и виджет загрузки берут число отсюда.
MAX_BOOK_PHOTOS = 30

# --- Удаление фото из облака за одну операцию админки ---
# Столько ключей максимум убираем из бакета при сохранении/удалении книги
# (один запрос delete_objects): массовое удаление книг не должно висеть на S3.
# Остальное — частями: администратор увидит предупреждение со счётчиком.
MAX_CLOUD_PHOTO_DELETES = 1000

# --- Отпечаток каталога витрины (storefront/api.py) ---
# Ключ LocMemCache, под которым лежит COUNT + MAX(updated_at) видимых книг.
# Book.save()/delete() сбрасывают его в своём воркере (кэш LocMem у каждого
# воркера gunicorn свой, остальные ждут STOREFRONT_FINGERPRINT_TTL);
# массовые queryset.update() и QuerySet.delete() ждут TTL целиком.
CATALOG_FINGERPRINT_CACHE_KEY = 'storefront:catalog:fingerprint'
