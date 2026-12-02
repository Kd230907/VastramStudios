import hashlib
import re
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone

from .festivals import get_ist_date
from .models import (
    Category,
    CustomerAddress,
    CustomerProfile,
    FestivalGreeting,
    Order,
    OrderItem,
    Product,
    ReturnRequest,
    WishlistItem,
)

WOMEN_CATEGORY_SLUGS = [
    "western-casual-wear",
    "traditional",
    "sportswear-activewear",
    "lingerie-sleepwear",
    "beauty-personal-care",
    "jewellery-accessories",
]


def make_cart_key(product_id, size="", color=""):
    """Build a URL-safe deterministic session key for a product variant."""
    clean_size = (size or "").strip()
    clean_color = (color or "").strip()
    if not clean_size and not clean_color:
        return str(product_id)
    digest = hashlib.sha1(f"{clean_size}|{clean_color}".encode("utf-8")).hexdigest()[:8]
    return f"{product_id}-{digest}"


def parse_cart_entry(key, raw_value):
    """Normalize legacy int cart values and dict variant entries."""
    if isinstance(raw_value, dict):
        try:
            product_id = int(raw_value.get("product_id"))
            quantity = int(raw_value.get("quantity", 0))
        except (TypeError, ValueError):
            return None
        return {
            "product_id": product_id,
            "quantity": quantity,
            "size": str(raw_value.get("size", "")).strip(),
            "color": str(raw_value.get("color", "")).strip(),
        }

    try:
        product_id = int(str(key).split("-")[0])
        quantity = int(raw_value)
    except (TypeError, ValueError):
        return None
    return {
        "product_id": product_id,
        "quantity": quantity,
        "size": "",
        "color": "",
    }


def get_cart_items_and_totals(request, women_only=False):
    """Resolve session cart into validated product items, subtotal, and count via single batch lookup."""
    cart_data = request.session.get("cart", {})
    if not isinstance(cart_data, dict):
        cart_data = {}

    cart_items = []
    cart_total = Decimal("0.00")
    cart_count = 0
    cleaned_cart = {}

    # 1. Parse all valid entries and collect product IDs
    parsed_entries = []
    product_ids = set()
    for key, raw_value in list(cart_data.items()):
        entry = parse_cart_entry(key, raw_value)
        if entry and entry["quantity"] >= 1:
            parsed_entries.append((key, entry))
            product_ids.add(entry["product_id"])

    if not product_ids:
        if cart_data:
            request.session["cart"] = {}
            request.session.modified = True
        return [], Decimal("0.00"), 0

    # 2. Batch fetch all needed products in ONE single database query (eliminating N+1 query loop)
    qs = Product.objects.select_related("category")
    if women_only:
        qs = qs.filter(category__slug__in=WOMEN_CATEGORY_SLUGS)
    products_by_id = qs.in_bulk(product_ids)

    # 3. Assemble validated line items
    for key, entry in parsed_entries:
        product = products_by_id.get(entry["product_id"])
        if not product or product.stock <= 0:
            continue

        quantity = min(entry["quantity"], product.stock)
        price = (
            product.discount_price
            if product.discount_price is not None
            else product.price
        )
        item_total = price * quantity

        cleaned_cart[key] = {
            "product_id": product.id,
            "quantity": quantity,
            "size": entry["size"],
            "color": entry["color"],
        }
        cart_items.append({
            "key": key,
            "product": product,
            "quantity": quantity,
            "size": entry["size"],
            "color": entry["color"],
            "price": price,
            "item_total": item_total,
            "total": item_total,
        })
        cart_total += item_total
        cart_count += quantity

    if cleaned_cart != cart_data:
        request.session["cart"] = cleaned_cart
        request.session.modified = True

    return cart_items, cart_total, cart_count


def add_item_to_cart(request, product, quantity=1, size="", color=""):
    """Add or increment a product variant in the session cart, enforcing stock ceiling."""
    cart = request.session.get("cart", {})
    if not isinstance(cart, dict):
        cart = {}

    clean_size = (size or "").strip()
    clean_color = (color or "").strip()
    key = make_cart_key(product.id, clean_size, clean_color)

    existing = parse_cart_entry(key, cart.get(key))
    current_qty = existing["quantity"] if existing else 0
    new_qty = min(max(1, quantity) + max(0, current_qty), product.stock)

    cart[key] = {
        "product_id": product.id,
        "quantity": new_qty,
        "size": clean_size,
        "color": clean_color,
    }
    request.session["cart"] = cart
    request.session.modified = True
    return key, new_qty


