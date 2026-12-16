from pathlib import Path
import sys
import os
from datetime import timedelta
from pathlib import Path
from dotenv import load_dotenv
BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

sys.path.append(os.path.join(BASE_DIR, 'chat_bot'))

# import sentry_sdk
# from sentry_sdk.integrations.django import DjangoIntegration

# Sentry SDK Initialization
# sentry_sdk.init(
#     dsn="https://d1d7dad87fea353d1efddce8ad4436e6@o4509308648488960.ingest.us.sentry.io/4509308725166080",
#     integrations=[DjangoIntegration()],
#     traces_sample_rate=1.0,
#     send_default_pii=True,
#     debug=True,  # Optional: shows SDK logs
# )

# Build paths inside the project
BASE_DIR = Path(__file__).resolve().parent.parent


def _require_secret(name: str, *, min_length: int = 32) -> str:
    """Fail closed: never fall back to empty or well-known insecure defaults."""
    value = (os.getenv(name) or "").strip()
    if not value:
        raise ImproperlyConfigured(
            f"{name} must be set in the environment (non-empty)."
        )
    if value.startswith("django-insecure-") or value in {"changeme", "secret", "password"}:
        raise ImproperlyConfigured(
            f"{name} must not use a known insecure placeholder value."
        )
    if len(value) < min_length:
        raise ImproperlyConfigured(
            f"{name} must be at least {min_length} characters."
        )
    return value


# Imported after Path/os; ImproperlyConfigured is Django's startup failure type.
from django.core.exceptions import ImproperlyConfigured  # noqa: E402

SECRET_KEY = _require_secret("DJANGO_SECRET_KEY")
DEBUG = False
ALLOWED_HOSTS = ['*']
# Hostile pages must not frame the widget. Cross-origin clinic embeds opt in via
# CHATBOT_FRAME_ANCESTORS (comma-separated origins); CSP is applied in middleware.
X_FRAME_OPTIONS = "SAMEORIGIN"
CHATBOT_FRAME_ANCESTORS = [
    o.strip()
    for o in os.getenv("CHATBOT_FRAME_ANCESTORS", "").split(",")
    if o.strip()
] or ["'self'"]


# Installed apps
INSTALLED_APPS = [
    "scout_apm.django",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "chat_bot",
    'rest_framework',
    'corsheaders',
    'rest_framework.authtoken',
    'rest_framework_simplejwt',
    'django_redis',
]

# Middleware Stack (Scout + Sentry ready)
# MIDDLEWARE = [
#     'whitenoise.middleware.WhiteNoiseMiddleware',
#     'django.middleware.security.SecurityMiddleware',
#     # 'django.contrib.sessions.middleware.SessionMiddleware',
#     'django.contrib.sessions.middleware.Session_engine',
#     'corsheaders.middleware.CorsMiddleware',  # Must be above CommonMiddleware
#     'django.middleware.common.CommonMiddleware',

#     "scout_apm.django.middleware.MiddlewareTimingMiddleware",  # Scout first timing middleware

#     'django.middleware.csrf.CsrfViewMiddleware',
#     'django.contrib.auth.middleware.AuthenticationMiddleware',
#     'django.contrib.messages.middleware.MessageMiddleware',

#     "scout_apm.django.middleware.ViewTimingMiddleware",  # Scout view timing middleware

#     'django.middleware.clickjacking.XFrameOptionsMiddleware',
# ]

MIDDLEWARE = [
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.middleware.security.SecurityMiddleware', 
    'corsheaders.middleware.CorsMiddleware',
    'django.middleware.common.CommonMiddleware',
    "scout_apm.django.middleware.MiddlewareTimingMiddleware",
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    "scout_apm.django.middleware.ViewTimingMiddleware",
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'chat_bot.middleware.FrameAncestorsMiddleware',
    'chat_bot.middleware.RequestAuditMiddleware',
]

ROOT_URLCONF = "healthcare_chatbot.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "healthcare_chatbot.wsgi.application"

