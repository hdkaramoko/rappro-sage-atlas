"""Configuration Django, pilotée par variables d'environnement."""

import os
import sys
from pathlib import Path
from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
# Le contrat pur est partagé avec le moteur du même dépôt, sans importer pandas.
sys.path.append(str(BASE_DIR.parent))
load_dotenv(BASE_DIR / ".env")

SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "cle-locale-a-remplacer")
DEBUG = os.getenv("DJANGO_DEBUG", "true").lower() == "true"
SECURE_PROXY_SSL_HEADER = (
    "HTTP_X_FORWARDED_PROTO",
    "https",
)
# Politique simple : chaque campagne SQLite complète justifie des statistiques fraîches.
# Aucun seuil de volume arbitraire ; les actions métier ne déclenchent pas ce service.
SQLITE_STATISTICS_AUTO = os.getenv("SQLITE_STATISTICS_AUTO", "true").lower() == "true"
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "standard": {
            "format": "{asctime} [{levelname}] {name}: {message}",
            "style": "{",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "standard",
            "stream": "ext://sys.stdout",
        },
    },
    "root": {
        "handlers": ["console"],
        "level": "WARNING",
    },
    "loggers": {
        "imports_app.metrics": {
            "handlers": ["console"],
            "level": "INFO",
            "propagate": False,
        },
        "django": {
            "handlers": ["console"],
            "level": "INFO",
            "propagate": False,
        },
        "django.request": {
            "handlers": ["console"],
            "level": "ERROR",
            "propagate": False,
        },
        "reconciliation": {
            "handlers": ["console"],
            "level": "INFO",
            "propagate": False,
        },
    },
}
ALLOWED_HOSTS = [
    h.strip() for h in os.getenv("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")
]

CSRF_TRUSTED_ORIGINS = [
    origin.strip()
    for origin in os.getenv("CSRF_TRUSTED_ORIGINS", "").split(",")
    if origin.strip()
]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    "accounts",
    "projects",
    "reconciliation",
    "imports_app",
    "dashboard",
    "maintenance",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "reconciliation.retention_gate.RetentionGateMiddleware",
    "maintenance.middleware.MaintenanceSafeSessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "maintenance.middleware.MaintenanceMiddleware",
    "accounts.session_idle.IdleSessionMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
ROOT_URLCONF = "config.urls"
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "imports_app.context_processors.import_status",
                "accounts.session_idle.session_context",
            ]
        },
    }
]
WSGI_APPLICATION = "config.wsgi.application"

# Section DATA BASE


def get_db_env(name):
    return (
        os.getenv(f"POSTGRESQL_ADDON_{name}")
        or os.getenv(f"POSTGRES_{name}")
    )


db_host = get_db_env("HOST")
db_name = get_db_env("DB")
db_user = get_db_env("USER")
db_password = get_db_env("PASSWORD")
db_port = get_db_env("PORT") or "5432"

if all([db_host, db_name, db_user, db_password]):
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": db_name,
            "USER": db_user,
            "PASSWORD": db_password,
            "HOST": db_host,
            "PORT": db_port,
        }
    }
    db_sslmode = get_db_env("SSLMODE")
    if db_sslmode:
        DATABASES["default"]["OPTIONS"] = {"sslmode": db_sslmode}
else:
    if os.getenv("DJANGO_ENV", "development").lower() != "development":
        raise ImproperlyConfigured(
            "Configuration PostgreSQL incomplète. "
            "Démarrage refusé pour éviter un fallback SQLite."
        )

    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
            "OPTIONS": {"timeout": 30},
        }
    }