def update_cart_item(request, item_key, action="", explicit_quantity=None):
    """Update a session cart line item via increment/decrement action or explicit qty with strict stock limit enforcement."""
    cart = request.session.get("cart", {})
    entry = parse_cart_entry(item_key, cart.get(item_key))
    if not entry:
        return False, "Item not found in your shopping bag."

    product = Product.objects.filter(id=entry["product_id"]).first()
    if not product or product.stock <= 0:
        cart.pop(item_key, None)
        request.session["cart"] = cart
        request.session.modified = True
        return False, "This product is currently unavailable."

    if action == "increase":
        if entry["quantity"] >= product.stock:
            return False, f"Maximum available quantity ({product.stock}) reached for {product.name}."
        new_qty = entry["quantity"] + 1
    elif action == "decrease":
        new_qty = entry["quantity"] - 1
    elif explicit_quantity is not None:
        if explicit_quantity > product.stock:
            cart[item_key] = {
                "product_id": product.id,
                "quantity": product.stock,
                "size": entry["size"],
                "color": entry["color"],
            }
            request.session["cart"] = cart
            request.session.modified = True
            return False, f"Only {product.stock} pieces are available in stock."
        new_qty = explicit_quantity
    else:
        new_qty = entry["quantity"]

    if new_qty <= 0:
        cart.pop(item_key, None)
    else:
        cart[item_key] = {
            "product_id": product.id,
            "quantity": min(new_qty, product.stock),
            "size": entry["size"],
            "color": entry["color"],
        }

    request.session["cart"] = cart
    request.session.modified = True
    return True, ""


def remove_cart_item(request, item_key):
    """Remove a line item from the session cart."""
    cart = request.session.get("cart", {})
    if item_key in cart:
        cart.pop(item_key, None)
        request.session["cart"] = cart
        request.session.modified = True
        return True
    return False


def get_wishlist_product_ids(request):
    """Return a list of wishlisted product IDs for the current user or guest session."""
    if request.user.is_authenticated:
        return list(
            WishlistItem.objects.filter(user=request.user).values_list("product_id", flat=True)
        )
    session_ids = request.session.get("wishlist", [])
    return [int(pid) for pid in session_ids if str(pid).isdigit()]


def sync_session_wishlist_to_user(request, user):
    """Merge guest session wishlist items into WishlistItem upon login."""
    session_ids = request.session.pop("wishlist", [])
    if not session_ids:
        return
    valid_products = Product.objects.filter(id__in=[int(p) for p in session_ids if str(p).isdigit()])
    for product in valid_products:
        WishlistItem.objects.get_or_create(user=user, product=product)
    request.session.modified = True


def toggle_wishlist_item(request, product):
    """Toggle a product in DB wishlist (authenticated) or session wishlist (guest)."""
    if request.user.is_authenticated:
        item = WishlistItem.objects.filter(user=request.user, product=product).first()
        if item:
            item.delete()
            wishlisted = False
        else:
            WishlistItem.objects.create(user=request.user, product=product)
            wishlisted = True
        count = WishlistItem.objects.filter(user=request.user).count()
        return wishlisted, count

    wishlist = [int(pid) for pid in request.session.get("wishlist", []) if str(pid).isdigit()]
    if product.id in wishlist:
        wishlist.remove(product.id)
        wishlisted = False
    else:
        wishlist.append(product.id)
        wishlisted = True
    request.session["wishlist"] = wishlist
    request.session.modified = True
    return wishlisted, len(wishlist)


def user_can_access_order(request, order):
    """Verify whether the current requester owns or placed the order (or is staff)."""
    if request.user.is_authenticated:
        if request.user.is_staff or order.user_id == request.user.id:
            return True
    recent_orders = request.session.get("recent_orders", [])
    return order.id in recent_orders


