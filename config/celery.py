"""
Celery application for Section 2.

Run a worker with:
    celery -A config worker --loglevel=info
"""
import os

from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

app = Celery("artikate")

# Read any CELERY_* setting straight from Django settings.
app.config_from_object("django.conf:settings", namespace="CELERY")

# Find tasks.py in every installed app.
app.autodiscover_tasks()
