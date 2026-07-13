from rest_framework import serializers

from .models import Order


class BrokenOrderSerializer(serializers.ModelSerializer):
    """
    The serializer as it looked after the bad deploy.

    Every field here reaches back into a related table while rendering a single
    order. When the view hands it a plain Order queryset, Django has not loaded
    those related rows yet, so each field triggers its own SQL query, once per
    order. That is the N+1 pattern.
    """

    customer_name = serializers.CharField(source="customer.name")  # 1 query per order
    item_count = serializers.SerializerMethodField()
    total_amount = serializers.SerializerMethodField()

    class Meta:
        model = Order
        fields = ["id", "status", "customer_name", "item_count", "total_amount"]

    def get_item_count(self, obj):
        # obj.items.all() hits the database again for every order.
        return len(obj.items.all())

    def get_total_amount(self, obj):
        # Same related access, so the items are fetched a second time per order.
        return sum(item.line_total() for item in obj.items.all())


class FixedOrderSerializer(serializers.ModelSerializer):
    """
    The serializer after the fix.

    It reads values the view already computed in the database (annotations) and
    a customer name that was pulled in with select_related. Nothing here touches
    a related table on its own, so the number of queries no longer grows with
    the number of orders.
    """

    customer_name = serializers.CharField(source="customer.name")
    item_count = serializers.IntegerField()      # comes from an annotation
    total_amount = serializers.IntegerField()     # comes from an annotation

    class Meta:
        model = Order
        fields = ["id", "status", "customer_name", "item_count", "total_amount"]
