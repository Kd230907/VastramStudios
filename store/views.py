import hashlib
import hmac
import json
import random
import re
import secrets
import time
import urllib.parse
import urllib.request
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.shortcuts import render, redirect, get_object_or_404
from django.http import Http404, JsonResponse
from django.contrib import messages
from django.db.models import Avg, DecimalField, Q
from django.db.models.functions import Coalesce
from django.templatetags.static import static
from django.urls import reverse
from django.utils import timezone
from django.utils.html import strip_tags
from django.utils.text import Truncator
from django.views.decorators.http import require_POST
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.models import User
from django.contrib.auth.decorators import login_required
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.paginator import EmptyPage, PageNotAnInteger, Paginator
from django.core.validators import validate_email


from .models import (
    Category,
    ContactMessage,
    CustomerAddress,
    CustomerProfile,
    Order,
    OrderItem,
    Product,
    ProductReview,
    ReturnRequest,
    SubCategory,
    WishlistItem,
)
from .services import (
    WOMEN_CATEGORY_SLUGS,
    add_item_to_cart,
    cancel_order_atomic,
    create_order_atomic,
    create_return_request_atomic,
    FESTIVAL_DISMISS_COOKIE_NAME,
    filter_products_with_ai_query,
    get_ai_fashion_assistant_recommendations,
    get_ai_recommendations,
    get_cart_items_and_totals,
    get_returnable_quantity,
    get_wishlist_product_ids,
    make_cart_key,
    mark_festival_dismissed,
    parse_ai_fashion_query,
    parse_cart_entry,
    remove_cart_item,
    sync_session_wishlist_to_user,
    toggle_wishlist_item,
    update_cart_item,
    user_can_access_order,
)

CATEGORY_COLLECTION_COPY = {
    "beauty-personal-care": {
        "kicker": "PURE BOTANICALS & RADIANCE",
        "subtitle": (
            "Curated skincare, revitalizing beauty essentials, and organic "
            "formulations for your daily glow."
        ),
    },
    "jewellery-accessories": {
        "kicker": "HANDCRAFTED ADORNMENTS",
        "subtitle": (
            "Artisanal neckpieces, statement earrings, and curated accessories "
            "designed to elevate any ensemble."
        ),
    },
    "lingerie-sleepwear": {
        "kicker": "INTIMATE COMFORT",
        "subtitle": (
            "Breathable silk loungewear, delicate lace, and feather-soft "
            "fabrics designed for effortless relaxation."
        ),
    },
    "sportswear-activewear": {
        "kicker": "EMPOWERED MOVEMENT",
        "subtitle": (
            "High-performance athletic apparel, sculpted fits, and stretch "
            "fabrics engineered for strength and comfort."
        ),
    },
    "traditional": {
        "kicker": "TIMELESS HERITAGE",
        "subtitle": (
            "Handwoven silks, royal zari borders, and classic ethnic couture "
            "rooted in rich Indian artistry."
        ),
    },
    "western-casual-wear": {
        "kicker": "CONTEMPORARY EDITS",
        "subtitle": (
            "Effortless dresses, tailored separates, and versatile modern "
            "silhouettes crafted for everyday luxury."
        ),
    },
}


# =========================================================
# HOME
# =========================================================

def home(request):
    categories = Category.objects.filter(
        slug__in=WOMEN_CATEGORY_SLUGS
    )

    products = Product.objects.select_related(
        "category"
    ).filter(
        category__slug__in=WOMEN_CATEGORY_SLUGS
    )

    return render(
        request,
        "store/home.html",
        {
            "categories": categories,
            "products": products,
        }
    )


# =========================================================
# COLLECTIONS
# =========================================================

