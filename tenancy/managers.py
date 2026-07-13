"""
The manager that makes tenant scoping automatic.

The design decision worth calling out: when no tenant is bound, get_queryset
returns nothing, not everything. So if a developer forgets to set the tenant, or
runs a query in a context that never bound one, the failure mode is "empty
result", never "every tenant's data". A leak has to be an explicit, visible act
(using the `all_tenants` manager), not an accident of a missing filter.
"""

from django.db import models

from .context import get_current_tenant_id


class TenantQuerySet(models.QuerySet):
    def for_tenant(self, tenant_id):
        """Explicit override, handy for admin tools and management commands."""
        return self.filter(tenant_id=tenant_id)


class TenantManager(models.Manager):
    def get_queryset(self):
        qs = TenantQuerySet(self.model, using=self._db)
        tenant_id = get_current_tenant_id()
        if tenant_id is None:
            # Safe default: no tenant in context means no rows.
            return qs.none()
        return qs.filter(tenant_id=tenant_id)
