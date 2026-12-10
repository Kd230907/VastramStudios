import os
import sys
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse


# ============================================================
# BASE DIRECTORY
# ============================================================

BASE_DIR = Path(__file__).resolve().parent.parent

# Load local .env file if present (without overriding existing environment variables)
_ENV_FILE = BASE_DIR / ".env"
if _ENV_FILE.is_file():
    for _raw_line in _ENV_FILE.read_text(encoding="utf-8").splitlines():
        _line = _raw_line.strip()
        if not _line or _line.startswith("#") or "=" not in _line:
            continue
        _key, _val = _line.split("=", 1)
        _key = _key.strip()
        _val = _val.strip().strip('"').strip("'")
        if _key:
            os.environ.setdefault(_key, _val)


# ============================================================
# SECURITY & PRODUCTION SETTINGS
# ============================================================

from django.core.exceptions import ImproperlyConfigured

# 1. DEBUG Setting
# Default to True locally; default to False on Render or when DJANGO_DEBUG=False
_DEFAULT_DEBUG = "False" if os.environ.get("RENDER") else "True"
DEBUG = os.environ.get("DJANGO_DEBUG", _DEFAULT_DEBUG).lower() in ("true", "1", "yes")

# 2. SECRET_KEY Setting
# In production, DJANGO_SECRET_KEY must be provided via environment variables.
_ENV_SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY")
if _ENV_SECRET_KEY:
    SECRET_KEY = _ENV_SECRET_KEY
elif DEBUG:
    SECRET_KEY = "django-insecure-vastramstudios-development-key"
else:
    raise ImproperlyConfigured(
        "The DJANGO_SECRET_KEY environment variable must be set in production when DEBUG=False."
    )

# 3. ALLOWED_HOSTS Setting
# Explicit list of hostnames. Wildcard '*' is strictly prohibited.
_ENV_ALLOWED_HOSTS = os.environ.get("DJANGO_ALLOWED_HOSTS")
if _ENV_ALLOWED_HOSTS:
    ALLOWED_HOSTS = [h.strip() for h in _ENV_ALLOWED_HOSTS.split(",") if h.strip()]
elif DEBUG:
    ALLOWED_HOSTS = ["127.0.0.1", "localhost", "testserver"]
else:
    ALLOWED_HOSTS = ["127.0.0.1", "localhost"]

_RENDER_HOST = os.environ.get("RENDER_EXTERNAL_HOSTNAME", "").strip()
if _RENDER_HOST and _RENDER_HOST not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append(_RENDER_HOST)

# 4. CSRF_TRUSTED_ORIGINS Setting
_ENV_CSRF_ORIGINS = os.environ.get("DJANGO_CSRF_TRUSTED_ORIGINS")
if _ENV_CSRF_ORIGINS:
    CSRF_TRUSTED_ORIGINS = [o.strip() for o in _ENV_CSRF_ORIGINS.split(",") if o.strip()]
elif DEBUG:
    CSRF_TRUSTED_ORIGINS = [
        "http://127.0.0.1:8000",
        "http://localhost:8000",
    ]
else:
    CSRF_TRUSTED_ORIGINS = []

if _RENDER_HOST:
    _render_origin = f"https://{_RENDER_HOST}"
    if _render_origin not in CSRF_TRUSTED_ORIGINS:
        CSRF_TRUSTED_ORIGINS.append(_render_origin)

# 5. Cookie & Session Security Settings
SESSION_COOKIE_HTTPONLY = True
CSRF_COOKIE_HTTPONLY = False
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"

# 6. Reverse Proxy Header Support
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

if not DEBUG:
    # Production HTTPS Hardening
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_SSL_REDIRECT = os.environ.get("DJANGO_SECURE_SSL_REDIRECT", "True").lower() in ("true", "1", "yes")
    SECURE_REDIRECT_EXEMPT = [r"^api/health/$"]
    SECURE_HSTS_SECONDS = int(os.environ.get("DJANGO_HSTS_SECONDS", "31536000"))  # 1 year
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_HSTS_PRELOAD = True
    SECURE_CONTENT_TYPE_NOSNIFF = True
    SECURE_BROWSER_XSS_FILTER = True
    X_FRAME_OPTIONS = "DENY"
else:
    # Development HTTP Settings
    SESSION_COOKIE_SECURE = False
    CSRF_COOKIE_SECURE = False
    SECURE_SSL_REDIRECT = False
    SECURE_HSTS_SECONDS = 0


# ============================================================
# APPLICATIONS
# ============================================================

INSTALLED_APPS = [

    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",

    # Our VastramStudios app
    "store",

]


# ============================================================
# MIDDLEWARE
# ============================================================

MIDDLEWARE = [

    "django.middleware.security.SecurityMiddleware",

    "whitenoise.middleware.WhiteNoiseMiddleware",

    "django.contrib.sessions.middleware.SessionMiddleware",

    "django.middleware.common.CommonMiddleware",

    "django.middleware.csrf.CsrfViewMiddleware",

    "django.contrib.auth.middleware.AuthenticationMiddleware",

    "django.contrib.messages.middleware.MessageMiddleware",

    "django.middleware.clickjacking.XFrameOptionsMiddleware",

]


# ============================================================
# URL CONFIGURATION
# ============================================================

ROOT_URLCONF = "config.urls"


# ============================================================
# TEMPLATES
# ============================================================