def collections(request, category_slug=None):
    categories = Category.objects.filter(
        slug__in=WOMEN_CATEGORY_SLUGS
    )

    # Base product queryset
    products = Product.objects.select_related(
        "category", "subcategory"
    ).filter(
        category__slug__in=WOMEN_CATEGORY_SLUGS
    )

    # 1. Category extraction
    selected_category = (
        category_slug or request.GET.get("category", "")
    ).strip()

    active_category = None
    if category_slug:
        active_category = get_object_or_404(
            categories,
            slug=category_slug,
        )
    elif selected_category and selected_category not in ["all", ""]:
        active_category = categories.filter(
            slug=selected_category
        ).first()

    if active_category:
        products = products.filter(category=active_category)

    # 2. Subcategory filter
    selected_subcategory = request.GET.get("subcategory", "").strip()
    active_subcategory = None
    if selected_subcategory:
        subcat_qs = SubCategory.objects.filter(
            Q(slug=selected_subcategory) | Q(name__iexact=selected_subcategory)
        )
        if active_category:
            subcat_qs = subcat_qs.filter(category=active_category)
        active_subcategory = subcat_qs.first()
        if active_subcategory:
            products = products.filter(subcategory=active_subcategory)
        else:
            products = products.filter(
                Q(subcategory__slug=selected_subcategory)
                | Q(subcategory__name__iexact=selected_subcategory)
            )

    # 3. Product Search: by name, description and relevant attributes
    search_query = (
        request.GET.get("search", "") or request.GET.get("q", "")
    ).strip()
    sort = request.GET.get("sort", "").strip()
    ai_search_info = None

    if search_query:
        ai_search_info = parse_ai_fashion_query(search_query)
        if ai_search_info.get("is_ai_parsed"):
            products = filter_products_with_ai_query(products, ai_search_info)
            if not sort and ai_search_info.get("sort"):
                sort = ai_search_info.get("sort")
        else:
            search_words = [w for w in re.split(r"\s+", search_query) if w]
            for word in search_words:
                products = products.filter(
                    Q(name__icontains=word)
                    | Q(description__icontains=word)
                    | Q(category__name__icontains=word)
                    | Q(subcategory__name__icontains=word)
                    | Q(colors__icontains=word)
                    | Q(sizes__icontains=word)
                )

    # 4. Annotated Selling Price (discount_price if set, else price)
    products = products.annotate(
        selling_price=Coalesce(
            "discount_price",
            "price",
            output_field=DecimalField(
                max_digits=10,
                decimal_places=2,
            ),
        )
    )

    # 5. Price Range Filtering
    min_price_str = request.GET.get("min_price", "").strip()
    max_price_str = request.GET.get("max_price", "").strip()
    min_price_val = None
    max_price_val = None

    if min_price_str:
        try:
            min_price_val = Decimal(min_price_str)
            if min_price_val >= 0:
                products = products.filter(selling_price__gte=min_price_val)
            else:
                min_price_str = ""
        except (InvalidOperation, ValueError):
            min_price_str = ""

    if max_price_str:
        try:
            max_price_val = Decimal(max_price_str)
            if max_price_val >= 0:
                products = products.filter(selling_price__lte=max_price_val)
            else:
                max_price_str = ""
        except (InvalidOperation, ValueError):
            max_price_str = ""

    # 6. Size and Colour Filters (based on existing product data with boundary safety)
    selected_size = request.GET.get("size", "").strip()
    selected_color = request.GET.get("color", "").strip()
    in_stock_only = request.GET.get("in_stock", "").strip() == "1"

    if selected_size:
        size_q = (
            Q(sizes__iexact=selected_size)
            | Q(sizes__istartswith=f"{selected_size},")
            | Q(sizes__istartswith=f"{selected_size} ,")
            | Q(sizes__iendswith=f",{selected_size}")
            | Q(sizes__iendswith=f", {selected_size}")
            | Q(sizes__icontains=f",{selected_size},")
            | Q(sizes__icontains=f", {selected_size},")
            | Q(sizes__icontains=f", {selected_size} ")
        )
        products = products.filter(size_q)

    if selected_color:
        color_q = (
            Q(colors__iexact=selected_color)
            | Q(colors__istartswith=f"{selected_color},")
            | Q(colors__istartswith=f"{selected_color} ,")
            | Q(colors__iendswith=f",{selected_color}")
            | Q(colors__iendswith=f", {selected_color}")
            | Q(colors__icontains=f",{selected_color},")
            | Q(colors__icontains=f", {selected_color},")
            | Q(colors__icontains=f", {selected_color} ")
        )
        products = products.filter(color_q)

    if in_stock_only:
        products = products.filter(stock__gt=0)

    # 7. Sorting: price (low/high), newest, popularity/bestseller, featured
    if sort in ["price-low", "price_asc", "price_low"]:
        sort = "price-low"
        products = products.order_by("selling_price", "id")
    elif sort in ["price-high", "price_desc", "price_high"]:
        sort = "price-high"
        products = products.order_by("-selling_price", "id")
    elif sort in ["newest", "new"]:
        sort = "newest"
        products = products.order_by("-created_at")
    elif sort in ["popularity", "popular", "bestseller"]:
        sort = "popularity"
        products = products.order_by("-is_bestseller", "-created_at")
    elif sort == "featured":
        products = products.order_by("-is_featured", "-created_at")
    else:
        products = products.order_by("-is_featured", "-is_bestseller", "-created_at")

    # 8. Available subcategories, sizes, and colours derived from existing product data
    if active_category:
        available_subcategories = active_category.subcategories.all()
        catalog_pool = Product.objects.filter(category=active_category)
        if not catalog_pool.exists():
            catalog_pool = Product.objects.filter(category__slug__in=WOMEN_CATEGORY_SLUGS)
    else:
        available_subcategories = SubCategory.objects.filter(category__slug__in=WOMEN_CATEGORY_SLUGS)
        catalog_pool = Product.objects.filter(category__slug__in=WOMEN_CATEGORY_SLUGS)

    raw_sizes_and_colors = catalog_pool.values_list("sizes", "colors")
    dynamic_sizes = set()
    dynamic_colors = set()
    for s_raw, c_raw in raw_sizes_and_colors:
        if s_raw:
            for s in s_raw.split(","):
                clean_s = s.strip()
                if clean_s:
                    dynamic_sizes.add(clean_s)
        if c_raw:
            for c in c_raw.split(","):
                clean_c = c.strip()
                if clean_c:
                    dynamic_colors.add(clean_c)

    # Standard luxury apparel sizing order
    APPAREL_SIZE_ORDER = ["XS", "S", "M", "L", "XL", "XXL", "Free Size", "One Size", "Standard"]
    def size_order_key(s):
        s_upper = s.upper()
        for idx, item in enumerate(APPAREL_SIZE_ORDER):
            if item.upper() == s_upper:
                return (0, idx)
        return (1, s)

    available_sizes = sorted(list(dynamic_sizes), key=size_order_key)
    available_colors = sorted(list(dynamic_colors))

    # 9. Determine view state: landing overview vs shop/discovery listing
    page_param = request.GET.get("page")
    has_filter = bool(
        active_category
        or (selected_category and selected_category != "")
        or selected_subcategory
        or search_query
        or sort
        or min_price_str
        or max_price_str
        or selected_size
        or selected_color
        or in_stock_only
        or page_param
    )

    # If pure /collections/ with no query parameters, render luxury collections overview
    if not has_filter and not category_slug:
        return render(
            request,
            "store/collections.html",
            {
                "categories": categories,
                "products": products,
                "selected_category": selected_category,
                "search_query": search_query,
                "selected_sort": sort,
                "ai_search_info": ai_search_info,
            },
        )

    # 10. Active filters list for display chips and individual removal
    active_filters = []
    if search_query:
        active_filters.append({
            "type": "search",
            "label": f'Search: "{search_query}"',
            "param": "search",
        })
    if active_category:
        active_filters.append({
            "type": "category",
            "label": f"Category: {active_category.name}",
            "param": "category",
        })
    if active_subcategory:
        active_filters.append({
            "type": "subcategory",
            "label": f"Subcategory: {active_subcategory.name}",
            "param": "subcategory",
        })
    elif selected_subcategory:
        active_filters.append({
            "type": "subcategory",
            "label": f"Subcategory: {selected_subcategory}",
            "param": "subcategory",
        })
    if min_price_str and max_price_str:
        active_filters.append({
            "type": "price",
            "label": f"Price: ₹{min_price_str} – ₹{max_price_str}",
            "param": "price",
        })
    elif min_price_str:
        active_filters.append({
            "type": "price",
            "label": f"Min Price: ₹{min_price_str}",
            "param": "min_price",
        })
    elif max_price_str:
        active_filters.append({
            "type": "price",
            "label": f"Max Price: ₹{max_price_str}",
            "param": "max_price",
        })
    if selected_size:
        active_filters.append({
            "type": "size",
            "label": f"Size: {selected_size}",
            "param": "size",
        })
    if selected_color:
        active_filters.append({
            "type": "color",
            "label": f"Color: {selected_color}",
            "param": "color",
        })
    if in_stock_only:
        active_filters.append({
            "type": "in_stock",
            "label": "In Stock Only",
            "param": "in_stock",
        })

    # 11. Query String Preservation across pagination and individual filter removal
    query_params = request.GET.copy()
    if "page" in query_params:
        del query_params["page"]
    base_query_string = query_params.urlencode()

    for flt in active_filters:
        qp = request.GET.copy()
        if "page" in qp:
            del qp["page"]
        if flt["param"] == "price":
            qp.pop("min_price", None)
            qp.pop("max_price", None)
        elif flt["param"] == "category":
            qp.pop("category", None)
        else:
            qp.pop(flt["param"], None)
        flt["remove_url"] = f"?{qp.urlencode()}" if qp else ("?" if not category_slug else "")

    # 12. Pagination for product listings (12 pieces per page)
    total_products_count = products.count()
    paginator = Paginator(products, 12)
    page_number = request.GET.get("page", 1)
    try:
        page_obj = paginator.page(page_number)
    except PageNotAnInteger:
        page_obj = paginator.page(1)
    except EmptyPage:
        page_obj = paginator.page(paginator.num_pages)

    copy = (
        CATEGORY_COLLECTION_COPY.get(active_category.slug, {})
        if active_category
        else {}
    )

    wishlist_product_ids = get_wishlist_product_ids(request)

    return render(
        request,
        "store/category_collection.html",
        {
            "categories": categories,
            "active_category": active_category,
            "available_subcategories": available_subcategories,
            "selected_subcategory": selected_subcategory,
            "active_subcategory": active_subcategory,
            "collection_kicker": copy.get(
                "kicker",
                "THE VASTRAM EDIT",
            ),
            "collection_subtitle": copy.get(
                "subtitle",
                "Discover thoughtfully curated styles for every occasion.",
            ),
            "products": page_obj,
            "page_obj": page_obj,
            "paginator": paginator,
            "is_paginated": page_obj.has_other_pages(),
            "total_products_count": total_products_count,
            "selected_category": (
                active_category.slug if active_category else selected_category
            ),
            "search_query": search_query,
            "selected_sort": sort,
            "selected_min_price": min_price_str,
            "selected_max_price": max_price_str,
            "selected_size": selected_size,
            "selected_color": selected_color,
            "in_stock_only": in_stock_only,
            "available_sizes": available_sizes,
            "available_colors": available_colors,
            "ai_search_info": ai_search_info,
            "active_filters": active_filters,
            "base_query_string": base_query_string,
            "wishlist_product_ids": wishlist_product_ids,
        },
    )


# =========================================================
# ABOUT
# =========================================================

def about(request):
    return render(request, "store/about.html")


# =========================================================
# CONTACT
# =========================================================

def contact(request):
    if request.method == "POST":
        name = request.POST.get("name", "").strip()
        email = request.POST.get("email", "").strip()
        phone = request.POST.get("phone", "").strip()
        subject = request.POST.get("subject", "").strip()
        message = request.POST.get("message", "").strip()

        if not name or not email or not message:
            messages.error(
                request,
                "Please fill in all required fields (Name, Email, and Message)."
            )
            return render(
                request,
                "store/contact.html",
                {
                    "name": name,
                    "email": email,
                    "phone": phone,
                    "subject": subject,
                    "message": message,
                }
            )

        subject_display = {
            "order": "Order Enquiry",
            "product": "Product Enquiry",
            "return": "Return / Exchange",
            "other": "General Inquiry",
        }.get(subject, "Inquiry")

        ContactMessage.objects.create(
            user=request.user if request.user.is_authenticated else None,
            name=name,
            email=email,
            phone=phone,
            subject=subject_display,
            message=message,
        )

        messages.success(
            request,
            f"Thank you, {name}! Your message regarding '{subject_display}' has been received. Our concierge team will be in touch shortly."
        )
        return redirect("contact")

    return render(request, "store/contact.html")


