from django.urls import path

from . import views

urlpatterns = [
    # The endpoint from the incident report.
    path("summary/", views.orders_summary_broken, name="orders-summary"),
    # The corrected version, kept side by side so the two can be compared.
    path("summary-fixed/", views.orders_summary_fixed, name="orders-summary-fixed"),
]
