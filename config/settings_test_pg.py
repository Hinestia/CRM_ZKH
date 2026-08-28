"""Настройки для прогона тестов против PostgreSQL.

Основной набор гоняется на SQLite (быстро), но constraints, частичные
уникальные индексы и типы полей на боевой СУБД ведут себя иначе,
поэтому перед выпуском набор прогоняется и здесь:

    python manage.py test tests --settings=config.settings_test_pg
"""
import os

from .settings import *  # noqa: F401,F403

DEBUG = False

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.getenv("POSTGRES_DB", "crm_zkh"),
        "USER": os.getenv("POSTGRES_USER", "crm_zkh"),
        "PASSWORD": os.getenv("POSTGRES_PASSWORD", ""),
        "HOST": os.getenv("POSTGRES_HOST", "localhost"),
        "PORT": os.getenv("POSTGRES_PORT", "5432"),
    }
}

PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}

CELERY_TASK_ALWAYS_EAGER = True
CELERY_TASK_EAGER_PROPAGATES = True