# =========================================================
# PRODUCT DETAIL
# =========================================================

def product_detail(request, product_id):
    product = get_object_or_404(
        Product.objects.select_related(
            "category",
            "subcategory"
        ).filter(
            category__slug__in=WOMEN_CATEGORY_SLUGS
        ),
        id=product_id
    )

    sizes = [
        size.strip()
        for size in (product.sizes or "").split(",")
        if size.strip()
    ]

    colors = [
        color.strip()
        for color in (product.colors or "").split(",")
        if color.strip()
    ]

    ai_recommendations = get_ai_recommendations(
        product=product,
        user=request.user,
        session=request.session,
        limit=4,
    )

    # Product Reviews & Ratings (Strict Condition: only approved reviews shown publicly)
    approved_reviews = product.reviews.filter(is_approved=True).select_related("user").order_by("-created_at")
    reviews_count = approved_reviews.count()
    avg_calc = approved_reviews.aggregate(Avg("rating"))["rating__avg"]
    avg_rating = round(avg_calc, 1) if avg_calc is not None else None

    # Check if logged-in customer has already submitted a review
    user_review = None
    user_is_verified = False
    if request.user.is_authenticated:
        user_review = product.reviews.filter(user=request.user).first()
        user_is_verified = Order.objects.filter(
            user=request.user,
            items__product=product,
        ).exclude(status="cancelled").exists()

    # Canonical URL, Social Preview Metadata & Official Share Links (Public Product Data Only)
    canonical_url = request.build_absolute_uri(reverse("product_detail", args=[product.id]))
    selling_price = product.discount_price if product.discount_price is not None else product.price
    selling_price_display = f"{selling_price:,.0f}" if selling_price == selling_price.to_integral_value() else f"{selling_price:,.2f}"

    raw_image = (product.image or "").strip()
    if raw_image.startswith(("http://", "https://")):
        share_image_url = raw_image
    elif raw_image:
        share_image_url = request.build_absolute_uri(raw_image)
    else:
        share_image_url = request.build_absolute_uri(static("store/images/banner.png"))

    clean_desc = " ".join(strip_tags(product.description or "").split())
    share_short_description = Truncator(clean_desc).chars(110, truncate="...")
    share_meta_description = Truncator(
        f"{product.name} — ₹{selling_price_display}. {clean_desc}" if clean_desc else f"{product.name} — ₹{selling_price_display} at VASTRAM Studios."
    ).chars(160, truncate="...")

    share_text = f"{product.name} (₹{selling_price_display}) — {share_short_description} | VASTRAM Studios"
    whatsapp_message = f"{share_text} {canonical_url}"
    share_links = {
        "whatsapp": "https://api.whatsapp.com/send?" + urllib.parse.urlencode({"text": whatsapp_message}),
        "facebook": "https://www.facebook.com/sharer/sharer.php?" + urllib.parse.urlencode({"u": canonical_url, "quote": share_text}),
        "telegram": "https://t.me/share/url?" + urllib.parse.urlencode({"url": canonical_url, "text": share_text}),
        "pinterest": "https://pinterest.com/pin/create/button/?" + urllib.parse.urlencode({
            "url": canonical_url,
            "media": share_image_url,
            "description": share_text,
        }),
        "x": "https://twitter.com/intent/tweet?" + urllib.parse.urlencode({
            "text": share_text,
            "url": canonical_url,
        }),
    }

    return render(
        request,
        "store/product_detail.html",
        {
            "product": product,
            "sizes": sizes,
            "colors": colors,
            "ai_recommendations": ai_recommendations,
            "approved_reviews": approved_reviews,
            "reviews_count": reviews_count,
            "avg_rating": avg_rating,
            "user_review": user_review,
            "user_is_verified": user_is_verified,
            "canonical_url": canonical_url,
            "selling_price": selling_price,
            "selling_price_display": selling_price_display,
            "share_image_url": share_image_url,
            "share_short_description": share_short_description,
            "share_meta_description": share_meta_description,
            "share_text": share_text,
            "share_links": share_links,
        }
    )


# =========================================================
# SUBMIT PRODUCT REVIEW
# =========================================================

@require_POST
def submit_product_review(request, product_id):
    """Submit a customer product review, strictly pending admin approval by default."""
    product = get_object_or_404(
        Product.objects.filter(category__slug__in=WOMEN_CATEGORY_SLUGS),
        id=product_id
    )

    is_ajax = request.headers.get("x-requested-with") == "XMLHttpRequest"

    if not request.user.is_authenticated:
        if is_ajax:
            return JsonResponse({
                "success": False,
                "error": "Please sign in to write a review.",
                "require_login": True
            }, status=401)
        messages.warning(request, "Please sign in to write a review.")
        return redirect("login")

    try:
        rating = int(request.POST.get("rating", 5))
        if rating < 1 or rating > 5:
            rating = 5
    except (ValueError, TypeError):
        rating = 5

    title = request.POST.get("title", "").strip()
    comment = request.POST.get("comment", "").strip()

    if not comment:
        if is_ajax:
            return JsonResponse({
                "success": False,
                "error": "Please write a comment sharing your thoughts on this piece."
            }, status=400)
        messages.error(request, "Please share your thoughts in the review comment.")
        return redirect("product_detail", product_id=product.id)

    # Check verified purchase
    is_verified = Order.objects.filter(
        user=request.user,
        items__product=product
    ).exclude(status="cancelled").exists()

    # Update or create review with is_approved=False by default (Strict Condition #4)
    review, created = ProductReview.objects.update_or_create(
        product=product,
        user=request.user,
        defaults={
            "rating": rating,
            "title": title,
            "comment": comment,
            "is_verified_purchase": is_verified,
            "is_approved": False,
        }
    )

    success_msg = "Thank you! Your review has been submitted for moderation and will appear publicly once approved by our team."
    if is_ajax:
        return JsonResponse({
            "success": True,
            "message": success_msg,
            "is_pending": True,
            "rating": rating,
            "title": title,
            "comment": comment,
            "is_verified": is_verified,
        })

    messages.success(request, success_msg)
    return redirect("product_detail", product_id=product.id)


# =========================================================
# ADD TO CART
# =========================================================