def create_order_atomic(
    *,
    user,
    cart_items,
    full_name,
    email,
    phone,
    address,
    city,
    state,
    postal_code,
    notes="",
    payment_method="COD",
    save_address=False,
):
    """Create an Order and OrderItems atomically while validating and decrementing stock."""
    if payment_method not in dict(Order.PAYMENT_METHOD_CHOICES):
        payment_method = "COD"

    # Simulated instant confirmation for digital methods; COD stays pending until delivery
    payment_status = "paid" if payment_method in ("UPI", "CARD") else "pending"

    with transaction.atomic():
        product_ids = sorted({item["product"].id for item in cart_items})
        locked_products = {
            p.id: p
            for p in Product.objects.select_for_update().filter(id__in=product_ids)
        }

        # Sum total quantity requested per product across variants
        requested_by_product = {}
        for item in cart_items:
            pid = item["product"].id
            requested_by_product[pid] = requested_by_product.get(pid, 0) + item["quantity"]

        for pid, total_qty in requested_by_product.items():
            product = locked_products.get(pid)
            if not product or product.stock < total_qty:
                name = product.name if product else "requested item"
                raise ValueError(f"Not enough stock for {name}.")

        verified_total = Decimal("0.00")
        order_lines = []
        for item in cart_items:
            product = locked_products[item["product"].id]
            price = (
                product.discount_price
                if product.discount_price is not None
                else product.price
            )
            quantity = item["quantity"]
            verified_total += price * quantity
            order_lines.append({
                "product": product,
                "quantity": quantity,
                "price": price,
                "size": item.get("size", ""),
                "color": item.get("color", ""),
            })

        order = Order.objects.create(
            user=user if (user and user.is_authenticated) else None,
            full_name=full_name,
            email=email,
            phone=phone,
            address=address,
            city=city,
            state=state,
            postal_code=postal_code,
            notes=notes,
            payment_method=payment_method,
            payment_status=payment_status,
            subtotal=verified_total,
            shipping_charge=Decimal("0.00"),
            total_amount=verified_total,
            status="pending",
        )

        for line in order_lines:
            product = line["product"]
            OrderItem.objects.create(
                order=order,
                product=product,
                product_name=product.name,
                size=line["size"],
                color=line["color"],
                price=line["price"],
                quantity=line["quantity"],
            )
            product.stock -= line["quantity"]
            product.save(update_fields=["stock"])

        if user and user.is_authenticated:
            profile, _ = CustomerProfile.objects.get_or_create(user=user)
            profile.phone = phone
            profile.save(update_fields=["phone"])

            if save_address:
                CustomerAddress.objects.create(
                    user=user,
                    full_name=full_name,
                    phone=phone,
                    address_line1=address,
                    city=city,
                    state=state,
                    postal_code=postal_code,
                    country="India",
                )

    return order


def _restock_order_items(order):
    """Restore stock for every active product line on an order."""
    items = list(order.items.select_related("product"))
    product_ids = sorted({item.product_id for item in items if item.product_id})
    locked = {
        p.id: p
        for p in Product.objects.select_for_update().filter(id__in=product_ids)
    }
    for item in items:
        product = locked.get(item.product_id)
        if product:
            product.stock += item.quantity
            product.save(update_fields=["stock"])


def cancel_order_atomic(order, reason=""):
    """Cancel a pending/confirmed order and restore product stock atomically."""
    with transaction.atomic():
        locked_order = Order.objects.select_for_update().get(pk=order.pk)
        if not locked_order.can_cancel:
            raise ValueError(
                f"Order #{locked_order.id} cannot be cancelled once it is {locked_order.get_status_display().lower()}."
            )

        _restock_order_items(locked_order)
        locked_order.status = "cancelled"
        locked_order.cancel_reason = (reason or "").strip()[:255]
        locked_order.cancelled_at = timezone.now()
        if locked_order.payment_status == "paid":
            locked_order.payment_status = "refunded"
        locked_order.save(
            update_fields=["status", "cancel_reason", "cancelled_at", "payment_status", "updated_at"]
        )
    return locked_order


def update_order_status_atomic(order, new_status, payment_status=None):
    """Server-side order status transition with stock restoration on cancellation."""
    valid_statuses = dict(Order.STATUS_CHOICES)
    if new_status not in valid_statuses:
        raise ValueError("Invalid order status.")

    with transaction.atomic():
        locked_order = Order.objects.select_for_update().get(pk=order.pk)
        old_status = locked_order.status

        if new_status == "cancelled" and old_status != "cancelled":
            _restock_order_items(locked_order)
            if not locked_order.cancelled_at:
                locked_order.cancelled_at = timezone.now()
            if locked_order.payment_status == "paid" and payment_status is None:
                locked_order.payment_status = "refunded"

        if new_status == "delivered" and not locked_order.delivered_at:
            locked_order.delivered_at = timezone.now()

        locked_order.status = new_status
        if payment_status in dict(Order.PAYMENT_STATUS_CHOICES):
            locked_order.payment_status = payment_status

        locked_order.save()
    return locked_order


def get_returnable_quantity(order_item):
    """Compute remaining quantity on an OrderItem eligible for return/exchange."""
    used = (
        order_item.return_requests
        .exclude(status="rejected")
        .aggregate(total=Sum("quantity"))["total"]
        or 0
    )
    return max(0, order_item.quantity - used)


