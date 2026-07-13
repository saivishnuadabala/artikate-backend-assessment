from django.db import models


class Customer(models.Model):
    name = models.CharField(max_length=120)
    email = models.EmailField()

    def __str__(self):
        return self.name


class Order(models.Model):
    customer = models.ForeignKey(
        Customer, on_delete=models.CASCADE, related_name="orders"
    )
    status = models.CharField(max_length=20, default="paid")
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Order #{self.pk}"


class OrderItem(models.Model):
    order = models.ForeignKey(
        Order, on_delete=models.CASCADE, related_name="items"
    )
    name = models.CharField(max_length=120)
    quantity = models.PositiveIntegerField(default=1)
    # Stored in paise/cents as an integer to avoid float rounding.
    unit_price = models.PositiveIntegerField(default=0)

    def line_total(self):
        return self.quantity * self.unit_price
