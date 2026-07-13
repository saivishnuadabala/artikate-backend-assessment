"""
Section 1: the slow endpoint and its fix.

Both views answer the same question: "give me a summary of one customer's
orders." The broken one is what shipped in the bad deploy. The fixed one
returns the identical JSON but talks to the database in a completely different
way. See INVESTIGATION.md for the full diagnosis story and the query counts.
"""

from django.db.models import Count, F, Sum
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .models import Order
from .serializers import BrokenOrderSerializer, FixedOrderSerializer


def _customer_id(request):
    return request.GET.get("customer_id")


@api_view(["GET"])
def orders_summary_broken(request):
    """
    GET /api/orders/summary/?customer_id=<id>

    Fast for a customer with a handful of orders, unusable for one with 200+.
    The queryset is plain, so the serializer loads related rows one order at a
    time: roughly 1 + (2 x number_of_orders) queries.
    """
    orders = Order.objects.filter(customer_id=_customer_id(request))
    data = BrokenOrderSerializer(orders, many=True).data
    return Response({"count": len(data), "orders": data})


@api_view(["GET"])
def orders_summary_fixed(request):
    """
    GET /api/orders/summary-fixed/?customer_id=<id>

    Constant number of queries no matter how many orders the customer has.
    Two changes do the work:
      - select_related("customer") joins the customer in the same query.
      - annotate(...) asks the database to count items and sum line totals,
        so we never load individual OrderItem rows into Python.
    """
    orders = (
        Order.objects.filter(customer_id=_customer_id(request))
        .select_related("customer")
        .annotate(
            item_count=Count("items"),
            total_amount=Sum(F("items__quantity") * F("items__unit_price")),
        )
    )
    data = FixedOrderSerializer(orders, many=True).data
    return Response({"count": len(data), "orders": data})