@require_POST
def add_to_cart(request, product_id):
    product = get_object_or_404(
        Product.objects.filter(
            category__slug__in=WOMEN_CATEGORY_SLUGS
        ),
        id=product_id
    )

    is_ajax = request.headers.get("x-requested-with") == "XMLHttpRequest"

    # 1. Stock check
    if product.stock <= 0:
        err = "This product is currently out of stock."
        if is_ajax:
            return JsonResponse({"success": False, "error": err}, status=400)
        messages.error(request, err)
        return redirect("cart")

    # 2. Quantity validation
    raw_qty = request.POST.get("quantity")
    try:
        quantity = int(raw_qty) if raw_qty is not None else 1
    except (ValueError, TypeError):
        err = "Please select a valid quantity (minimum 1)."
        if is_ajax:
            return JsonResponse({"success": False, "error": err}, status=400)
        messages.error(request, err)
        return redirect("cart")

    if quantity <= 0:
        err = "Please select a valid quantity (minimum 1)."
        if is_ajax:
            return JsonResponse({"success": False, "error": err}, status=400)
        messages.error(request, err)
        return redirect("cart")

    if quantity > product.stock:
        err = f"Cannot add {quantity} pieces. Only {product.stock} available in stock."
        if is_ajax:
            return JsonResponse({"success": False, "error": err}, status=400)
        messages.error(request, err)
        return redirect("cart")

    # 3. Size selection & validation
    available_sizes = product.sizes_list
    size = request.POST.get("size", "").strip()

    if available_sizes:
        if ("size" in request.POST and not size) or (request.POST.get("require_variant") == "1" and not size):
            err = "Please select a size."
            if is_ajax:
                return JsonResponse({"success": False, "error": err}, status=400)
            messages.error(request, err)
            return redirect("product_detail", product_id=product.id)
        elif size:
            valid_size = next((s for s in available_sizes if s.lower() == size.lower()), None)
            if not valid_size:
                err = f"The selected size '{size}' is not available for this piece."
                if is_ajax:
                    return JsonResponse({"success": False, "error": err}, status=400)
                messages.error(request, err)
                return redirect("product_detail", product_id=product.id)
            size = valid_size
        else:
            size = available_sizes[0]
    else:
        size = ""

    # 4. Colour selection & validation
    available_colors = product.colors_list
    color = request.POST.get("color", "").strip()

    if available_colors:
        if ("color" in request.POST and not color) or (request.POST.get("require_variant") == "1" and not color):
            err = "Please select a colour."
            if is_ajax:
                return JsonResponse({"success": False, "error": err}, status=400)
            messages.error(request, err)
            return redirect("product_detail", product_id=product.id)
        elif color:
            valid_color = next((c for c in available_colors if c.lower() == color.lower()), None)
            if not valid_color:
                err = f"The selected colour '{color}' is not available for this piece."
                if is_ajax:
                    return JsonResponse({"success": False, "error": err}, status=400)
                messages.error(request, err)
                return redirect("product_detail", product_id=product.id)
            color = valid_color
        else:
            color = available_colors[0]
    else:
        color = ""

    # 5. Combined stock check (current qty in cart + requested qty)
    cart_data = request.session.get("cart", {})
    key = make_cart_key(product.id, size, color)
    existing_entry = parse_cart_entry(key, cart_data.get(key))
    current_qty = existing_entry["quantity"] if existing_entry else 0

    if current_qty >= product.stock:
        err = f"You already have all available pieces ({product.stock}) in your shopping bag."
        if is_ajax:
            return JsonResponse({"success": False, "error": err}, status=400)
        messages.error(request, err)
        return redirect("cart")

    if current_qty + quantity > product.stock:
        remaining = product.stock - current_qty
        err = f"Cannot add {quantity} more pieces. Only {remaining} additional piece(s) available in stock."
        if is_ajax:
            return JsonResponse({"success": False, "error": err}, status=400)
        messages.error(request, err)
        return redirect("cart")

    # 6. Add to session cart
    key, new_qty = add_item_to_cart(request, product, quantity=quantity, size=size, color=color)

    # 7. Success message & JSON response
    variant_details = []
    if size:
        variant_details.append(f"Size: {size}")
    if color:
        variant_details.append(f"Colour: {color}")
    variant_suffix = f" ({', '.join(variant_details)})" if variant_details else ""
    success_msg = f"Added {quantity} × {product.name}{variant_suffix} to your shopping bag."

    if is_ajax:
        _, cart_total, cart_count = get_cart_items_and_totals(request, women_only=True)
        return JsonResponse({
            "success": True,
            "message": success_msg,
            "product_name": product.name,
            "quantity": quantity,
            "size": size,
            "color": color,
            "cart_count": cart_count,
            "cart_total": float(cart_total),
        })

    if request.POST.get("buy_now") == "1":
        return redirect("checkout")

    messages.success(request, success_msg)
    return redirect("cart")


# =========================================================
# CART
# =========================================================

def cart(request):
    cart_items, cart_total, cart_count = get_cart_items_and_totals(request, women_only=True)

    return render(
        request,
        "store/cart.html",
        {
            "cart_items": cart_items,
            "cart_total": cart_total,
            "cart_count": cart_count,
        }
    )


# =========================================================
# UPDATE CART
# =========================================================

@require_POST
def update_cart(request, item_key):
    action = request.POST.get("action", "").strip()
    explicit_qty = None
    is_ajax = request.headers.get("x-requested-with") == "XMLHttpRequest" or request.POST.get("ajax") == "1"

    if not action and "quantity" in request.POST:
        try:
            explicit_qty = int(request.POST.get("quantity", 1))
        except (ValueError, TypeError):
            if is_ajax:
                return JsonResponse({"success": False, "error": "Please enter a valid quantity."}, status=400)
            messages.error(request, "Please enter a valid quantity.")
            return redirect("cart")

    ok, err = update_cart_item(
        request,
        str(item_key),
        action=action,
        explicit_quantity=explicit_qty,
    )
    if not ok and err and not is_ajax:
        messages.error(request, err)

    if is_ajax:
        cart_items, cart_total, cart_count = get_cart_items_and_totals(request, women_only=True)
        updated_item = next((item for item in cart_items if item["key"] == str(item_key)), None)
        return JsonResponse({
            "success": ok,
            "error": err if not ok else "",
            "item_key": str(item_key),
            "item_quantity": updated_item["quantity"] if updated_item else 0,
            "item_stock": updated_item["product"].stock if updated_item else 0,
            "item_total": float(updated_item["item_total"]) if updated_item else 0,
            "cart_total": float(cart_total),
            "cart_count": cart_count,
            "item_removed": updated_item is None,
            "cart_empty": len(cart_items) == 0,
        })

    return redirect("cart")


# =========================================================
# REMOVE FROM CART
# =========================================================

@require_POST
def remove_from_cart(request, item_key):
    is_ajax = request.headers.get("x-requested-with") == "XMLHttpRequest" or request.POST.get("ajax") == "1"
    removed = remove_cart_item(request, str(item_key))

    if is_ajax:
        cart_items, cart_total, cart_count = get_cart_items_and_totals(request, women_only=True)
        return JsonResponse({
            "success": removed,
            "item_key": str(item_key),
            "cart_total": float(cart_total),
            "cart_count": cart_count,
            "cart_empty": len(cart_items) == 0,
        })

    return redirect("cart")


# =========================================================
# CHECKOUT
# =========================================================

def checkout(request):
    cart_items, cart_total, _ = get_cart_items_and_totals(request)

    if not cart_items:
        messages.warning(request, "Your shopping bag is empty.")
        return redirect("cart")

    saved_addresses = []
    saved_addresses_json = {}
    initial = {
        "full_name": "",
        "email": "",
        "phone": "",
        "address": "",
        "city": "",
        "state": "",
        "postal_code": "",
    }

    if request.user.is_authenticated:
        saved_addresses = CustomerAddress.objects.filter(
            user=request.user
        )
        saved_addresses_json = {
            str(addr.id): {
                "full_name": addr.full_name,
                "phone": addr.phone,
                "address": addr.address_line1,
                "city": addr.city,
                "state": addr.state,
                "postal_code": addr.postal_code,
            }
            for addr in saved_addresses
        }

        initial["full_name"] = request.user.get_full_name() or request.user.username
        initial["email"] = request.user.email or ""

        profile, _ = CustomerProfile.objects.get_or_create(
            user=request.user
        )
        initial["phone"] = profile.phone or ""

        default_address = saved_addresses.filter(
            is_default=True
        ).first()

        if default_address:
            initial.update({
                "address": default_address.address_line1 or "",
                "city": default_address.city or "",
                "state": default_address.state or "",
                "postal_code": default_address.postal_code or "",
            })

    if request.method == "POST":
        full_name = request.POST.get("full_name", "").strip()
        email = request.POST.get("email", "").strip()
        phone = request.POST.get("phone", "").strip()
        address = request.POST.get("address", "").strip()
        city = request.POST.get("city", "").strip()
        state = request.POST.get("state", "").strip()
        postal_code = request.POST.get("postal_code", "").strip()
        notes = request.POST.get("notes", "").strip()
        payment_method = request.POST.get("payment_method", "COD").strip().upper()

        errors = []

        if not full_name:
            errors.append("Please enter your full name.")

        try:
            validate_email(email)
        except ValidationError:
            errors.append("Please enter a valid email address.")

        if not phone.isdigit() or len(phone) != 10:
            errors.append("Please enter a valid 10-digit phone number.")

        if not address:
            errors.append("Please enter your delivery address.")

        if not city:
            errors.append("Please enter your city.")

        if not state:
            errors.append("Please enter your state.")

        if not postal_code.isdigit() or len(postal_code) != 6:
            errors.append("Please enter a valid 6-digit PIN code.")

        if errors:
            for error in errors:
                messages.error(request, error)

            return render(
                request,
                "store/checkout.html",
                {
                    "cart_items": cart_items,
                    "cart_total": cart_total,
                    "saved_addresses": saved_addresses,
                    "saved_addresses_json": saved_addresses_json,
                    "initial": initial,
                }
            )

        try:
            order = create_order_atomic(
                user=request.user,
                cart_items=cart_items,
                full_name=full_name,
                email=email,
                phone=phone,
                address=address,
                city=city,
                state=state,
                postal_code=postal_code,
                notes=notes,
                payment_method=payment_method,
                save_address=(request.POST.get("save_address") == "yes"),
            )
        except ValueError as error:
            messages.error(request, str(error))
            return redirect("cart")

        recent_orders = request.session.get("recent_orders", [])
        if order.id not in recent_orders:
            recent_orders.append(order.id)
        request.session["recent_orders"] = recent_orders[-20:]
        request.session["cart"] = {}
        request.session.modified = True

        return redirect("order_success", order_id=order.id)

    return render(
        request,
        "store/checkout.html",
        {
            "cart_items": cart_items,
            "cart_total": cart_total,
            "saved_addresses": saved_addresses,
            "saved_addresses_json": saved_addresses_json,
            "initial": initial,
        }
    )

