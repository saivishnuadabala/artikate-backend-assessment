"""
Create one customer with a lot of orders, so the slow endpoint can be felt by
hand and profiled in the silk UI.

    python manage.py seed_orders --orders 250 --items 3
"""

from django.core.management.base import BaseCommand

from orders.models import Customer, Order, OrderItem


class Command(BaseCommand):
    help = "Seed a customer with many orders for Section 1 profiling."

    def add_arguments(self, parser):
        parser.add_argument("--orders", type=int, default=250)
        parser.add_argument("--items", type=int, default=3)

    def handle(self, *args, **options):
        n_orders = options["orders"]
        n_items = options["items"]

        customer = Customer.objects.create(
            name="Heavy Buyer", email="heavy@example.com"
        )

        orders = Order.objects.bulk_create(
            [Order(customer=customer, status="paid") for _ in range(n_orders)]
        )

        items = []
        for order in orders:
            for i in range(n_items):
                items.append(
                    OrderItem(
                        order=order,
                        name=f"Item {i}",
                        quantity=i + 1,
                        unit_price=100 * (i + 1),
                    )
                )
        OrderItem.objects.bulk_create(items)

        self.stdout.write(
            self.style.SUCCESS(
                f"Created customer id={customer.id} with {n_orders} orders "
                f"and {n_orders * n_items} items.\n"
                f"Try:  /api/orders/summary/?customer_id={customer.id}\n"
                f"vs:   /api/orders/summary-fixed/?customer_id={customer.id}"
            )
        )
