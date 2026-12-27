import os
from email.utils import parseaddr
from ipaddress import ip_network
from pathlib import Path
from urllib.parse import urlsplit

import dj_database_url
from django.core.exceptions import ImproperlyConfigured
from django.utils.translation import gettext_lazy as _
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")
DEBUG = os.getenv("DJANGO_DEBUG", "false").lower() == "true"
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
if len(SECRET_KEY) < 40:
    raise ImproperlyConfigured("Run scripts/setup_dev.py to create local secrets before starting.")
SSO_BASE_URL = os.getenv("SSO_BASE_URL", "http://127.0.0.1:8090").rstrip("/")
if not DEBUG and not SSO_BASE_URL.startswith("https://"):
    raise ImproperlyConfigured("SSO_BASE_URL must use HTTPS outside local development.")
ALLOWED_HOSTS = os.getenv("DJANGO_ALLOWED_HOSTS", "127.0.0.1,localhost").split(",")
try:
    TRUSTED_PROXY_CIDRS = tuple(
        ip_network(value.strip()) for value in os.getenv("TRUSTED_PROXY_CIDRS", "").split(",") if value.strip()
    )
except ValueError as error:
    raise ImproperlyConfigured("TRUSTED_PROXY_CIDRS must contain valid IP networks") from error
INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "accounts.apps.AccountsConfig",
    "oauth2_provider",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "accounts.middleware.UploadLimitMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "accounts.middleware.AccountLocaleMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "accounts.middleware.ResponsePolicyMiddleware",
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
                "django.template.context_processors.i18n",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "accounts.context.site",
            ]
        },
    }
]
WSGI_APPLICATION = "config.wsgi.application"
DATABASES = {
    "default": dj_database_url.config(
        default=f"sqlite:///{BASE_DIR / '.data' / 'dev.sqlite3'}",
        conn_max_age=0,
    )
}
AUTH_USER_MODEL = "accounts.User"
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
    "accounts.hashers.LegacyGoBCryptHasher",
]
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 10}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
LANGUAGE_CODE = "zh-hans"
LANGUAGES = [("zh-hans", "简体中文"), ("en", "English"), ("ja", "日本語"), ("ko", "한국어")]
LOCALE_PATHS = [BASE_DIR / "locale"]
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}
# Game accounts (/api/v1/game/account/*) belong to this public Application, created by
# migration 0007. A sign-in expires this many days after its last use.
GAME_ACCOUNT_CLIENT_ID = "OurTaikoPlay"
GAME_ACCOUNT_IDLE_DAYS = 30
# Reverse browser-based OIDC: Viewer authenticates its own users. Disabled
# until Viewer publishes a stable OP and issues a distinct confidential RP key.
SAKURA_REVERSE_OIDC_ENABLED = os.getenv("SAKURA_REVERSE_OIDC_ENABLED", "false").lower() == "true"
SAKURA_REVERSE_OIDC_CLIENT_ID = os.getenv("SAKURA_REVERSE_OIDC_CLIENT_ID", "")
SAKURA_REVERSE_OIDC_CLIENT_SECRET = os.getenv("SAKURA_REVERSE_OIDC_CLIENT_SECRET", "")
# A Viewer account with no OurTaiko pair may create a new ordinary account on first sign-in.
SAKURA_REVERSE_SIGNUP_ENABLED = os.getenv("SAKURA_REVERSE_SIGNUP_ENABLED", "false").lower() == "true"
# Sign in with a one-time code sent to the verified mailbox (/login/email/). Set to "false" to
# hide the tab and return 404 from its routes.
EMAIL_CODE_LOGIN_ENABLED = os.getenv("EMAIL_CODE_LOGIN_ENABLED", "true").lower() == "true"
# Binding a bilibili account by a code in its public signature (/link/bilibili/). Off by default:
# it reads an unofficial bilibili interface, which must first be seen to answer from the server.
BILIBILI_LINK_ENABLED = os.getenv("BILIBILI_LINK_ENABLED", "false").lower() == "true"
# cleanup_auth deletes external interface audit rows (/internal/v1/external/*) after this many days.
EXTERNAL_AUDIT_DAYS = 90
# How long it is remembered that a service's mail was sent, so that asking again sends none.
SERVICE_MAIL_DAYS = 90
# cleanup_auth deletes an account whose email was never confirmed and that never signed in
# this many days after registering, freeing its name and email.
UNVERIFIED_ACCOUNT_DAYS = 1
# Avatars are re-encoded to WebP and stored under the "sso/" prefix of the bucket.
# Credentials come from the AWS SDK chain (AWS_ACCESS_KEY_ID/AWS_SECRET_ACCESS_KEY or a role).
S3_BUCKET = os.getenv("S3_BUCKET", "")
# Complete CDN prefix for avatars (including /sso/avatars).
AVATAR_CDN_BASE_URL = os.getenv("AVATAR_CDN_BASE_URL", "").rstrip("/")
if AVATAR_CDN_BASE_URL:
    parsed = urlsplit(AVATAR_CDN_BASE_URL)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or "?" in AVATAR_CDN_BASE_URL
        or "#" in AVATAR_CDN_BASE_URL
        or any(c.isspace() or c in "\\;\"'" for c in AVATAR_CDN_BASE_URL)
    ):
        raise ImproperlyConfigured(
            "AVATAR_CDN_BASE_URL must be an HTTPS URL without credentials, query or fragment."
        )
