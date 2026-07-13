from django.urls import include, path

urlpatterns = [
    # Section 1 lives under /api/orders/
    path("api/orders/", include("orders.urls")),
    # django-silk profiling UI. Visit /silk/ after making requests.
    path("silk/", include("silk.urls", namespace="silk")),
]