def create_return_request_atomic(
    *,
    order,
    order_item,
    user,
    request_type,
    reason,
    quantity,
    details="",
    exchange_size="",
    exchange_color="",
):
    """Validate eligibility and create a ReturnRequest atomically."""
    if not order.can_return:
        raise ValueError("Returns or exchanges can only be requested for delivered orders.")

    if order_item.order_id != order.id:
        raise ValueError("Selected item does not belong to this order.")

    if request_type not in dict(ReturnRequest.TYPE_CHOICES):
        raise ValueError("Invalid request type.")

    if reason not in dict(ReturnRequest.REASON_CHOICES):
        reason = "other"

    with transaction.atomic():
        locked_item = OrderItem.objects.select_for_update().get(pk=order_item.pk)
        available = get_returnable_quantity(locked_item)
        if quantity < 1 or quantity > available:
            raise ValueError(
                f"You can only request a return/exchange for up to {available} unit(s) of {locked_item.product_name}."
            )

        refund_amount = (
            locked_item.price * quantity
            if request_type == "return"
            else Decimal("0.00")
        )

        return_req = ReturnRequest.objects.create(
            order=order,
            order_item=locked_item,
            user=user if (user and user.is_authenticated) else order.user,
            request_type=request_type,
            reason=reason,
            quantity=quantity,
            details=details.strip(),
            exchange_size=exchange_size.strip() if request_type == "exchange" else "",
            exchange_color=exchange_color.strip() if request_type == "exchange" else "",
            refund_amount=refund_amount,
            status="requested",
        )
    return return_req


def process_return_status_atomic(return_req, new_status, admin_note="", restock=False):
    """Server-side return/exchange processing with optional one-time inventory restock."""
    if new_status not in dict(ReturnRequest.STATUS_CHOICES):
        raise ValueError("Invalid return status.")

    with transaction.atomic():
        locked_req = ReturnRequest.objects.select_for_update().get(pk=return_req.pk)

        locked_req.status = new_status
        if admin_note is not None:
            locked_req.admin_note = admin_note.strip()

        if restock and not locked_req.restocked and locked_req.order_item and locked_req.order_item.product:
            product = Product.objects.select_for_update().get(pk=locked_req.order_item.product_id)
            product.stock += locked_req.quantity
            product.save(update_fields=["stock"])
            locked_req.restocked = True

        if new_status == "refunded" and locked_req.order.payment_status == "paid":
            locked_req.order.payment_status = "refunded"
            locked_req.order.save(update_fields=["payment_status", "updated_at"])

        locked_req.save()
    return locked_req


# =========================================================
# AI FASHION RECOMMENDATION & VOICE SEARCH SERVICES
# =========================================================

CATEGORY_COMPLEMENTS = {
    "traditional": ["jewellery-accessories", "beauty-personal-care"],
    "sarees": ["jewellery-accessories", "beauty-personal-care"],
    "jewellery-accessories": ["traditional", "western-casual-wear"],
    "beauty-personal-care": ["jewellery-accessories", "traditional", "lingerie-sleepwear"],
    "western-casual-wear": ["jewellery-accessories", "lingerie-sleepwear"],
    "sportswear-activewear": ["beauty-personal-care", "jewellery-accessories"],
    "lingerie-sleepwear": ["beauty-personal-care", "western-casual-wear"],
}

VOICE_CATEGORY_KEYWORDS = {
    "traditional": [
        "traditional", "ethnic", "saree", "sarees", "sari", "saris", "zari", "silk", "banarasi",
        "kanjivaram", "choli", "cholis", "lehenga", "lehengas", "kurta", "kurtas", "kurti", "kurtis",
        "anarkali", "suit", "suits", "dupatta", "dupattas", "wedding"
    ],
    "jewellery-accessories": [
        "jewellery", "jewelry", "jewel", "necklace", "necklaces", "choker", "chokers",
        "earring", "earrings", "jhumka", "jhumkas", "polki", "kundan", "pearl", "pearls",
        "clutch", "clutches", "potli", "potlis", "bag", "bags", "bracelet", "bracelets",
        "bangle", "bangles", "accessory", "accessories"
    ],
    "beauty-personal-care": [
        "beauty", "personal care", "skincare", "skin", "oil", "oils", "serum", "serums",
        "facial", "mist", "mists", "toner", "toners", "kumkumadi", "glow", "cream", "creams",
        "rose", "lotion", "lotions", "radiance"
    ],
    "western-casual-wear": [
        "western", "casual", "dress", "dresses", "blazer", "blazers", "trouser", "trousers",
        "wrap", "satin", "linen", "top", "tops", "shirt", "shirts", "pant", "pants", "midi",
        "skirt", "skirts", "formal", "office"
    ],
    "sportswear-activewear": [
        "sportswear", "activewear", "active", "gym", "workout", "leggings", "tights",
        "crop top", "sports bra", "bra", "training", "yoga", "athletic", "fitness"
    ],
    "lingerie-sleepwear": [
        "lingerie", "sleepwear", "nightwear", "robe", "robes", "camisole", "silk set",
        "lounge", "loungewear", "modal", "chemise", "pajama", "pajamas", "pyjama"
    ],
}