AUTH_PASSWORD_VALIDATORS = (
    []
    if DEBUG
    else [
        {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
        {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
        {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
        {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
    ]
)
LANGUAGE_CODE = "fr-fr"
TIME_ZONE = "Europe/Paris"
USE_I18N = True
USE_TZ = True
FORCE_SCRIPT_NAME = os.getenv("FORCE_SCRIPT_NAME", None)
STATIC_URL = os.getenv("DJANGO_STATIC_URL", "/proxy/8000/static/")
STATICFILES_DIRS = [BASE_DIR / "static"]
STATICFILES_STORAGE = "whitenoise.storage.CompressedManifestStaticFilesStorage"
STATIC_ROOT = Path(os.getenv("DJANGO_STATIC_ROOT", str(BASE_DIR / "staticfiles")))
# Django récent utilise STORAGES ; activation explicite pour conserver les
# paramètres historiques des déploiements qui ne définissent pas cette variable.
if os.getenv("DJANGO_STATICFILES_STORAGE"):
    STORAGES = {
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": os.environ["DJANGO_STATICFILES_STORAGE"]},
    }
SESSION_COOKIE_SECURE = os.getenv("DJANGO_SESSION_COOKIE_SECURE", "false").lower() == "true"
CSRF_COOKIE_SECURE = os.getenv("DJANGO_CSRF_COOKIE_SECURE", "false").lower() == "true"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
AUTH_USER_MODEL = "accounts.User"
LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "dashboard:index"
LOGOUT_REDIRECT_URL = "login"

# L'échéance en base est renouvelée uniquement par une activité reconnue.
try:
    SESSION_IDLE_TIMEOUT_SECONDS = int(os.getenv("SESSION_IDLE_TIMEOUT_SECONDS", "1800"))
    if SESSION_IDLE_TIMEOUT_SECONDS <= 0:
        raise ValueError()
except ValueError as exc:
    raise ImproperlyConfigured("SESSION_IDLE_TIMEOUT_SECONDS doit être un entier positif") from exc
SESSION_IDLE_WARNING_SECONDS = 120
SESSION_COOKIE_AGE = SESSION_IDLE_TIMEOUT_SECONDS
SESSION_ENGINE = "accounts.session_backend"
SESSION_SAVE_EVERY_REQUEST = False
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
CSRF_FAILURE_VIEW = "accounts.session_views.csrf_failure"

MATCHING_JOB_ROOT = Path(os.getenv("MATCHING_JOB_ROOT", str(BASE_DIR / "var" / "matching")))
MATCHING_JOB_RUNNER = os.getenv("MATCHING_JOB_RUNNER", "local")
MATCHING_STORAGE_BACKEND = os.getenv("MATCHING_STORAGE_BACKEND", "filesystem")
MATCHING_S3_BUCKET = os.getenv("MATCHING_S3_BUCKET", "")
CELLAR_ADDON_HOST = os.getenv("CELLAR_ADDON_HOST", "")
CELLAR_ADDON_KEY_ID = os.getenv("CELLAR_ADDON_KEY_ID", "")
CELLAR_ADDON_KEY_SECRET = os.getenv("CELLAR_ADDON_KEY_SECRET", "")
CAMPAIGN_RETENTION_REDUCTION_ENABLED = os.getenv("CAMPAIGN_RETENTION_REDUCTION_ENABLED", "0") == "1"
CAMPAIGN_RETENTION_ENVIRONMENT_ID = os.getenv("CAMPAIGN_RETENTION_ENVIRONMENT_ID", "")
CAMPAIGN_RETENTION_RECEIPT_KEY_FILE = os.getenv("CAMPAIGN_RETENTION_RECEIPT_KEY_FILE", "")
if MATCHING_STORAGE_BACKEND not in {"filesystem", "s3"}:
    raise ImproperlyConfigured("MATCHING_STORAGE_BACKEND doit être filesystem ou s3")
if MATCHING_STORAGE_BACKEND == "s3":
    if not all((MATCHING_S3_BUCKET, CELLAR_ADDON_HOST, CELLAR_ADDON_KEY_ID, CELLAR_ADDON_KEY_SECRET)):
        raise ImproperlyConfigured("Configuration Cellar incomplète")
    if MATCHING_JOB_RUNNER != "supervised" or DATABASES["default"]["ENGINE"] != "django.db.backends.postgresql":
        raise ImproperlyConfigured("Cellar exige PostgreSQL et MATCHING_JOB_RUNNER=supervised")
if MATCHING_JOB_RUNNER not in {"local", "supervised"}:
    raise ImproperlyConfigured("MATCHING_JOB_RUNNER doit être local ou supervised")
MATCHING_IMPORT_BATCH_SIZE = int(os.getenv("MATCHING_IMPORT_BATCH_SIZE", "500"))
MATCHING_MAX_ATTEMPTS = int(os.getenv("MATCHING_MAX_ATTEMPTS", "3"))
MATCHING_HEARTBEAT_TIMEOUT = int(os.getenv("MATCHING_HEARTBEAT_TIMEOUT", "120"))

# Export synchrone privé ; augmenter le volume exige une validation de la cible.
try:
    JDD_EXPORT_MAX_ROWS = int(os.getenv("JDD_EXPORT_MAX_ROWS", "1000"))
    JDD_EXPORT_MAX_SECONDS = float(os.getenv("JDD_EXPORT_MAX_SECONDS", "20"))
    JDD_EXPORT_MAX_BYTES = int(os.getenv("JDD_EXPORT_MAX_BYTES", "33554432"))
    if not (1 <= JDD_EXPORT_MAX_ROWS <= 1_048_575 and 0 < JDD_EXPORT_MAX_SECONDS <= 20
            and JDD_EXPORT_MAX_BYTES > 0):
        raise ValueError
except ValueError as exc:
    raise ImproperlyConfigured("Limites d'export JDD invalides") from exc
MATCHING_RETENTION_DAYS = int(os.getenv("MATCHING_RETENTION_DAYS", "30"))
# Parcours différé : indépendant des protections du parcours immédiat existant.
EXPORT_ROOT = Path(os.getenv("EXPORT_ROOT", str(BASE_DIR / "var" / "exports")))
EXPORT_TEMP_ROOT = Path(os.getenv("EXPORT_TEMP_ROOT", str(BASE_DIR / "var" / "export-tmp")))
EXPORT_STORAGE_BACKEND = os.getenv("EXPORT_STORAGE_BACKEND", "filesystem")
EXPORT_S3_BUCKET = os.getenv("EXPORT_S3_BUCKET", MATCHING_S3_BUCKET)
try:
    EXPORT_MAX_ROWS = int(os.getenv("EXPORT_MAX_ROWS", "1048575"))
    EXPORT_MAX_BYTES = int(os.getenv("EXPORT_MAX_BYTES", "700000000"))
    EXPORT_MAX_SECONDS = int(os.getenv("EXPORT_MAX_SECONDS", "3600"))
    EXPORT_TEMP_BYTES = int(os.getenv("EXPORT_TEMP_BYTES", str(15 * 1024**3)))
    EXPORT_STORAGE_BYTES = int(os.getenv("EXPORT_STORAGE_BYTES", str(3 * 1024**3)))
    EXPORT_RETENTION_SECONDS = int(os.getenv("EXPORT_RETENTION_SECONDS", "3600"))
    EXPORT_PURGE_SECONDS = int(os.getenv("EXPORT_PURGE_SECONDS", "900"))
    EXPORT_HEARTBEAT_SECONDS = int(os.getenv("EXPORT_HEARTBEAT_SECONDS", "5"))
    EXPORT_STALE_SECONDS = int(os.getenv("EXPORT_STALE_SECONDS", "120"))
    EXPORT_TRANSFER_SECONDS = int(os.getenv("EXPORT_TRANSFER_SECONDS", "3600"))
    EXPORT_STORAGE_SECONDS = int(os.getenv("EXPORT_STORAGE_SECONDS", "900"))
    if not (1 <= EXPORT_MAX_ROWS <= 1048575 and EXPORT_MAX_BYTES > 0
            and EXPORT_STORAGE_BYTES >= EXPORT_MAX_BYTES and EXPORT_TEMP_BYTES > 0
            and EXPORT_MAX_SECONDS > 0 and 0 < EXPORT_RETENTION_SECONDS <= 3600
            and 0 < EXPORT_PURGE_SECONDS <= 900
            and 0 < EXPORT_HEARTBEAT_SECONDS < EXPORT_STALE_SECONDS
            and EXPORT_TRANSFER_SECONDS > 0 and EXPORT_STORAGE_SECONDS > 0):
        raise ValueError
except ValueError as exc:
    raise ImproperlyConfigured("Limites d'export asynchrone invalides") from exc
if EXPORT_STORAGE_BACKEND not in {"filesystem", "s3"}:
    raise ImproperlyConfigured("EXPORT_STORAGE_BACKEND doit être filesystem ou s3")
if EXPORT_STORAGE_BACKEND == "s3" and not all((
    EXPORT_S3_BUCKET, CELLAR_ADDON_HOST, CELLAR_ADDON_KEY_ID, CELLAR_ADDON_KEY_SECRET,
)):
    raise ImproperlyConfigured("Configuration Cellar export incomplète")
_export_paths = [EXPORT_ROOT.resolve(), EXPORT_TEMP_ROOT.resolve(), MATCHING_JOB_ROOT.resolve()]
if any(a.is_relative_to(b) or b.is_relative_to(a)
       for index, a in enumerate(_export_paths) for b in _export_paths[index + 1:]):
    raise ImproperlyConfigured("Les répertoires imports et exports doivent être distincts")
FILE_UPLOAD_TEMP_DIR = os.getenv("FILE_UPLOAD_TEMP_DIR") or None
MATCHING_MAX_FILE_BYTES = 5 * 1024**3
FILE_UPLOAD_HANDLERS = ["imports_app.upload_handlers.HashedTemporaryFileUploadHandler"]

# L'import de comptes utilise exclusivement un tampon RAM borné par requête.
USER_IMPORT_MAX_BYTES = int(os.getenv("USER_IMPORT_MAX_BYTES", str(5 * 1024**2)))
USER_IMPORT_MAX_ROWS = int(os.getenv("USER_IMPORT_MAX_ROWS", "500"))

# SDK source retries are disabled: the reader owns this independent budget.
MATCHING_S3_MAX_RETRIES = int(os.getenv("MATCHING_S3_MAX_RETRIES", "8"))
MATCHING_S3_RETRY_BASE_DELAY = float(os.getenv("MATCHING_S3_RETRY_BASE_DELAY", "1"))
MATCHING_S3_RETRY_MAX_DELAY = float(os.getenv("MATCHING_S3_RETRY_MAX_DELAY", "30"))
MATCHING_S3_RETRY_MAX_SECONDS = float(os.getenv("MATCHING_S3_RETRY_MAX_SECONDS", "180"))
MATCHING_S3_CONNECT_TIMEOUT = float(os.getenv("MATCHING_S3_CONNECT_TIMEOUT", "5"))
MATCHING_S3_READ_TIMEOUT = float(os.getenv("MATCHING_S3_READ_TIMEOUT", "10"))
if MATCHING_S3_MAX_RETRIES < 0 or any(value <= 0 for value in (
    MATCHING_S3_RETRY_BASE_DELAY, MATCHING_S3_RETRY_MAX_DELAY,
    MATCHING_S3_RETRY_MAX_SECONDS, MATCHING_S3_CONNECT_TIMEOUT, MATCHING_S3_READ_TIMEOUT,
)):
    raise ImproperlyConfigured("Les délais S3 doivent être positifs et les retries non négatifs")