# =========================================================
# ORDER CONFIRMATION, TRACKING, CANCELLATION & RETURNS
# =========================================================

def order_success(request, order_id):
    order = get_object_or_404(
        Order.objects.prefetch_related("items"),
        id=order_id
    )
    if not user_can_access_order(request, order):
        raise Http404("Order not found.")

    return render(
        request,
        "store/order_success.html",
        {"order": order}
    )


def order_detail(request, order_id):
    order = get_object_or_404(
        Order.objects.prefetch_related("items__product", "return_requests__order_item"),
        id=order_id,
    )
    if not user_can_access_order(request, order):
        raise Http404("Order not found.")

    order_items_with_returnable = []
    for item in order.items.all():
        returnable_qty = get_returnable_quantity(item)
        order_items_with_returnable.append({
            "item": item,
            "returnable_qty": returnable_qty,
        })

    return render(
        request,
        "store/order_detail.html",
        {
            "order": order,
            "order_items": order_items_with_returnable,
            "return_requests": order.return_requests.all(),
            "reason_choices": ReturnRequest.REASON_CHOICES,
            "type_choices": ReturnRequest.TYPE_CHOICES,
        },
    )


def track_order_public(request):
    """
    Public order tracking lookup with rate limiting, input validation,
    and privacy protection. Matches Order ID + either Phone or Email.
    """
    order = None
    searched = False
    error_msg = None

    # Session-based rate limiting (max 15 lookups per 5-minute sliding window)
    now_ts = timezone.now().timestamp()
    lookup_history = request.session.get("tracking_lookups", [])
    lookup_history = [ts for ts in lookup_history if now_ts - ts < 300]
    request.session["tracking_lookups"] = lookup_history

    order_id_input = request.GET.get("order_id", "").strip()
    contact_input = request.GET.get("contact", "").strip()

    if order_id_input or contact_input:
        searched = True
        if len(lookup_history) >= 15:
            error_msg = "Too many tracking lookups. Please wait a few moments before trying again."
        elif not order_id_input or not contact_input:
            error_msg = "Please provide both your Order Reference Number and registered Email or Phone."
        else:
            clean_id_str = "".join(filter(str.isdigit, order_id_input))
            if not clean_id_str:
                error_msg = "Invalid Order Reference Number format."
            else:
                clean_id = int(clean_id_str)
                clean_contact = contact_input.strip()
                matched = Order.objects.prefetch_related("items").filter(
                    id=clean_id
                ).filter(
                    Q(email__iexact=clean_contact) | Q(phone=clean_contact)
                ).first()

                if matched:
                    order = matched
                    lookup_history.append(now_ts)
                    request.session["tracking_lookups"] = lookup_history
                    request.session.modified = True
                else:
                    error_msg = f"No order found for Reference #{clean_id} with the provided contact information. Please double check and try again."

    return render(
        request,
        "store/order_track.html",
        {
            "order": order,
            "searched": searched,
            "error_msg": error_msg,
            "order_id_input": order_id_input,
            "contact_input": contact_input,
        },
    )


@require_POST
def cancel_order(request, order_id):
    order = get_object_or_404(Order, id=order_id)
    if not user_can_access_order(request, order):
        raise Http404("Order not found.")

    reason = request.POST.get("cancel_reason", "").strip()
    try:
        cancel_order_atomic(order, reason=reason)
        messages.success(
            request,
            f"Order #{order.id} has been cancelled and product stock has been restored.",
        )
    except ValueError as error:
        messages.error(request, str(error))

    return redirect("order_detail", order_id=order.id)


@require_POST
def request_return(request, order_id):
    order = get_object_or_404(Order.objects.prefetch_related("items"), id=order_id)
    if not user_can_access_order(request, order):
        raise Http404("Order not found.")

    order_item_id = request.POST.get("order_item_id")
    order_item = get_object_or_404(OrderItem, id=order_item_id, order=order)

    request_type = request.POST.get("request_type", "return").strip()
    reason = request.POST.get("reason", "other").strip()
    details = request.POST.get("details", "").strip()
    exchange_size = request.POST.get("exchange_size", "").strip()
    exchange_color = request.POST.get("exchange_color", "").strip()

    try:
        quantity = int(request.POST.get("quantity", 1))
    except (ValueError, TypeError):
        quantity = 1

    try:
        return_req = create_return_request_atomic(
            order=order,
            order_item=order_item,
            user=request.user,
            request_type=request_type,
            reason=reason,
            quantity=quantity,
            details=details,
            exchange_size=exchange_size,
            exchange_color=exchange_color,
        )
        messages.success(
            request,
            f"Return/Exchange request #{return_req.id} submitted for {order_item.product_name}.",
        )
    except ValueError as error:
        messages.error(request, str(error))

    return redirect("order_detail", order_id=order.id)


# =========================================================
# WISHLIST
# =========================================================

def wishlist_view(request):
    product_ids = get_wishlist_product_ids(request)
    products = Product.objects.select_related("category").filter(id__in=product_ids)
    return render(
        request,
        "store/wishlist.html",
        {"products": products},
    )


@require_POST
def toggle_wishlist(request, product_id):
    product = get_object_or_404(Product, id=product_id)
    wishlisted, count = toggle_wishlist_item(request, product)

    if request.headers.get("x-requested-with") == "XMLHttpRequest" or "application/json" in request.headers.get("Accept", ""):
        return JsonResponse({
            "status": "success",
            "product_id": product.id,
            "wishlisted": wishlisted,
            "wishlist_count": count,
        })

    next_url = request.POST.get("next") or request.META.get("HTTP_REFERER") or "/wishlist/"
    if not next_url.startswith("/") or next_url.startswith("//"):
        next_url = "/wishlist/"
    return redirect(next_url)


# =========================================================
# CUSTOMER REGISTRATION
# =========================================================

def register(request):
    if request.user.is_authenticated:
        return redirect("account")

    if request.method == "POST":
        full_name = request.POST.get("full_name", "").strip()
        email = request.POST.get("email", "").strip().lower()
        password = request.POST.get("password", "")
        confirm_password = request.POST.get("confirm_password", "")

        if not full_name or not email or not password:
            messages.error(request, "Please complete all required fields.")

        elif User.objects.filter(username=email).exists():
            messages.error(request, "An account with this email already exists.")

        elif password != confirm_password:
            messages.error(request, "Passwords do not match.")

        else:
            try:
                validate_password(password)

                user = User.objects.create_user(
                    username=email,
                    email=email,
                    password=password,
                    first_name=full_name,
                )

                messages.success(
                    request,
                    "Your VASTRAM account has been created. Please log in."
                )
                return redirect("login")

            except ValidationError as error:
                for message in error.messages:
                    messages.error(request, message)

    return render(request, "store/register.html", _auth_page_context())