KNOWN_COLORS = [
    "red", "gold", "golden", "black", "blue", "green", "pink", "white",
    "emerald", "maroon", "beige", "olive", "champagne", "rose", "sage",
    "slate", "grey", "silver", "crimson", "yellow", "purple", "navy"
]

KNOWN_SIZES = ["xs", "s", "m", "l", "xl", "xxl", "free size", "standard"]


def parse_ai_fashion_query(raw_text):
    """
    Parses natural language requests into structured commerce attributes:
    occasion, category, color, size, budget (min/max price), and style preferences.
    """
    text = (raw_text or "").strip()
    if not text:
        return {
            "raw_query": "",
            "clean_query": "",
            "detected_category": None,
            "detected_color": None,
            "detected_size": None,
            "detected_occasion": None,
            "min_price": None,
            "max_price": None,
            "sort": None,
            "intent_summary": "",
            "is_ai_parsed": False,
        }

    lower = text.lower()

    # 1. Clean conversational filler prefixes
    clean = lower
    fillers = [
        "please suggest me", "can you suggest me", "suggest a", "suggest me",
        "suggest an", "suggest", "show me", "can you show me", "search for",
        "find me", "looking for", "i want a", "i want to see", "i want",
        "can you find", "recommend a", "recommend an", "recommend me", "recommend"
    ]
    for prefix in fillers:
        if clean.startswith(prefix):
            clean = clean[len(prefix):].strip()
            break

    # 2. Extract Price / Budget (supporting comma formatting e.g. 3,000)
    min_price = None
    max_price = None

    between_match = re.search(r"between\s*(?:rs\.?|inr|₹)?\s*([\d,]+)\s*(?:and|to|-)\s*(?:rs\.?|inr|₹)?\s*([\d,]+)", clean)
    if between_match:
        try:
            min_price = Decimal(between_match.group(1).replace(",", ""))
            max_price = Decimal(between_match.group(2).replace(",", ""))
            clean = clean[:between_match.start()] + " " + clean[between_match.end():]
        except (InvalidOperation, ValueError):
            pass

    if max_price is None:
        under_match = re.search(r"(?:under|below|less than|within|upto|budget of)\s*(?:rs\.?|inr|₹)?\s*([\d,]+)", clean)
        if under_match:
            try:
                max_price = Decimal(under_match.group(1).replace(",", ""))
                clean = clean[:under_match.start()] + " " + clean[under_match.end():]
            except (InvalidOperation, ValueError):
                pass

    if min_price is None:
        above_match = re.search(r"(?:above|over|more than|from)\s*(?:rs\.?|inr|₹)?\s*([\d,]+)", clean)
        if above_match:
            try:
                min_price = Decimal(above_match.group(1).replace(",", ""))
                clean = clean[:above_match.start()] + " " + clean[above_match.end():]
            except (InvalidOperation, ValueError):
                pass

    # 3. Detect Occasion
    detected_occasion = None
    if any(w in lower for w in ["wedding", "shaadi", "sangeet", "reception", "bridal", "marriage"]):
        detected_occasion = "Wedding & Celebrations"
    elif any(w in lower for w in ["festive", "diwali", "eid", "puja", "pooja", "navratri"]):
        detected_occasion = "Festive Radiance"
    elif any(w in lower for w in ["office", "work", "meeting", "formal", "corporate", "executive"]):
        detected_occasion = "Executive Office Wear"
    elif any(w in lower for w in ["party", "cocktail", "dinner", "evening", "date"]):
        detected_occasion = "Evening Glamour"
    elif any(w in lower for w in ["gym", "workout", "fitness", "yoga", "running"]):
        detected_occasion = "Active & Wellness"
    elif any(w in lower for w in ["gift", "gifting", "present"]):
        detected_occasion = "Luxury Gifting"

    # 4. Detect Category (explicit)
    detected_category = None
    for cat_slug, keywords in VOICE_CATEGORY_KEYWORDS.items():
        for kw in keywords:
            pattern = r"\b" + re.escape(kw) + r"\b"
            if re.search(pattern, lower):
                detected_category = cat_slug
                break
        if detected_category:
            break

    # If occasion is wedding/festive and no explicit category specified, bias towards traditional
    explicit_category = bool(detected_category)
    if not detected_category:
        if detected_occasion in ["Wedding & Celebrations", "Festive Radiance"]:
            detected_category = "traditional"
        elif detected_occasion == "Executive Office Wear":
            detected_category = "western-casual-wear"
        elif detected_occasion == "Active & Wellness":
            detected_category = "sportswear-activewear"

    # 5. Detect Color
    detected_color = None
    for color in KNOWN_COLORS:
        pattern = r"\b" + re.escape(color) + r"\b"
        if re.search(pattern, lower):
            detected_color = color.capitalize()
            break

    # 6. Detect Size
    detected_size = None
    for size in KNOWN_SIZES:
        pattern = r"\b" + re.escape(size) + r"\b"
        if re.search(pattern, lower):
            detected_size = size.upper()
            break

    # 7. Detect Sort Intent
    sort = None
    if any(w in lower for w in ["cheap", "budget", "affordable", "lowest", "low to high"]):
        sort = "price-low"
    elif any(w in lower for w in ["luxury", "expensive", "premium", "high to low"]):
        sort = "price-high"
    elif any(w in lower for w in ["new", "latest", "trending", "recent"]):
        sort = "newest"

    # Clean residual filler tokens
    clean_query = " ".join([
        w for w in re.split(r"\s+", clean)
        if w and w not in ["for", "in", "a", "an", "the", "with", "pieces", "outfit", "wear", "clothes"]
    ]).strip()

    # Build human-readable intent summary
    summary_parts = []
    if detected_occasion:
        summary_parts.append(detected_occasion)
    if detected_category:
        cat_obj = Category.objects.filter(slug=detected_category).first()
        summary_parts.append(cat_obj.name if cat_obj else detected_category.replace("-", " ").title())
    if detected_color:
        summary_parts.append(f"Color: {detected_color}")
    if detected_size:
        summary_parts.append(f"Size: {detected_size}")
    if min_price and max_price:
        summary_parts.append(f"₹{int(min_price):,} - ₹{int(max_price):,}")
    elif max_price:
        summary_parts.append(f"Under ₹{int(max_price):,}")
    elif min_price:
        summary_parts.append(f"Above ₹{int(min_price):,}")

    is_ai_parsed = bool(detected_occasion or detected_category or detected_color or detected_size or min_price or max_price or sort)
    intent_summary = " · ".join(summary_parts) if summary_parts else ""

    return {
        "raw_query": text,
        "clean_query": clean_query,
        "detected_occasion": detected_occasion,
        "detected_category": detected_category,
        "detected_color": detected_color,
        "detected_size": detected_size,
        "min_price": min_price,
        "max_price": max_price,
        "sort": sort,
        "intent_summary": intent_summary,
        "is_ai_parsed": is_ai_parsed,
    }


