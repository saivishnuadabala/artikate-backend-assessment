# Make the Celery app load when Django starts, so shared_task can find it.
from .celery import app as celery_app

__all__ = ("celery_app",)