# =========================================================
# CUSTOMER LOGIN
# =========================================================

def _auth_page_context(next_url=""):
    """Provide safe auth UI configuration flags without exposing secrets."""
    google_client_id = (getattr(settings, "GOOGLE_CLIENT_ID", "") or "").strip()
    whatsapp_enabled = bool(getattr(settings, "WHATSAPP_AUTH_ENABLED", False))
    return {
        "next": next_url,
        "google_client_id": google_client_id,
        "google_signin_enabled": bool(google_client_id),
        "whatsapp_signin_enabled": whatsapp_enabled,
    }


def customer_login(request):
    if request.user.is_authenticated:
        return redirect("account")

    if request.method == "POST":
        email = request.POST.get("email", "").strip().lower()
        password = request.POST.get("password", "")

        user = authenticate(
            request,
            username=email,
            password=password,
        )

        if user is not None:
            login(request, user)
            sync_session_wishlist_to_user(request, user)

            next_url = request.POST.get("next", "")
            if next_url and next_url.startswith("/") and not next_url.startswith("//"):
                return redirect(next_url)

            return redirect("account")

        messages.error(request, "Invalid email or password.")

    return render(
        request,
        "store/login.html",
        _auth_page_context(next_url=request.GET.get("next", "")),
    )


# =========================================================
# CUSTOMER LOGOUT
# =========================================================

@login_required
def customer_logout(request):
    if request.method == "POST":
        logout(request)
        messages.success(request, "You have been logged out successfully.")
        return redirect("home")

    return redirect("account")


# =========================================================
# CUSTOMER ACCOUNT & ORDER HISTORY
# =========================================================

@login_required
def account(request):
    orders = (
        Order.objects
        .filter(user=request.user)
        .prefetch_related("items", "return_requests")
        .order_by("-id")
    )

    addresses = CustomerAddress.objects.filter(
        user=request.user
    ).order_by("-is_default", "-id")

    profile, _ = CustomerProfile.objects.get_or_create(user=request.user)

    return_requests = (
        ReturnRequest.objects
        .filter(user=request.user)
        .select_related("order", "order_item")
        .order_by("-created_at")
    )

    wishlist_items = (
        WishlistItem.objects
        .filter(user=request.user)
        .select_related("product", "product__category")
    )

    return render(
        request,
        "store/account.html",
        {
            "orders": orders,
            "addresses": addresses,
            "profile": profile,
            "return_requests": return_requests,
            "wishlist_items": wishlist_items,
        }
    )


@login_required
@require_POST
def update_profile(request):
    full_name = request.POST.get("full_name", "").strip()
    phone = request.POST.get("phone", "").strip()

    if full_name:
        request.user.first_name = full_name
        request.user.save(update_fields=["first_name"])

    if phone and (not phone.isdigit() or len(phone) != 10):
        messages.error(request, "Please enter a valid 10-digit phone number.")
        return redirect("account")

    profile, _ = CustomerProfile.objects.get_or_create(user=request.user)
    profile.phone = phone
    profile.save(update_fields=["phone"])
    messages.success(request, "Your profile details have been updated.")
    return redirect("account")


@login_required
@require_POST
def add_address(request):
    full_name = request.POST.get("full_name", "").strip()
    phone = request.POST.get("phone", "").strip()
    address_line1 = request.POST.get("address_line1", "").strip()
    address_line2 = request.POST.get("address_line2", "").strip()
    city = request.POST.get("city", "").strip()
    state = request.POST.get("state", "").strip()
    postal_code = request.POST.get("postal_code", "").strip()
    is_default = request.POST.get("is_default") == "yes"

    if not full_name or not address_line1 or not city or not state:
        messages.error(request, "Please fill in all required address fields.")
        return redirect("account")

    if not phone.isdigit() or len(phone) != 10:
        messages.error(request, "Please enter a valid 10-digit phone number.")
        return redirect("account")

    if not postal_code.isdigit() or len(postal_code) != 6:
        messages.error(request, "Please enter a valid 6-digit PIN code.")
        return redirect("account")

    if is_default:
        CustomerAddress.objects.filter(user=request.user, is_default=True).update(is_default=False)

    CustomerAddress.objects.create(
        user=request.user,
        full_name=full_name,
        phone=phone,
        address_line1=address_line1,
        address_line2=address_line2,
        city=city,
        state=state,
        postal_code=postal_code,
        country="India",
        is_default=is_default,
    )
    messages.success(request, "New delivery address saved.")
    return redirect("account")


@login_required
@require_POST
def delete_address(request, address_id):
    address = get_object_or_404(CustomerAddress, id=address_id, user=request.user)
    address.delete()
    messages.success(request, "Address removed.")
    return redirect("account")


@login_required
@require_POST
def set_default_address(request, address_id):
    address = get_object_or_404(CustomerAddress, id=address_id, user=request.user)
    CustomerAddress.objects.filter(user=request.user, is_default=True).update(is_default=False)
    address.is_default = True
    address.save(update_fields=["is_default"])
    messages.success(request, "Default delivery address updated.")
    return redirect("account")


# =========================================================
# GOOGLE GMAIL SIGN-IN & CONNECT (GIS OAUTH2 VERIFICATION)
# =========================================================

def verify_google_id_token(token: str) -> dict | None:
    """
    Safely verifies a Google OAuth2/GIS ID token with Google's tokeninfo API.

    Security invariants enforced:
    1. GOOGLE_CLIENT_ID must be configured and non-empty in settings. Audience check is never skipped.
    2. Token must be a non-empty string.
    3. Remote endpoint must return HTTP 200 with a valid JSON dictionary.
    4. Payload must not be a list, scalar, or contain error indicators.
    5. Token audience ('aud') must exactly match settings.GOOGLE_CLIENT_ID without modification.
    6. Token issuer ('iss') must be 'accounts.google.com' or 'https://accounts.google.com'.
    7. Token expiration ('exp') must be present and represent a timestamp in the future.
    8. Token 'email' must be present, non-empty, and well-formed.
    9. Token 'email_verified' must be explicitly True (or string 'true' / '1').

    Returns the verified token payload dictionary on success; returns None on any failure.
    """
    # 1. Mandatory GOOGLE_CLIENT_ID configuration check (never skip audience verification)
    configured_client_id = getattr(settings, "GOOGLE_CLIENT_ID", "")
    if not configured_client_id or not isinstance(configured_client_id, str) or not configured_client_id.strip():
        return None

    # 2. Token input presence and type validation
    if not token or not isinstance(token, str):
        return None

    cleaned_token = token.strip()
    if not cleaned_token:
        return None

    # 3. Call Google tokeninfo API safely with network timeout
    try:
        verify_url = f"https://oauth2.googleapis.com/tokeninfo?id_token={urllib.parse.quote(cleaned_token)}"
        req = urllib.request.Request(
            verify_url,
            headers={"User-Agent": "VastramStudios-Auth/1.0"}
        )
        with urllib.request.urlopen(req, timeout=5) as response:
            if getattr(response, "status", None) != 200:
                return None
            body = response.read().decode("utf-8")
            payload = json.loads(body)
    except Exception:
        # Any network error, timeout, HTTP 400/401/500, or JSON decode error fails securely
        return None

    # 4. Ensure payload is strictly a dictionary and contains no error flags
    if not isinstance(payload, dict):
        return None
    if "error" in payload or "error_description" in payload:
        return None

    # 5. Exact audience verification without modifying either value
    token_aud = payload.get("aud")
    if token_aud != configured_client_id:
        return None

    # 6. Issuer verification
    issuer = payload.get("iss")
    if issuer not in ("accounts.google.com", "https://accounts.google.com"):
        return None

    # 7. Expiration verification (presence and future validity)
    exp_val = payload.get("exp")
    if exp_val is None:
        return None
    try:
        exp_timestamp = int(exp_val)
        if exp_timestamp < time.time():
            return None
    except (ValueError, TypeError):
        return None

    # 8. Email format and presence
    email = payload.get("email")
    if not email or not isinstance(email, str):
        return None
    email = email.strip().lower()
    if not email or "@" not in email or email.startswith("@") or email.endswith("@"):
        return None

    # 9. Email verification flag check
    email_verified = payload.get("email_verified")
    if email_verified is not True and str(email_verified).lower() not in ("true", "1"):
        return None

    return payload