def filter_products_with_ai_query(queryset, parsed_query):
    """
    Applies multi-dimensional filtering to the Product queryset based on parsed AI intents.
    Falls back gracefully to multi-field fuzzy text search if specific attributes are absent.
    """
    qs = queryset
    cat_slug = parsed_query.get("detected_category")
    color = parsed_query.get("detected_color")
    size = parsed_query.get("detected_size")
    min_p = parsed_query.get("min_price")
    max_p = parsed_query.get("max_price")
    clean_q = parsed_query.get("clean_query")
    raw_q = parsed_query.get("raw_query")

    if cat_slug:
        qs = qs.filter(category__slug=cat_slug)

    if color:
        qs = qs.filter(Q(colors__icontains=color) | Q(name__icontains=color) | Q(description__icontains=color))

    if size:
        qs = qs.filter(sizes__icontains=size)

    if min_p is not None:
        qs = qs.filter(Q(discount_price__gte=min_p) | (Q(discount_price__isnull=True) & Q(price__gte=min_p)))

    if max_p is not None:
        qs = qs.filter(Q(discount_price__lte=max_p) | (Q(discount_price__isnull=True) & Q(price__lte=max_p)))

    # Search keywords across name, description, colors, sizes, category, and subcategory
    search_term = clean_q or raw_q
    if search_term:
        words = [w for w in search_term.split() if len(w) > 1]
        meaningful_words = [
            w for w in words
            if (not cat_slug or w.lower() not in cat_slug)
            and (not color or w.lower() != color.lower())
        ]
        if meaningful_words:
            for w in meaningful_words:
                qs = qs.filter(
                    Q(name__icontains=w)
                    | Q(description__icontains=w)
                    | Q(category__name__icontains=w)
                    | Q(subcategory__name__icontains=w)
                    | Q(colors__icontains=w)
                    | Q(sizes__icontains=w)
                )
        elif not cat_slug and not color:
            qs = qs.filter(
                Q(name__icontains=search_term)
                | Q(description__icontains=search_term)
                | Q(category__name__icontains=search_term)
                | Q(subcategory__name__icontains=search_term)
                | Q(colors__icontains=search_term)
                | Q(sizes__icontains=search_term)
            )

    return qs