TEMPLATES = [

    {
        "BACKEND":
            "django.template.backends.django.DjangoTemplates",

        "DIRS": [],

        "APP_DIRS": True,

        "OPTIONS": {

            "context_processors": [

                "django.template.context_processors.request",

                "django.contrib.auth.context_processors.auth",

                "django.contrib.messages.context_processors.messages",

                "store.context_processors.cart_count",

            ],

        },

    },

]


# ============================================================
# WSGI
# ============================================================

WSGI_APPLICATION = "config.wsgi.application"


# ============================================================
# DATABASE
# ============================================================

# ============================================================
# DATABASE CONFIGURATION
# Secure Admin-Only Database (PostgreSQL 18 & pgAdmin 4)
# ============================================================

USE_SQLITE = os.environ.get("USE_SQLITE", "0") == "1"
_DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()

if USE_SQLITE:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }
elif _DATABASE_URL:
    _parsed_db = urlparse(_DATABASE_URL)
    _db_query = parse_qs(_parsed_db.query)
    _db_options = {}
    if "sslmode" in _db_query and _db_query["sslmode"]:
        _db_options["sslmode"] = _db_query["sslmode"][0]
    elif (
        os.environ.get("DB_SSL_REQUIRE", "True").lower() in ("true", "1", "yes")
        and _parsed_db.hostname not in ("127.0.0.1", "localhost", None)
    ):
        _db_options["sslmode"] = "require"

    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": unquote(_parsed_db.path.lstrip("/")),
            "USER": unquote(_parsed_db.username or ""),
            "PASSWORD": unquote(_parsed_db.password or ""),
            "HOST": _parsed_db.hostname or "",
            "PORT": str(_parsed_db.port or "5432"),
            "CONN_MAX_AGE": int(os.environ.get("DB_CONN_MAX_AGE", "60")),
            "CONN_HEALTH_CHECKS": True,
            **({"OPTIONS": _db_options} if _db_options else {}),
        }
    }
else:
    # Enterprise Admin Database (PostgreSQL 18 - Managed visually via pgAdmin 4)
    # Credentials loaded securely from environment variables (no hardcoded passwords)
    DATABASES = {
        "default": {
            "ENGINE": os.environ.get("DB_ENGINE", "django.db.backends.postgresql"),
            "NAME": os.environ.get("DB_NAME", "vastram_db"),
            "USER": os.environ.get("DB_USER", "postgres"),
            "PASSWORD": os.environ.get("DB_PASSWORD", ""),
            "HOST": os.environ.get("DB_HOST", "127.0.0.1"),
            "PORT": os.environ.get("DB_PORT", "5432"),
        }
    }

# NOTE: If switching to XAMPP MySQL / phpMyAdmin:
# import pymysql
# pymysql.install_as_MySQLdb()
# DATABASES = {
#     "default": {
#         "ENGINE": "django.db.backends.mysql",
#         "NAME": "vastram_db",
#         "USER": "root",
#         "PASSWORD": "",
#         "HOST": "127.0.0.1",
#         "PORT": "3306",
#     }
# }


# ============================================================
# PASSWORD VALIDATION
# ============================================================

AUTH_PASSWORD_VALIDATORS = [

    {
        "NAME":
        "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
    },

    {
        "NAME":
        "django.contrib.auth.password_validation.MinimumLengthValidator",
    },

    {
        "NAME":
        "django.contrib.auth.password_validation.CommonPasswordValidator",
    },

    {
        "NAME":
        "django.contrib.auth.password_validation.NumericPasswordValidator",
    },

]


# ============================================================
# INTERNATIONALIZATION
# ============================================================

LANGUAGE_CODE = "en-us"

TIME_ZONE = "Asia/Kolkata"

USE_I18N = True

USE_TZ = True


# ============================================================
# STATIC & MEDIA FILES
# ============================================================

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

_IS_TESTING = len(sys.argv) > 1 and sys.argv[1] == "test"

STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": (
            "django.contrib.staticfiles.storage.StaticFilesStorage"
            if (DEBUG or _IS_TESTING)
            else "whitenoise.storage.CompressedManifestStaticFilesStorage"
        ),
    },
}

MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"


# ============================================================
# DEFAULT PRIMARY KEY
# ============================================================

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"


# VASTRAM customer authentication URLs
LOGIN_URL = "/login/"
LOGIN_REDIRECT_URL = "/account/"
LOGOUT_REDIRECT_URL = "/"

# Google OAuth 2.0 / Identity Services Client ID
GOOGLE_CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID", "")

# WhatsApp OTP Authentication Settings
# No live WhatsApp messaging API provider is integrated; enabled only in local DEBUG + WHATSAPP_DEMO_MODE
WHATSAPP_DEMO_MODE = os.environ.get("WHATSAPP_DEMO_MODE", "0") == "1"
WHATSAPP_AUTH_ENABLED = DEBUG and WHATSAPP_DEMO_MODE


# ============================================================
# LOGGING
# ============================================================

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "verbose": {
            "format": "[{levelname}] {asctime} {name}: {message}",
            "style": "{",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "verbose",
        },
    },
    "root": {
        "handlers": ["console"],
        "level": os.environ.get("DJANGO_LOG_LEVEL", "INFO"),
    },
    "loggers": {
        "django.request": {
            "handlers": ["console"],
            "level": "ERROR",
            "propagate": False,
        },
    },
}