def google_login(request):
    if request.user.is_authenticated:
        return redirect("account")

    if request.method == "POST":
        # 1. Mandatory configuration gate: Reject if GOOGLE_CLIENT_ID is not configured
        configured_client_id = getattr(settings, "GOOGLE_CLIENT_ID", "")
        if not configured_client_id or not isinstance(configured_client_id, str) or not configured_client_id.strip():
            messages.error(
                request,
                "Google sign-in is not configured on this server. Please sign in with your email and password.",
            )
            return redirect("login")

        token = request.POST.get("credential") or request.POST.get("id_token")

        # 2. Hard Gate: Token must be present. Never fall back to raw unverified POST["email"].
        if not token:
            messages.error(
                request,
                "Google sign-in token is missing. Please authenticate through Google.",
            )
            return redirect("login")

        # 3. Cryptographic token verification
        payload = verify_google_id_token(token)
        if not payload:
            messages.error(
                request,
                "Google authentication failed or session expired. Please try again.",
            )
            return redirect("login")

        # 4. Verified claims extracted strictly from Google's validated payload
        email = payload.get("email", "").strip().lower()

        # Safely validate Google's optional name fields as strings before strip()
        raw_name = payload.get("name")
        if not isinstance(raw_name, str):
            raw_name = payload.get("given_name")
        if not isinstance(raw_name, str):
            raw_name = ""
        full_name = raw_name.strip()

        # 5. User lookup or safe registration
        # Preserves all existing customer and administrator permissions, groups, and flags
        user = (
            User.objects.filter(email__iexact=email).first()
            or User.objects.filter(username__iexact=email).first()
        )
        if not user:
            first_name = full_name or email.split("@")[0].capitalize()
            user = User.objects.create_user(
                username=email,
                email=email,
                password=secrets.token_urlsafe(24),
                first_name=first_name,
            )
            CustomerProfile.objects.get_or_create(user=user)

        # 6. Active status check
        if not user.is_active:
            messages.error(request, "This account is inactive. Please contact customer care.")
            return redirect("login")

        login(request, user, backend="django.contrib.auth.backends.ModelBackend")
        sync_session_wishlist_to_user(request, user)
        messages.success(request, f"Connected with Google ({email}) successfully!")

        next_url = request.POST.get("next") or request.GET.get("next") or "/account/"
        if not next_url.startswith("/") or next_url.startswith("//"):
            next_url = "/account/"
        return redirect(next_url)

    return redirect("login")


# =========================================================
# WHATSAPP CONNECT & LOGIN (SECURE HMAC OTP VERIFICATION)
# =========================================================

def normalize_indian_phone(phone_str: str) -> str | None:
    """
    Normalizes a mobile number to 91XXXXXXXXXX format.
    Accepts 10 digits starting with 6-9, or 11 digits starting with 0, or 12 digits starting with 91.
    Returns normalized 12-digit string on success, or None if invalid.
    """
    digits = re.sub(r"\D", "", phone_str or "")
    if len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]

    # Must be exactly 10 digits starting with 6, 7, 8, or 9
    if len(digits) == 10 and digits[0] in "6789":
        return "91" + digits
    return None


def compute_otp_hmac(phone: str, otp: str) -> str:
    """Computes a cryptographically secure HMAC-SHA256 hash of the phone and OTP."""
    key = settings.SECRET_KEY.encode("utf-8")
    msg = f"{phone}:{otp}".encode("utf-8")
    return hmac.new(key, msg, hashlib.sha256).hexdigest()


def generate_secure_otp() -> str:
    """Generates a cryptographically secure 6-digit numerical OTP string."""
    return str(secrets.SystemRandom().randrange(100000, 1000000))


def whatsapp_login(request):
    if request.user.is_authenticated:
        if request.headers.get("x-requested-with") == "XMLHttpRequest":
            return JsonResponse({"status": "success", "redirect_url": "/account/"})
        return redirect("account")

    if request.method == "POST":
        if not getattr(settings, "WHATSAPP_AUTH_ENABLED", False):
            return JsonResponse({
                "status": "error",
                "message": "WhatsApp OTP sign-in is currently unavailable on this server because no messaging provider is configured. Please sign in with your email and password.",
            }, status=503)

        action = request.POST.get("action", "send_otp")
        phone_input = request.POST.get("phone", "").strip()

        clean_phone = normalize_indian_phone(phone_input)
        if not clean_phone:
            return JsonResponse({
                "status": "error",
                "message": "Please enter a valid 10-digit Indian mobile number.",
            }, status=400)

        now = time.time()

        # =====================================================
        # ACTION 1: SEND OTP
        # =====================================================
        if action == "send_otp":
            session_auth = request.session.get("whatsapp_auth", {})

            # 1. Resend cooldown: 60 seconds
            resend_after = session_auth.get("resend_after", 0)
            if now < resend_after:
                remaining_sec = max(1, int(resend_after - now))
                return JsonResponse({
                    "status": "error",
                    "message": f"Please wait {remaining_sec} seconds before requesting a new code.",
                    "cooldown": remaining_sec,
                }, status=429)

            # 2. Hourly rate limit: max 5 requests per hour per session
            request_history = [
                ts for ts in session_auth.get("request_history", [])
                if now - ts < 3600
            ]
            if len(request_history) >= 5:
                return JsonResponse({
                    "status": "error",
                    "message": "Too many verification requests. Please try again in 1 hour.",
                }, status=429)

            request_history.append(now)

            # 3. Cryptographic OTP generation & HMAC hashing
            otp_code = generate_secure_otp()
            otp_hash = compute_otp_hmac(clean_phone, otp_code)

            # 4. Store hashed credentials and timestamps in session (never plain OTP)
            request.session["whatsapp_auth"] = {
                "phone": clean_phone,
                "otp_hash": otp_hash,
                "expires_at": now + 300,      # 5 minutes validity
                "resend_after": now + 60,     # 60 seconds cooldown
                "failed_attempts": 0,         # Max 5 attempts
                "request_history": request_history,
            }
            request.session.modified = True

            # 4. Check if demo exposure is enabled (Local Dev Only)
            is_demo = getattr(settings, "DEBUG", False) and getattr(settings, "WHATSAPP_DEMO_MODE", False)

            response_data = {
                "status": "success",
                "phone": clean_phone,
                "message": f"Verification code sent to WhatsApp (+{clean_phone}).",
            }

            if is_demo:
                response_data["demo_otp"] = otp_code
                response_data["message"] = f"Verification code sent to WhatsApp (+{clean_phone}). [Demo Mode: {otp_code}]"

            return JsonResponse(response_data)

        # =====================================================
        # ACTION 2: VERIFY OTP
        # =====================================================
        elif action == "verify_otp":
            entered_otp = request.POST.get("otp", "").strip()
            session_auth = request.session.get("whatsapp_auth", {})

            stored_phone = session_auth.get("phone")
            stored_hash = session_auth.get("otp_hash")
            expires_at = session_auth.get("expires_at", 0)
            failed_attempts = session_auth.get("failed_attempts", 0)

            # 1. Verify existence of an active OTP challenge
            if not stored_hash or not stored_phone:
                return JsonResponse({
                    "status": "error",
                    "message": "No active verification code found. Please request a new code.",
                }, status=400)

            # 2. Verify phone number consistency
            if stored_phone != clean_phone:
                return JsonResponse({
                    "status": "error",
                    "message": "Phone number does not match the active verification request.",
                }, status=400)

            # 3. Verify expiration (5 minutes)
            if now > expires_at:
                request.session.pop("whatsapp_auth", None)
                request.session.modified = True
                return JsonResponse({
                    "status": "error",
                    "message": "Verification code has expired. Please request a new code.",
                }, status=400)

            # 4. Constant-time HMAC comparison
            entered_hash = compute_otp_hmac(clean_phone, entered_otp)
            if not hmac.compare_digest(stored_hash, entered_hash):
                failed_attempts += 1
                session_auth["failed_attempts"] = failed_attempts

                # 5. Lockout after 5 failed attempts
                if failed_attempts >= 5:
                    request.session.pop("whatsapp_auth", None)
                    request.session.modified = True
                    return JsonResponse({
                        "status": "error",
                        "message": "Too many incorrect attempts. For security, this code has been cancelled. Please request a new code.",
                    }, status=400)

                request.session["whatsapp_auth"] = session_auth
                request.session.modified = True
                remaining = 5 - failed_attempts
                return JsonResponse({
                    "status": "error",
                    "message": f"Invalid verification code. {remaining} attempt(s) remaining.",
                }, status=400)

            # 6. Success: Clear OTP challenge immediately to prevent reuse
            request.session.pop("whatsapp_auth", None)
            request.session.modified = True

            # 7. Customer account lookup / registration
            profile = CustomerProfile.objects.filter(phone=clean_phone).first()
            if profile:
                user = profile.user
            else:
                username = f"wa_{clean_phone}"
                email = f"{clean_phone}@whatsapp.vastramstudios.com"
                user = User.objects.filter(username=username).first() or User.objects.filter(email=email).first()
                if not user:
                    user = User.objects.create_user(
                        username=username,
                        email=email,
                        password=secrets.token_urlsafe(24),
                        first_name=f"Customer +{clean_phone[-4:]}",
                    )
                CustomerProfile.objects.update_or_create(
                    user=user,
                    defaults={"phone": clean_phone}
                )

            # 8. Check active account status
            if not user.is_active:
                return JsonResponse({
                    "status": "error",
                    "message": "This account is inactive. Please contact support.",
                }, status=403)

            login(request, user, backend="django.contrib.auth.backends.ModelBackend")
            sync_session_wishlist_to_user(request, user)
            messages.success(request, f"Signed in with WhatsApp (+{clean_phone}) successfully!")

            next_url = request.POST.get("next") or "/account/"
            if not next_url.startswith("/") or next_url.startswith("//"):
                next_url = "/account/"

            return JsonResponse({
                "status": "success",
                "redirect_url": next_url,
            })

    return redirect("login")


