"""
A single landing page at /.

Its only job is to be a friendly front door for the submission: explain what each
section is and link straight to the parts that are live in the browser. It picks a
real customer id to build the Section 1 links, or tells you to seed one if the
database is empty.
"""

from django.shortcuts import render

from orders.models import Customer


def home(request):
    customer = Customer.objects.order_by("id").first()
    context = {
        "customer_id": customer.id if customer else None,
        "order_count": customer.orders.count() if customer else 0,
    }
    return render(request, "index.html", context)
