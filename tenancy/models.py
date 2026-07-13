from django.db import models

from .managers import TenantManager


class Tenant(models.Model):
    """One client of the SaaS platform."""

    name = models.CharField(max_length=120)
    slug = models.SlugField(unique=True)  # used as the subdomain, e.g. acme.app.com

    def __str__(self):
        return self.slug


class Document(models.Model):
    """
    A tenant-owned row. This stands in for the Order model in the assessment
    scaffold: the interesting part is the pair of managers below, not the fields.

      objects       -> scoped. Reads only ever see the current tenant's rows.
      all_tenants   -> unscoped. The deliberate, greppable escape hatch for
                       admin jobs and cross-tenant reports.
    """

    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="documents")
    title = models.CharField(max_length=200)
    body = models.TextField(blank=True)

    objects = TenantManager()
    all_tenants = models.Manager()

    def __str__(self):
        return self.title
