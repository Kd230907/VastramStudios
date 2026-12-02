from .festivals import get_ist_date
from .services import (
    get_active_festival_greeting,
    get_wishlist_product_ids,
    make_festival_dismiss_key,
    parse_cart_entry,
)


def cart_count(request):
    cart = request.session.get("cart", {})
    count = 0
    if isinstance(cart, dict):
        for key, value in cart.items():
            entry = parse_cart_entry(key, value)
            if entry and entry["quantity"] > 0:
                count += entry["quantity"]

    wishlist_ids = get_wishlist_product_ids(request)

    festival_greeting = None
    festival_dismiss_key = ""
    path = getattr(request, "path", "") or ""
    excluded_prefixes = ("/admin/", "/server/", "/api/", "/login/", "/register/")
    if not any(path.startswith(prefix) for prefix in excluded_prefixes):
        try:
            festival_greeting = get_active_festival_greeting(request)
            if festival_greeting:
                festival_dismiss_key = make_festival_dismiss_key(
                    festival_greeting.slug,
                    get_ist_date(),
                )
        except Exception:
            festival_greeting = None

    return {
        "cart_count": count,
        "wishlist_count": len(wishlist_ids),
        "wishlist_product_ids": wishlist_ids,
        "festival_greeting": festival_greeting,
        "festival_dismiss_key": festival_dismiss_key,
    }
