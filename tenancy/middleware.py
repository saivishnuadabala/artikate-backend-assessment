"""
Binds the current tenant at the start of each request and clears it at the end.

Resolution order (first match wins):
  1. A signed JWT in the Authorization header, using its "tenant" claim.
  2. An X-Tenant-Slug header. Handy for local testing and server-to-server calls.
  3. The subdomain of the Host header, e.g. acme.example.com -> "acme".

The clear step runs in a finally block. That matters because the process (or in
async, the thread) is reused for the next request. If we did not reset the
context, request two could inherit request one's tenant. Resetting with the
token from set_current_tenant_id restores whatever was there before, which is
the correct behaviour even if requests nest.
"""

import jwt
from django.conf import settings

from .context import reset_current_tenant, set_current_tenant_id
from .models import Tenant


class TenantMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        tenant = self._resolve_tenant(request)
        token = set_current_tenant_id(tenant.id if tenant else None)
        request.tenant = tenant
        try:
            return self.get_response(request)
        finally:
            reset_current_tenant(token)

    # --- resolution helpers ---------------------------------------------------

    def _resolve_tenant(self, request):
        slug = (
            self._slug_from_jwt(request)
            or request.headers.get("X-Tenant-Slug")
            or self._slug_from_subdomain(request)
        )
        if not slug:
            return None
        return Tenant.objects.filter(slug=slug).first()

    def _slug_from_jwt(self, request):
        auth = request.headers.get("Authorization", "")
        if not auth.startswith("Bearer "):
            return None
        token = auth[len("Bearer "):]
        try:
            claims = jwt.decode(token, settings.SECRET_KEY, algorithms=["HS256"])
        except jwt.PyJWTError:
            # A bad or unsigned token resolves to no tenant, which means no data.
            return None
        return claims.get("tenant")

    def _slug_from_subdomain(self, request):
        host = request.get_host().split(":")[0]  # drop any port
        parts = host.split(".")
        # Only treat it as a subdomain when there is something in front of the
        # base domain, e.g. acme.example.com. Plain "example.com" or "localhost"
        # has no tenant subdomain.
        if len(parts) >= 3:
            return parts[0]
        return None