def get_ai_fashion_assistant_recommendations(prompt, user=None, session=None, limit=4):
    """
    Core AI Fashion Assistant Engine:
    Processes natural language styling inquiries, queries the actual Django Product database,
    and returns verified available products with real images, prices, discount prices, and advice.
    NEVER invents fake products or prices.
    """
    parsed = parse_ai_fashion_query(prompt)
    prompt_lower = (prompt or "").lower()

    # Determine personalized concierge note based on occasion / intent
    occasion = parsed.get("detected_occasion") or "Curated Vastram Signature Style"
    if occasion == "Wedding & Celebrations":
        advice = (
            "For grand wedding festivities, timeless royalty is effortless. "
            "Our AI Stylist curates regal handwoven silk weaves paired with handcrafted antique kundan jewellery "
            "and 24K gold kumkumadi facial prep for an illuminated celebration look."
        )
        tags = ["Wedding Ready", "Regal Weaves", "Artisan Kundan"]
        target_cats = ["traditional", "jewellery-accessories", "beauty-personal-care"]
    elif occasion == "Festive Radiance":
        advice = (
            "Embrace festive warmth with rich festive hues, shimmering zari borders, and statement adornments "
            "crafted to honor cultural heritage with modern refinement."
        )
        tags = ["Festive Glamour", "Heritage Artistry", "Golden Accents"]
        target_cats = ["traditional", "jewellery-accessories"]
    elif occasion == "Executive Office Wear":
        advice = (
            "For commanding authority with effortless grace, our AI Stylist pairs structured linen tailoring "
            "with subtle baroque pearl drop accents—clean, contemporary, and impeccably polished."
        )
        tags = ["Executive Chic", "Sharp Tailoring", "Baroque Pearls"]
        target_cats = ["western-casual-wear", "jewellery-accessories"]
    elif occasion == "Evening Glamour":
        advice = (
            "Turn heads with fluid satin wrap silhouettes, an embroidered velvet potli clutch, "
            "and radiant drop earrings for a sophisticated evening soiree."
        )
        tags = ["Cocktail Glamour", "Fluid Satin", "Velvet Potli"]
        target_cats = ["western-casual-wear", "jewellery-accessories"]
    elif occasion == "Active & Wellness":
        advice = (
            "Sculpt your routine with squat-proof compressive seamless leggings and breathable crop tops, "
            "paired with pure steam-distilled rose mist for post-session revitalization."
        )
        tags = ["High Compression", "Breathable Stretch", "Post-Workout Dew"]
        target_cats = ["sportswear-activewear", "beauty-personal-care"]
    elif occasion == "Luxury Gifting":
        advice = (
            "Curated heirloom treasures: artisanal 22K kundan jewellery or pure 24K gold kumkumadi elixir, "
            "packaged in Vastram's signature gilded presentation boxes."
        )
        tags = ["Heirloom Gifting", "Bespoke Packaging", "Signature Edit"]
        target_cats = ["jewellery-accessories", "beauty-personal-care"]
    else:
        advice = (
            "Our AI Stylist has curated handpicked artisanal pieces blending heritage craftsmanship "
            "with contemporary luxury, harmonized to your style request."
        )
        tags = ["Artisan Handcrafted", "Contemporary Luxury", "Signature Edit"]
        target_cats = [parsed.get("detected_category")] if parsed.get("detected_category") else WOMEN_CATEGORY_SLUGS

    # Query ACTUAL database products in stock
    base_qs = Product.objects.select_related("category").filter(
        category__slug__in=WOMEN_CATEGORY_SLUGS,
        stock__gt=0,
    )

    # Filter with parsed criteria
    qs = filter_products_with_ai_query(base_qs, parsed)

    if parsed.get("sort") == "price-low":
        qs = qs.order_by("price")
    elif parsed.get("sort") == "price-high":
        qs = qs.order_by("-price")
    elif parsed.get("sort") == "newest":
        qs = qs.order_by("-created_at")
    else:
        qs = qs.order_by("-is_bestseller", "-is_featured", "-created_at")

    products = list(qs[:limit])

    # If strict filtering returned fewer than desired items, widen search within target categories (without inventing fake items)
    if len(products) < 2 and target_cats:
        existing_ids = {p.id for p in products}
        fallback_qs = base_qs.filter(category__slug__in=target_cats).exclude(id__in=existing_ids)
        if parsed.get("max_price"):
            fallback_qs = fallback_qs.filter(price__lte=parsed["max_price"] * Decimal("1.25"))
        more_items = list(fallback_qs.order_by("-is_bestseller")[: (limit - len(products))])
        products.extend(more_items)

    return {
        "occasion": occasion,
        "advice": advice,
        "tags": tags,
        "parsed_query": parsed,
        "products": products,
    }


