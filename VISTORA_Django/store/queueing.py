"""First-In-First-Out order processing.

OrderQueue is a small wrapper around collections.deque. The oldest PLACED order is always
processed first: enqueue() adds at the right-hand end, dequeue() removes from the left.
"""
from collections import deque

NEXT_STATUS = {"PLACED": "PROCESSING", "PROCESSING": "SHIPPED", "SHIPPED": "DELIVERED"}


class OrderQueue:
    def __init__(self, items=()):
        self._items = deque(items)

    def enqueue(self, item):
        self._items.append(item)

    def dequeue(self):
        if not self._items:
            raise IndexError("The order queue is empty.")
        return self._items.popleft()

    def peek(self):
        return self._items[0] if self._items else None

    def is_empty(self):
        return not self._items

    def __len__(self):
        return len(self._items)

    def __iter__(self):
        return iter(self._items)

    @classmethod
    def from_database(cls):
        """Load every order still waiting to be processed, oldest first."""
        from .models import Order
        waiting = Order.objects.filter(status="PLACED").select_related("customer").order_by("created_at", "id")
        return cls(waiting)


def process_next_order():
    """Take the oldest waiting order off the queue and mark it PROCESSING.

    The status change is a conditional UPDATE, so if two staff members click at the same time
    an order can never be taken twice. Returns the order, or None if the queue is empty.
    """
    from django.utils import timezone
    from .models import Order

    queue = OrderQueue.from_database()
    while not queue.is_empty():
        order = queue.dequeue()
        changed = Order.objects.filter(pk=order.pk, status="PLACED").update(status="PROCESSING", updated_at=timezone.now())
        if changed:
            order.status = "PROCESSING"
            return order
    return None


def advance_order(order_id):
    """Move one order to its next status (PROCESSING -> SHIPPED -> DELIVERED). Returns the new status or None."""
    from django.utils import timezone
    from .models import Order

    order = Order.objects.filter(pk=order_id).first()
    if not order or order.status not in NEXT_STATUS or order.status == "PLACED":
        return None
    new_status = NEXT_STATUS[order.status]
    changed = Order.objects.filter(pk=order.pk, status=order.status).update(status=new_status, updated_at=timezone.now())
    return new_status if changed else None


def cancel_order(order_id):
    """Cancel a PLACED or PROCESSING order and put its units back into stock. Returns True if cancelled."""
    from django.db import transaction
    from django.db.models import F
    from django.utils import timezone
    from .models import Order, OrderItem, Product

    with transaction.atomic():
        changed = Order.objects.filter(pk=order_id, status__in=["PLACED", "PROCESSING"]).update(status="CANCELLED", updated_at=timezone.now())
        if not changed:
            return False
        for item in OrderItem.objects.filter(order_id=order_id, product__isnull=False):
            Product.objects.filter(pk=item.product_id).update(stock=F("stock") + item.quantity)
    return True