if S3_BUCKET:
    STORAGES["avatars"] = {
        "BACKEND": "storages.backends.s3.S3Storage",
        "OPTIONS": {
            "bucket_name": S3_BUCKET,
            "region_name": os.getenv("AWS_REGION") or None,
            "endpoint_url": os.getenv("S3_ENDPOINT_URL") or None,
            "location": os.getenv("S3_PREFIX", "sso").strip("/"),
            "default_acl": None,
            "file_overwrite": True,
            "object_parameters": {
                "ContentType": "image/webp",
                "CacheControl": "public, max-age=60",
            },
        },
    }
elif DEBUG:
    STORAGES["avatars"] = {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
        "OPTIONS": {"location": BASE_DIR / ".data" / "s3" / "sso"},  # Mirrors the bucket layout.
    }
else:
    raise ImproperlyConfigured("S3_BUCKET is required for avatar storage outside local development.")
AVATAR_MAX_UPLOAD_BYTES = 5 * 1024 * 1024
# Enable only behind a proxy that overwrites X-Forwarded-Proto. The container
# binds to loopback, so untrusted public clients cannot supply this header directly.
if os.getenv("TRUST_PROXY_HEADERS", "false").lower() == "true":
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
LOGIN_URL = "/login/"
LOGIN_REDIRECT_URL = "/"
LOGOUT_REDIRECT_URL = "/login/"
SESSION_COOKIE_NAME = "ourtaiko_sso_session"
CSRF_COOKIE_NAME = "ourtaiko_sso_csrf"
SESSION_COOKIE_AGE = 7 * 86400
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG
CSRF_TRUSTED_ORIGINS = [SSO_BASE_URL]
CSRF_FAILURE_VIEW = "accounts.views.csrf_failure"
SECURE_SSL_REDIRECT = not DEBUG
SECURE_HSTS_SECONDS = 0 if DEBUG else 31536000
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
DATA_UPLOAD_MAX_MEMORY_SIZE = 32768
PASSWORD_RESET_TIMEOUT = 1800
EMAIL_BACKEND = os.getenv("EMAIL_BACKEND", "django.core.mail.backends.filebased.EmailBackend")
EMAIL_FILE_PATH = BASE_DIR / ".data" / "emails"
DEFAULT_FROM_EMAIL = os.getenv("DEFAULT_FROM_EMAIL", "OurTaiko <no-reply@localhost>")
EMAIL_HOST = os.getenv("EMAIL_HOST", "")
EMAIL_PORT = int(os.getenv("EMAIL_PORT", "587"))
EMAIL_HOST_USER = os.getenv("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_SSL = os.getenv("EMAIL_USE_SSL", "false").lower() == "true"
EMAIL_USE_TLS = os.getenv("EMAIL_USE_TLS", "false" if EMAIL_USE_SSL else "true").lower() == "true"
EMAIL_TIMEOUT = 10


def email_senders(getenv, default_from, host_user, host_password):
    """One sender per kind of mail: verification links, sign-in codes, password resets and the
    notices a business backend asks to send (accounts/service_mail.py).

    EMAIL_<KIND>_FROM names the address a kind leaves from; providers such as Alibaba Cloud
    DirectMail bind SMTP credentials to the sender address, so the connection logs in as that
    address (EMAIL_<KIND>_USER overrides) with EMAIL_<KIND>_PASSWORD. Anything unset falls back to
    DEFAULT_FROM_EMAIL, EMAIL_HOST_USER and EMAIL_HOST_PASSWORD.
    """
    senders = {}
    for kind in ("verify", "login_code", "reset", "notice"):
        prefix = "EMAIL_" + kind.upper() + "_"
        from_email = getenv(prefix + "FROM", "").strip()
        address = parseaddr(from_email)[1]
        if from_email and (not address or "@" not in address or "\n" in from_email):
            raise ImproperlyConfigured(prefix + "FROM must be an email address such as 'OurTaiko <no-reply@example.com>'.")
        senders[kind] = {
            "from_email": from_email or default_from,
            "username": getenv(prefix + "USER", "") or (address if from_email else host_user),
            "password": getenv(prefix + "PASSWORD", "") or host_password,
        }
    return senders


EMAIL_SENDERS = email_senders(os.getenv, DEFAULT_FROM_EMAIL, EMAIL_HOST_USER, EMAIL_HOST_PASSWORD)
key_path = Path(os.getenv("OIDC_PRIVATE_KEY_FILE", ".data/oidc-private.pem"))
if not key_path.is_absolute():
    key_path = BASE_DIR / key_path
OAUTH2_PROVIDER = {
    "OIDC_ENABLED": True,
    "OIDC_RSA_PRIVATE_KEY": key_path.read_text() if key_path.exists() else "",
    "OIDC_ISS_ENDPOINT": SSO_BASE_URL,
    "OAUTH2_VALIDATOR_CLASS": "accounts.oidc.AccountValidator",
    "APPLICATION_ADMIN_CLASS": "accounts.admin.UnifiedApplicationAdmin",
    "PKCE_REQUIRED": True,
    "SCOPES": {"openid": _("确认你的账号身份"), "profile": _("读取你的昵称、登录名和偏好语言")},
    "DEFAULT_SCOPES": ["openid"],
    "ACCESS_TOKEN_EXPIRE_SECONDS": 3600,
    "AUTHORIZATION_CODE_EXPIRE_SECONDS": 60,
    "ROTATE_REFRESH_TOKEN": True,
    "REFRESH_TOKEN_EXPIRE_SECONDS": 7 * 86400,
    "ALLOWED_REDIRECT_URI_SCHEMES": ["http", "https"] if DEBUG else ["https"],
    "REQUEST_APPROVAL_PROMPT": "auto",
}
if DEBUG:
    os.environ.setdefault("OAUTHLIB_INSECURE_TRANSPORT", "1")

# Explicitly identify the stock OAuth application for migration dependencies.
OAUTH2_PROVIDER_APPLICATION_MODEL = "oauth2_provider.Application"

# Phase 2: enable only after coordinated acceptance; no unlink capability.
SAKURA_REVERSE_LINK_ENABLED = os.getenv("SAKURA_REVERSE_LINK_ENABLED", "false").lower() == "true"