def get_ai_recommendations(product=None, user=None, session=None, category_slug=None, limit=4):
    """
    Returns verified 'Complete The Look' products from the database for product details.
    """
    base_qs = Product.objects.select_related("category").filter(
        category__slug__in=WOMEN_CATEGORY_SLUGS,
        stock__gt=0,
    )
    recommended = []
    seen_ids = set()

    if product:
        seen_ids.add(product.id)
        current_cat = product.category.slug if product.category else ""
        complement_slugs = CATEGORY_COMPLEMENTS.get(current_cat, [])

        if complement_slugs:
            cross_items = list(
                base_qs.filter(category__slug__in=complement_slugs)
                .exclude(id__in=seen_ids)
                .order_by("-is_bestseller", "-is_featured", "-created_at")[:limit]
            )
            for item in cross_items:
                item.ai_reason = f"Complete Your Look: Handpicked to complement {product.category.name if product.category else 'this piece'}."
                item.ai_badge = "Complete The Look"
                recommended.append(item)
                seen_ids.add(item.id)

        if len(recommended) < limit and current_cat:
            same_cat_items = list(
                base_qs.filter(category__slug=current_cat)
                .exclude(id__in=seen_ids)
                .order_by("-is_bestseller")[: (limit - len(recommended))]
            )
            for item in same_cat_items:
                item.ai_reason = "Curated Alternative: Similar silhouette & premium artisan craftsmanship."
                item.ai_badge = "Stylist Choice"
                recommended.append(item)
                seen_ids.add(item.id)

    if len(recommended) < limit:
        fillers = list(
            base_qs.exclude(id__in=seen_ids)
            .order_by("-is_bestseller", "-is_featured")[: (limit - len(recommended))]
        )
        for item in fillers:
            item.ai_reason = "Trending Edit: Signature piece from our collection."
            item.ai_badge = "Trending Now"
            recommended.append(item)
            seen_ids.add(item.id)

    return recommended[:limit]


# =========================================================
# FESTIVAL WISHES & ANIMATED GREETINGS SERVICES
# =========================================================

FESTIVAL_DISMISS_SESSION_KEY = "dismissed_festivals"
FESTIVAL_DISMISS_COOKIE_NAME = "vastram_dismissed_festivals"


def make_festival_dismiss_key(slug, ist_date=None):
    """Build a per-year dismissal token so dismissed festivals do not repeat unnecessarily."""
    target_date = ist_date or get_ist_date()
    return f"{slug}:{target_date.year}"


def get_dismissed_festival_keys(request):
    """Collect dismissed festival tokens from both session and cookies."""
    dismissed = set()
    if hasattr(request, "session"):
        session_vals = request.session.get(FESTIVAL_DISMISS_SESSION_KEY, [])
        if isinstance(session_vals, list):
            dismissed.update(str(v).strip() for v in session_vals if v)
    cookie_raw = getattr(request, "COOKIES", {}).get(FESTIVAL_DISMISS_COOKIE_NAME, "")
    if cookie_raw:
        for token in cookie_raw.split(","):
            clean = token.strip()
            if clean:
                dismissed.add(clean)
    return dismissed


def mark_festival_dismissed(request, slug, ist_date=None):
    """Persist dismissal in session and return updated token list for cookie storage."""
    target_date = ist_date or get_ist_date()
    token = make_festival_dismiss_key(slug, target_date)
    dismissed = list(get_dismissed_festival_keys(request))
    if token not in dismissed:
        dismissed.append(token)
    if hasattr(request, "session"):
        request.session[FESTIVAL_DISMISS_SESSION_KEY] = dismissed[-30:]
        request.session.modified = True
    return dismissed[-30:], token


def get_active_festival_greeting(request=None, reference_dt=None):
    """
    Return the highest-priority active FestivalGreeting scheduled for the current
    Asia/Kolkata date that the visitor has not already dismissed.
    """
    ist_date = get_ist_date(reference_dt)
    dismissed = get_dismissed_festival_keys(request) if request is not None else set()

    candidates = FestivalGreeting.objects.filter(is_active=True).order_by("priority", "-updated_at")
    for greeting in candidates:
        if not greeting.is_scheduled_for_date(ist_date):
            continue
        year_key = make_festival_dismiss_key(greeting.slug, ist_date)
        if year_key in dismissed or greeting.slug in dismissed:
            continue
        return greeting
    return None