# =========================================================
# AI FASHION RECOMMENDATION & VOICE SEARCH JSON APIS
# =========================================================

def api_ai_fashion_assistant(request):
    """
    AI Fashion Concierge:
    Processes natural language styling queries (typed or spoken via voice),
    queries the REAL Django Product database, and returns verified available products
    with their real images, prices, discount prices, and URLs.
    Never invents fake products or prices.
    """
    prompt = ""
    if request.method == "POST":
        try:
            body = json.loads(request.body.decode("utf-8")) if request.body else {}
            prompt = body.get("prompt", "")
        except Exception:
            prompt = request.POST.get("prompt", "")
    if not prompt:
        prompt = request.GET.get("q", "") or request.GET.get("prompt", "")

    try:
        limit = min(8, max(1, int(request.GET.get("limit", 4))))
    except (ValueError, TypeError):
        limit = 4

    result = get_ai_fashion_assistant_recommendations(
        prompt=prompt,
        user=request.user,
        session=request.session,
        limit=limit,
    )

    product_cards = []
    for item in result["products"]:
        product_cards.append({
            "id": item.id,
            "name": item.name,
            "price": str(item.price),
            "discount_price": str(item.discount_price) if item.discount_price else None,
            "selling_price": str(item.discount_price or item.price),
            "category": item.category.name if item.category else "",
            "category_slug": item.category.slug if item.category else "",
            "image": item.image,
            "sizes": item.sizes,
            "colors": item.colors,
            "stock": item.stock,
            "url": f"/product/{item.id}/",
        })

    return JsonResponse({
        "status": "success",
        "occasion": result["occasion"],
        "advice": result["advice"],
        "tags": result["tags"],
        "parsed_query": {
            "clean_query": result["parsed_query"].get("clean_query"),
            "detected_occasion": result["parsed_query"].get("detected_occasion"),
            "detected_category": result["parsed_query"].get("detected_category"),
            "detected_color": result["parsed_query"].get("detected_color"),
            "detected_size": result["parsed_query"].get("detected_size"),
            "min_price": str(result["parsed_query"].get("min_price")) if result["parsed_query"].get("min_price") else None,
            "max_price": str(result["parsed_query"].get("max_price")) if result["parsed_query"].get("max_price") else None,
            "sort": result["parsed_query"].get("sort"),
            "intent_summary": result["parsed_query"].get("intent_summary"),
        },
        "count": len(product_cards),
        "products": product_cards,
    })


def api_voice_search_parse(request):
    """
    Parses speech transcripts, extracting commerce intent, and builds the
    destination URL with filters applied.
    """
    transcript = ""
    if request.method == "POST":
        try:
            body = json.loads(request.body.decode("utf-8")) if request.body else {}
            transcript = body.get("transcript", "")
        except Exception:
            transcript = request.POST.get("transcript", "")
    if not transcript:
        transcript = request.GET.get("transcript", "") or request.GET.get("q", "")

    parsed = parse_ai_fashion_query(transcript)

    params = {}
    if parsed.get("raw_query"):
        params["search"] = parsed["raw_query"]
    if parsed.get("sort"):
        params["sort"] = parsed["sort"]

    redirect_url = "/collections/?" + urllib.parse.urlencode(params) if params else "/collections/"

    return JsonResponse({
        "status": "success",
        "transcript": transcript,
        "parsed": {
            "clean_query": parsed.get("clean_query"),
            "detected_occasion": parsed.get("detected_occasion"),
            "detected_category": parsed.get("detected_category"),
            "detected_color": parsed.get("detected_color"),
            "detected_size": parsed.get("detected_size"),
            "min_price": str(parsed.get("min_price")) if parsed.get("min_price") else None,
            "max_price": str(parsed.get("max_price")) if parsed.get("max_price") else None,
            "sort": parsed.get("sort"),
            "intent_summary": parsed.get("intent_summary"),
        },
        "redirect_url": redirect_url,
    })


def api_ai_recommendations(request):
    """
    Returns AI-powered styling pairings for a product or the current user.
    """
    product_id = request.GET.get("product_id")
    product = None
    if product_id:
        try:
            product = Product.objects.filter(id=int(product_id)).first()
        except (ValueError, TypeError):
            pass

    try:
        limit = min(8, max(1, int(request.GET.get("limit", 4))))
    except (ValueError, TypeError):
        limit = 4

    recommendations = get_ai_recommendations(
        product=product,
        user=request.user,
        session=request.session,
        limit=limit,
    )

    data = []
    for item in recommendations:
        data.append({
            "id": item.id,
            "name": item.name,
            "price": str(item.price),
            "discount_price": str(item.discount_price) if item.discount_price else None,
            "selling_price": str(item.discount_price or item.price),
            "category": item.category.name if item.category else "",
            "category_slug": item.category.slug if item.category else "",
            "image": item.image,
            "ai_reason": getattr(item, "ai_reason", "Curated for you by Vastram AI"),
            "ai_badge": getattr(item, "ai_badge", "AI Curated"),
            "url": f"/product/{item.id}/",
            "stock": item.stock,
        })

    return JsonResponse({
        "status": "success",
        "count": len(data),
        "product_id": product.id if product else None,
        "recommendations": data,
    })


@require_POST
def dismiss_festival_greeting(request, slug):
    """Persist festival greeting dismissal in session and cookie so it is not shown repeatedly."""
    dismissed_tokens, token = mark_festival_dismissed(request, slug)
    is_ajax = request.headers.get("x-requested-with") == "XMLHttpRequest"

    if is_ajax:
        response = JsonResponse({
            "success": True,
            "slug": slug,
            "token": token,
        })
    else:
        next_url = request.POST.get("next") or request.META.get("HTTP_REFERER") or "/"
        if not next_url.startswith("/"):
            next_url = "/"
        response = redirect(next_url)

    response.set_cookie(
        FESTIVAL_DISMISS_COOKIE_NAME,
        ",".join(dismissed_tokens),
        max_age=7 * 24 * 60 * 60,
        httponly=False,
        samesite="Lax",
    )
    return response
