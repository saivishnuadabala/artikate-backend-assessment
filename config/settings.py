"""
Django settings for the Artikate assessment project.

Kept deliberately small. SQLite is used for the database so the project runs
with no database server to install. Redis is only needed for Section 2
(the email queue). All Redis keys and the Celery broker live on Redis DB 15
with an "artikate:" prefix, so this project never touches data used by
anything else on the machine.
"""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

# A fixed key is fine here: this is an assessment project, not production.
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "assessment-only-not-a-real-secret")

DEBUG = os.environ.get("DJANGO_DEBUG", "1") == "1"

ALLOWED_HOSTS = ["*"]  # open on purpose so subdomain tenant routing is easy to try

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    # sessions, messages and staticfiles are here so the django-silk profiling
    # UI at /silk/ can render. The app itself does not otherwise need them.
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "silk",
    # local apps, one per assessment section
    "orders",      # Section 1
    "emailq",      # Section 2
    "tenancy",     # Section 3
]

MIDDLEWARE = [
    "django.contrib.sessions.middleware.SessionMiddleware",
    "silk.middleware.SilkyMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    # Section 3: bind the current tenant for the whole request, then clear it.
    "tenancy.middleware.TenantMiddleware",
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
            ]
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
    }
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

USE_TZ = True
TIME_ZONE = "UTC"

STATIC_URL = "static/"

# --- Redis / Celery (Section 2) ------------------------------------------------
# DB 15 keeps this isolated from any other Redis user on the machine.
REDIS_URL = os.environ.get("REDIS_URL", "redis://localhost:6379/15")
REDIS_KEY_PREFIX = "artikate:"

CELERY_BROKER_URL = REDIS_URL
CELERY_RESULT_BACKEND = REDIS_URL

# These two settings are the heart of "no job loss on worker crash".
# acks_late: a task is acknowledged only after it finishes, not when it starts.
# reject_on_worker_lost: if the worker dies mid-task, the broker re-queues it.
CELERY_TASK_ACKS_LATE = True
CELERY_TASK_REJECT_ON_WORKER_LOST = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1  # don't hoard messages in a dead worker

# Rate limit the email provider enforces.
EMAIL_RATE_LIMIT = 200          # emails
EMAIL_RATE_WINDOW_SECONDS = 60  # per minute

# django-silk: turn off its own query profiling by default so the test suite
# stays fast. Enable in the shell with SILKY_PYTHON_PROFILER when you want the
# full flame graph in the /silk/ UI.
SILKY_PYTHON_PROFILER = os.environ.get("SILKY_PYTHON_PROFILER", "0") == "1"
