def cart_context(request):
    cart = request.session.get("cart", {})
    try:
        count = sum(max(0, int(quantity)) for quantity in cart.values())
    except (TypeError, ValueError, AttributeError):
        count = 0
    return {"cart_item_count": count}