# Database
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
    }
}

# Password validation
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# Internationalization
LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

# Static files
STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"

# Default primary key type
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Session Settings
# SESSION_ENGINE = 'django.contrib.sessions.backends.db'

SESSION_ENGINE = 'django.contrib.sessions.backends.cache'
SESSION_CACHE_ALIAS = 'default'

SESSION_COOKIE_NAME = 'chatbot_session'
SESSION_COOKIE_SAMESITE = 'None'
SESSION_COOKIE_SECURE = True
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_AGE = 60 * 60  # 4 minutes for testing
SESSION_EXPIRE_AT_BROWSER_CLOSE = False

# CSRF Settings
# Lax: cross-site POSTs from embed/clinic pages do not carry the CSRF cookie,
# so a trusted Origin alone cannot satisfy Django's CSRF check on /admin/.
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SECURE = True
# Widget/clinic script must not read the CSRF cookie (Bearer APIs do not need it).
CSRF_COOKIE_HTTPONLY = True

# CORS — never pair allow-all origins with credentials. That lets any site read
# cookie-authenticated responses (including /admin/ staff pages) when a staff
# browser allows third-party cookies (SameSite=None chatbot_session).
CORS_ALLOW_CREDENTIALS = True
CORS_ALLOW_ALL_ORIGINS = False
CORS_ALLOWED_ORIGINS = [
    o.strip()
    for o in os.getenv("CORS_ALLOWED_ORIGINS", "").split(",")
    if o.strip()
]
# Reuse frame-ancestors allowlist when CORS_ALLOWED_ORIGINS is unset so embeds
# that already opt in via CHATBOT_FRAME_ANCESTORS keep working.
if not CORS_ALLOWED_ORIGINS:
    CORS_ALLOWED_ORIGINS = [
        o for o in CHATBOT_FRAME_ANCESTORS if o.startswith(("http://", "https://"))
    ]
# CSRF trusted origins are explicit only — never fall back to CORS or
# frame-ancestors. Origins trusted to embed the widget must not count as
# same-site for CSRF on privileged endpoints (Django admin).
CSRF_TRUSTED_ORIGINS = [
    o.strip()
    for o in os.getenv("CSRF_TRUSTED_ORIGINS", "").split(",")
    if o.strip()
]
# Do not attach Access-Control-Allow-* to Django admin (or other non-API HTML).
CORS_URLS_REGEX = r"^/(?!admin(?:/|$)).*"

# DRF Settings
# REST_FRAMEWORK = {
#     'DEFAULT_AUTHENTICATION_CLASSES': (
#         'rest_framework.authentication.SessionAuthentication',
#         'rest_framework.authentication.TokenAuthentication',
#         'chat_bot.custom_jwt_authentication.CustomJWTAuthentication',
#     ),
#     'DEFAULT_PERMISSION_CLASSES': (
#         'rest_framework.permissions.IsAuthenticatedOrReadOnly',
#     )
# }


# CACHES = {
#     "default": {
#         "BACKEND": "django_redis.cache.RedisCache",
#         "LOCATION": "redis://127.0.0.1:6379/10",  # Update with your Redis URL
#         "OPTIONS": {
#             "CLIENT_CLASS": "django_redis.client.DefaultClient",
#         }
#     }
# }





# rediss:// enables TLS; django-redis ignores a bare OPTIONS["SSL"] flag.
# redis-py 5.x also defaults ssl_check_hostname=False — require hostname
# checks via CONNECTION_POOL_KWARGS so MITM certs for other hosts fail.
_REDIS_CACHE_HOST = os.getenv("REDIS_HOST", "DMTRedis.redis.cache.windows.net")
_REDIS_CACHE_PORT = os.getenv("REDIS_PORT", "6380")
_REDIS_CACHE_DB = os.getenv("REDIS_CACHE_DB", "10")
CACHES = {
    "default": {
        "BACKEND": "django_redis.cache.RedisCache",
        "LOCATION": (
            f"rediss://{_REDIS_CACHE_HOST}:{_REDIS_CACHE_PORT}/{_REDIS_CACHE_DB}"
        ),
        "OPTIONS": {
            "CLIENT_CLASS": "django_redis.client.DefaultClient",
            "PASSWORD": os.getenv("REDIS_PASSWORD", ""),
            "CONNECTION_POOL_KWARGS": {
                "ssl_cert_reqs": "required",
                "ssl_check_hostname": True,
            },
        },
    }
}






REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': (
        'rest_framework_simplejwt.authentication.JWTAuthentication',
    ),
    'DEFAULT_PERMISSION_CLASSES': (
        'rest_framework.permissions.IsAuthenticated',  # or use @permission_classes
    ),
}

# Empty JWT signing keys let some PyJWT builds accept forged guest tokens.
JWT_SECRET_KEY = _require_secret("JWT_SECRET_KEY")


# SIMPLE_JWT = {
#     "ALGORITHM": "HS256",                      # Default
#     "SIGNING_KEY": JWT_SECRET_KEY,                 # Used to sign the token

# }

SIMPLE_JWT = {
    "ALGORITHM": "HS256",
    "SIGNING_KEY": JWT_SECRET_KEY,
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=300),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=1),
    "AUTH_HEADER_TYPES": ("Bearer",),
    "AUTH_TOKEN_CLASSES": ("rest_framework_simplejwt.tokens.AccessToken",),
}



# CORS_ALLOW_HEADERS = list(default_headers) + [
#     'authorization',
#     'content-type',
# ]

# ScoutAPM — key from env only; never commit SCOUT_KEY literals.
# Rotate any historically exposed Scout agent keys in the Scout dashboard.
SCOUT_KEY = (os.getenv("SCOUT_KEY") or "").strip()
SCOUT_NAME = (os.getenv("SCOUT_NAME") or "EVAA").strip() or "EVAA"
SCOUT_MONITOR = bool(SCOUT_KEY) and (
    (os.getenv("SCOUT_MONITOR") or "true").strip().lower()
    in ("1", "true", "yes", "on")
)


# #======================================================================================

# from pathlib import Path
# import sys
# import os
# from pathlib import Path
# BASE_DIR = Path(__file__).resolve().parent.parent

# # ... previous imports unchanged
# BASE_DIR = Path(__file__).resolve().parent.parent
# sys.path.append(os.path.join(BASE_DIR, 'chat_bot'))

# # --- your SECRET_KEY, DEBUG, ALLOWED_HOSTS etc. ---

# INSTALLED_APPS = [
#     "scout_apm.django",
#     "django.contrib.admin",
#     "django.contrib.auth",
#     "django.contrib.contenttypes",
#     "django.contrib.sessions",
#     "django.contrib.messages",
#     "django.contrib.staticfiles",
#     "chat_bot",
#     "rest_framework",
#     "corsheaders",
#     "rest_framework.authtoken",
#     "rest_framework_simplejwt",
#     "django_redis",  # ✅ required for Redis backend
# ]

# MIDDLEWARE = [
#     'whitenoise.middleware.WhiteNoiseMiddleware',
#     'django.middleware.security.SecurityMiddleware',
#     'chat_bot.middleware.cookieless_session_middleware.CookielessSessionMiddleware',  # New cookieless middleware
#     'corsheaders.middleware.CorsMiddleware',
#     'django.middleware.common.CommonMiddleware',
#     "scout_apm.django.middleware.MiddlewareTimingMiddleware",
#     'django.middleware.csrf.CsrfViewMiddleware',
#     'django.contrib.sessions.middleware.SessionMiddleware',  # Keep for compatibility
#     'django.contrib.auth.middleware.AuthenticationMiddleware',
#     'django.contrib.messages.middleware.MessageMiddleware',
#     "scout_apm.django.middleware.ViewTimingMiddleware",
#     'django.middleware.clickjacking.XFrameOptionsMiddleware',
# ]


