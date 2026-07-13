"""
Section 1 tests.

The point of these tests is not just "does the endpoint return the right data".
It is to lock in the fix: the broken view's query count grows with the number
of orders, the fixed view's does not. If someone later reintroduces the N+1,
test_fixed_query_count_is_constant fails loudly.
"""

from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.db import connection
from django.urls import reverse
from rest_framework.test import APIRequestFactory

from . import views
from .models import Customer, Order, OrderItem


def make_orders(customer, n_orders, n_items=3):
    orders = Order.objects.bulk_create(
        [Order(customer=customer, status="paid") for _ in range(n_orders)]
    )
    items = []
    for order in orders:
        for i in range(n_items):
            items.append(
                OrderItem(
                    order=order, name=f"Item {i}",
                    quantity=i + 1, unit_price=100 * (i + 1),
                )
            )
    OrderItem.objects.bulk_create(items)
    return orders


class OrderSummaryTests(TestCase):
    def setUp(self):
        self.customer = Customer.objects.create(name="Buyer", email="b@example.com")

    def _count_view_queries(self, view, customer_id):
        # Call the view directly through a request factory. This deliberately
        # skips middleware, so the profiler's own bookkeeping queries are not
        # mixed into the count. What is left is exactly the ORM work the view
        # does, which is what we want to measure.
        factory = APIRequestFactory()
        request = factory.get("/api/orders/summary/", {"customer_id": customer_id})
        with CaptureQueriesContext(connection) as ctx:
            response = view(request)
            response.render()  # force the serializer to actually run
        return response, len(ctx.captured_queries)

    def test_both_views_return_the_same_data(self):
        make_orders(self.customer, n_orders=5)
        broken = self.client.get(
            reverse("orders-summary"), {"customer_id": self.customer.id}
        ).json()
        fixed = self.client.get(
            reverse("orders-summary-fixed"), {"customer_id": self.customer.id}
        ).json()
        self.assertEqual(broken, fixed)

    def test_total_amount_is_correct(self):
        # 3 items: qty*price = 1*100 + 2*200 + 3*300 = 1400 per order.
        make_orders(self.customer, n_orders=1, n_items=3)
        fixed = self.client.get(
            reverse("orders-summary-fixed"), {"customer_id": self.customer.id}
        ).json()
        self.assertEqual(fixed["orders"][0]["total_amount"], 1400)
        self.assertEqual(fixed["orders"][0]["item_count"], 3)

    def test_broken_query_count_grows_with_orders(self):
        # The signature of an N+1: doubling the data roughly doubles the queries.
        make_orders(self.customer, n_orders=10)
        _, q_small = self._count_view_queries(
            views.orders_summary_broken, self.customer.id
        )

        other = Customer.objects.create(name="Buyer2", email="b2@example.com")
        make_orders(other, n_orders=20)
        _, q_big = self._count_view_queries(views.orders_summary_broken, other.id)

        self.assertGreater(q_big, q_small)
        # 20 orders should cost noticeably more than 10 (about 2x here).
        self.assertGreaterEqual(q_big, q_small + 15)

    def test_fixed_query_count_is_constant(self):
        # Same query count for 10 orders and 50 orders. That is the whole fix:
        # the fixed view runs a single query regardless of how many orders exist.
        make_orders(self.customer, n_orders=10)
        _, q_small = self._count_view_queries(
            views.orders_summary_fixed, self.customer.id
        )

        other = Customer.objects.create(name="Buyer2", email="b2@example.com")
        make_orders(other, n_orders=50)
        _, q_big = self._count_view_queries(views.orders_summary_fixed, other.id)

        # The whole fix in one line: 10 orders and 50 orders cost the same.
        self.assertEqual(q_small, q_big)
        # And that cost is a small constant (a single annotated query), not O(n).
        self.assertLessEqual(q_small, 2)

    def test_fixed_uses_far_fewer_queries_than_broken(self):
        # Same data, both views. This is the before/after the incident produced.
        make_orders(self.customer, n_orders=30)
        _, broken = self._count_view_queries(
            views.orders_summary_broken, self.customer.id
        )
        _, fixed = self._count_view_queries(
            views.orders_summary_fixed, self.customer.id
        )
        self.assertGreater(broken, 30)   # roughly 1 + 2 per order
        self.assertLessEqual(fixed, 2)   # constant
        self.assertLess(fixed, broken)
