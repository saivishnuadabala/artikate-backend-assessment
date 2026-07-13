"""
Section 3 tests.

Most of these prove a negative: that tenant A genuinely cannot reach tenant B's
rows, and that the ordinary .objects.all() call does not quietly return the whole
table. Proving isolation "works" is easy; proving it cannot be bypassed is the
part that matters.
"""

import jwt
from django.conf import settings
from django.test import TestCase

from .context import set_current_tenant_id, reset_current_tenant, clear_current_tenant
from .models import Document, Tenant


class TenantScopingTests(TestCase):
    def setUp(self):
        self.a = Tenant.objects.create(name="Tenant A", slug="acme")
        self.b = Tenant.objects.create(name="Tenant B", slug="globex")
        # Create rows with the unscoped manager so setup itself is not scoped.
        self.a_doc = Document.all_tenants.create(tenant=self.a, title="A secret")
        self.b_doc = Document.all_tenants.create(tenant=self.b, title="B secret")
        clear_current_tenant()

    def tearDown(self):
        clear_current_tenant()

    def test_no_tenant_bound_returns_nothing(self):
        # The safe default: forget to bind a tenant and you see zero rows,
        # never the whole table.
        self.assertEqual(Document.objects.count(), 0)

    def test_scoped_to_current_tenant(self):
        token = set_current_tenant_id(self.a.id)
        try:
            self.assertEqual(list(Document.objects.all()), [self.a_doc])
        finally:
            reset_current_tenant(token)

    def test_tenant_a_cannot_read_tenant_b_by_id(self):
        token = set_current_tenant_id(self.a.id)
        try:
            # B's document exists, but not for a caller bound to A.
            with self.assertRaises(Document.DoesNotExist):
                Document.objects.get(pk=self.b_doc.pk)
        finally:
            reset_current_tenant(token)

    def test_objects_all_does_not_bypass_scoping(self):
        token = set_current_tenant_id(self.b.id)
        try:
            titles = set(Document.objects.values_list("title", flat=True))
            self.assertEqual(titles, {"B secret"})
            self.assertNotIn("A secret", titles)
        finally:
            reset_current_tenant(token)

    def test_filter_cannot_reach_across_tenants(self):
        # Even an explicit filter for B's title returns nothing while bound to A,
        # because the tenant filter is applied first, at the manager level.
        token = set_current_tenant_id(self.a.id)
        try:
            self.assertFalse(Document.objects.filter(title="B secret").exists())
        finally:
            reset_current_tenant(token)

    def test_all_tenants_manager_is_the_only_way_out(self):
        # The escape hatch works and is explicit, so it is easy to grep for.
        self.assertEqual(Document.all_tenants.count(), 2)


class TenantMiddlewareTests(TestCase):
    def setUp(self):
        self.a = Tenant.objects.create(name="Tenant A", slug="acme")
        self.b = Tenant.objects.create(name="Tenant B", slug="globex")
        Document.all_tenants.create(tenant=self.a, title="A secret")
        Document.all_tenants.create(tenant=self.b, title="B secret")

    def test_header_binds_tenant_for_the_request(self):
        # Reach the profiling UI's request path is overkill; hit any view. We use
        # silk's request-logging by calling a simple known URL through the client.
        # Here we assert the middleware set request.tenant by inspecting scoping
        # inside a tiny view-free check: the client processes middleware, so a
        # 404 still runs TenantMiddleware and binds the tenant during the request.
        response = self.client.get("/does-not-exist/", HTTP_X_TENANT_SLUG="acme")
        # request.tenant is attached by the middleware before routing.
        self.assertEqual(response.wsgi_request.tenant, self.a)

    def test_context_is_cleared_between_requests(self):
        # First request binds A, second binds nothing. If the context leaked,
        # the second request would still be bound to A.
        r1 = self.client.get("/x/", HTTP_X_TENANT_SLUG="acme")
        self.assertEqual(r1.wsgi_request.tenant, self.a)
        r2 = self.client.get("/x/")
        self.assertIsNone(r2.wsgi_request.tenant)

    def test_jwt_claim_resolves_tenant(self):
        token = jwt.encode({"tenant": "globex"}, settings.SECRET_KEY, algorithm="HS256")
        response = self.client.get("/x/", HTTP_AUTHORIZATION=f"Bearer {token}")
        self.assertEqual(response.wsgi_request.tenant, self.b)

    def test_bad_jwt_binds_no_tenant(self):
        response = self.client.get("/x/", HTTP_AUTHORIZATION="Bearer not-a-real-token")
        self.assertIsNone(response.wsgi_request.tenant)