# TEMPLATES = [
#     {
#         "BACKEND": "django.template.backends.django.DjangoTemplates",
#         "DIRS": [BASE_DIR / "templates"],
#         "APP_DIRS": True,
#         "OPTIONS": {
#             "context_processors": [
#                 "django.template.context_processors.debug",
#                 "django.template.context_processors.request",
#                 "django.contrib.auth.context_processors.auth",
#                 "django.contrib.messages.context_processors.messages",
#             ],
#         },
#     },
# ]


# # ======================= ✅ SESSION SETTINGS WITH REDIS =======================

# SESSION_ENGINE = 'django.contrib.sessions.backends.cache'
# SESSION_CACHE_ALIAS = 'default'

# SESSION_COOKIE_NAME = 'chatbot_session'
# SESSION_COOKIE_SAMESITE = 'None'
# SESSION_COOKIE_SECURE = True
# SESSION_COOKIE_HTTPONLY = True
# SESSION_COOKIE_AGE = 1800  # 30 minutes
# SESSION_EXPIRE_AT_BROWSER_CLOSE = True

# # ======================= ✅ CORS & CSRF SETTINGS FOR CROSS-DOMAIN IFRAME SUPPORT =======================

# # CORS Settings
# CORS_ALLOW_CREDENTIALS = True
# CORS_ALLOW_ALL_ORIGINS = True

# # Specific origins for cross-domain iframe support
# CORS_ALLOWED_ORIGINS = [
#     "https://brunetpinecone.eyeclinic.ai",
# ]

# # CSRF Settings for cross-domain requests
# CSRF_TRUSTED_ORIGINS = [
#     "https://brunetpinecone.eyeclinic.ai",
# ]

# # CSRF Cookie settings for cross-domain support
# CSRF_COOKIE_SAMESITE = 'None'
# CSRF_COOKIE_SECURE = True

# # ======================= ✅ REDIS CACHE SETTINGS =======================

# CACHES = {
#     "default": {
#         "BACKEND": "django_redis.cache.RedisCache",
#         "LOCATION": "rediss://DMTRedis.redis.cache.windows.net:6380/10",
#         "OPTIONS": {
#             "CLIENT_CLASS": "django_redis.client.DefaultClient",
#             "PASSWORD": os.getenv("REDIS_PASSWORD", ""),
#             "SSL": True,
#         }
#     }
# }

# # ======================= REST, JWT, STATIC, ETC (unchanged) =======================

# REST_FRAMEWORK = {
#     'DEFAULT_AUTHENTICATION_CLASSES': (
#         'rest_framework_simplejwt.authentication.JWTAuthentication',
#     ),
#     'DEFAULT_PERMISSION_CLASSES': (
#         'rest_framework.permissions.IsAuthenticated',
#     ),
# }

# DATABASES = {
#     "default": {
#         "ENGINE": "django.db.backends.sqlite3",
#         "NAME": BASE_DIR / "db.sqlite3",
#     }
# }


# SIMPLE_JWT = {
#     "ALGORITHM": "HS256",
#     "SIGNING_KEY": JWT_SECRET_KEY,
# }

# STATIC_URL = "/static/"
# STATICFILES_DIRS = [BASE_DIR / "static"]
# STATIC_ROOT = BASE_DIR / "staticfiles"

# SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "")

# JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY", "")

# SCOUT_MONITOR / SCOUT_KEY / SCOUT_NAME — see active block above (env only).
# ALLOWED_HOSTS = ['*']
# ROOT_URLCONF = "healthcare_chatbot.urls"

# # ======================= ✅ IFRAME COMPATIBILITY SETTINGS =======================

# # Allow the application to be embedded in iframes from any origin
# X_FRAME_OPTIONS = 'ALLOWALL'

# # Additional security headers for iframe compatibility
# SECURE_CROSS_ORIGIN_OPENER_POLICY = None