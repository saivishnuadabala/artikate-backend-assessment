from django.urls import include, path

from .views import home

urlpatterns = [
    # A landing page that introduces the submission and links to the live parts.
    path("", home, name="home"),
    # Section 1 lives under /api/orders/
    path("api/orders/", include("orders.urls")),
    # django-silk profiling UI. Visit /silk/ after making requests.
    path("silk/", include("silk.urls", namespace="silk")),
]
