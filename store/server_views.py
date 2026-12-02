from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.db.models import Count, Q, Sum
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET

from .models import (
    Category,
    ContactMessage,
    Order,
    Product,
    ReturnRequest,
)
from .services import (
    WOMEN_CATEGORY_SLUGS,
    process_return_status_atomic,
    update_order_status_atomic,
    user_can_access_order,
)


# =========================================================
# SERVER-SIDE STAFF DASHBOARD
# =========================================================

@staff_member_required
def server_dashboard(request):
    revenue_agg = (
        Order.objects
        .exclude(status="cancelled")
        .aggregate(total=Sum("total_amount"))
    )
    total_revenue = revenue_agg["total"] or Decimal("0.00")

    status_counts = {
        row["status"]: row["count"]
        for row in Order.objects.values("status").annotate(count=Count("id"))
    }

    total_orders = sum(status_counts.values())
    pending_orders = status_counts.get("pending", 0) + status_counts.get("confirmed", 0)
    open_returns_count = ReturnRequest.objects.filter(
        status__in=["requested", "approved", "picked_up"]
    ).count()
    open_enquiries_count = ContactMessage.objects.filter(
        status__in=["new", "in_progress"]
    ).count()
    low_stock_products = Product.objects.select_related("category").filter(stock__lte=5).order_by("stock", "name")

    recent_orders = (
        Order.objects
        .prefetch_related("items")
        .order_by("-created_at")[:8]
    )
    recent_returns = (
        ReturnRequest.objects
        .select_related("order", "order_item")
        .order_by("-created_at")[:6]
    )

    return render(
        request,
        "store/server_dashboard.html",
        {
            "total_revenue": total_revenue,
            "total_orders": total_orders,
            "pending_orders": pending_orders,
            "open_returns_count": open_returns_count,
            "open_enquiries_count": open_enquiries_count,
            "low_stock_products": low_stock_products,
            "recent_orders": recent_orders,
            "recent_returns": recent_returns,
            "status_counts": status_counts,
        },
    )


@staff_member_required
def server_orders(request):
    if request.method == "POST":
        order_id = request.POST.get("order_id")
        new_status = request.POST.get("status", "").strip()
        payment_status = request.POST.get("payment_status", "").strip() or None

        order = get_object_or_404(Order, id=order_id)
        carrier = request.POST.get("carrier", "").strip()
        tracking_number = request.POST.get("tracking_number", "").strip()
        estimated_delivery = request.POST.get("estimated_delivery", "").strip()

        if carrier:
            order.carrier = carrier
        if tracking_number:
            order.tracking_number = tracking_number
        if estimated_delivery:
            try:
                from datetime import datetime
                order.estimated_delivery = datetime.strptime(estimated_delivery, "%Y-%m-%d").date()
            except ValueError:
                pass
        order.save()

        try:
            update_order_status_atomic(order, new_status, payment_status=payment_status)
            messages.success(request, f"Order #{order.id} updated to {new_status.title()}.")
        except ValueError as error:
            messages.error(request, str(error))
        return redirect("server_orders")

    status_filter = request.GET.get("status", "").strip()
    query = request.GET.get("q", "").strip()

    orders = Order.objects.prefetch_related("items", "return_requests").order_by("-created_at")
    if status_filter in dict(Order.STATUS_CHOICES):
        orders = orders.filter(status=status_filter)
    if query:
        q_filter = Q(full_name__icontains=query) | Q(email__icontains=query) | Q(phone__icontains=query)
        if query.isdigit():
            q_filter |= Q(id=int(query))
        orders = orders.filter(q_filter)

    return render(
        request,
        "store/server_orders.html",
        {
            "orders": orders,
            "status_filter": status_filter,
            "query": query,
            "status_choices": Order.STATUS_CHOICES,
            "payment_status_choices": Order.PAYMENT_STATUS_CHOICES,
        },
    )


@staff_member_required
def server_returns(request):
    if request.method == "POST":
        return_id = request.POST.get("return_id")
        new_status = request.POST.get("status", "").strip()
        admin_note = request.POST.get("admin_note", "")
        restock = request.POST.get("restock") == "yes"

        return_req = get_object_or_404(ReturnRequest, id=return_id)
        try:
            process_return_status_atomic(
                return_req,
                new_status,
                admin_note=admin_note,
                restock=restock,
            )
            messages.success(
                request,
                f"Return request #{return_req.id} updated to {new_status.title()}.",
            )
        except ValueError as error:
            messages.error(request, str(error))
        return redirect("server_returns")

    status_filter = request.GET.get("status", "").strip()
    returns = (
        ReturnRequest.objects
        .select_related("order", "order_item", "order_item__product")
        .order_by("-created_at")
    )
    if status_filter in dict(ReturnRequest.STATUS_CHOICES):
        returns = returns.filter(status=status_filter)

    return render(
        request,
        "store/server_returns.html",
        {
            "returns": returns,
            "status_filter": status_filter,
            "status_choices": ReturnRequest.STATUS_CHOICES,
        },
    )


@staff_member_required
def server_products(request):
    categories = Category.objects.filter(slug__in=WOMEN_CATEGORY_SLUGS)

    if request.method == "POST":
        action = request.POST.get("action", "update")
        if action == "create":
            name = request.POST.get("name", "").strip()
            category_id = request.POST.get("category_id")
            price_raw = request.POST.get("price", "").strip()
            discount_raw = request.POST.get("discount_price", "").strip()
            stock_raw = request.POST.get("stock", "0").strip()
            image = request.POST.get("image", "").strip()
            description = request.POST.get("description", "").strip()
            sizes = request.POST.get("sizes", "").strip()
            colors = request.POST.get("colors", "").strip()

            category = Category.objects.filter(id=category_id).first()
            if not name or not category or not price_raw or not image or not description:
                messages.error(request, "Please provide name, category, price, image URL, and description.")
                return redirect("server_products")

            try:
                price = Decimal(price_raw)
                discount_price = Decimal(discount_raw) if discount_raw else None
                stock = max(0, int(stock_raw or 0))
            except (InvalidOperation, ValueError):
                messages.error(request, "Please enter valid numeric price and stock values.")
                return redirect("server_products")

            Product.objects.create(
                name=name,
                category=category,
                price=price,
                discount_price=discount_price,
                stock=stock,
                image=image,
                description=description,
                sizes=sizes,
                colors=colors,
                is_new=request.POST.get("is_new") == "yes",
                is_bestseller=request.POST.get("is_bestseller") == "yes",
            )
            messages.success(request, f"Created product '{name}'.")
            return redirect("server_products")

        product = get_object_or_404(Product, id=request.POST.get("product_id"))
        try:
            product.stock = max(0, int(request.POST.get("stock", product.stock)))
            product.price = Decimal(request.POST.get("price", product.price))
            discount_raw = request.POST.get("discount_price", "").strip()
            product.discount_price = Decimal(discount_raw) if discount_raw else None
            product.save(update_fields=["stock", "price", "discount_price"])
            messages.success(request, f"Updated inventory for '{product.name}'.")
        except (InvalidOperation, ValueError):
            messages.error(request, "Invalid price or stock value.")
        return redirect("server_products")

    products = Product.objects.select_related("category").order_by("stock", "-created_at")
    return render(
        request,
        "store/server_products.html",
        {
            "products": products,
            "categories": categories,
        },
    )


@staff_member_required
def server_enquiries(request):
    if request.method == "POST":
        msg = get_object_or_404(ContactMessage, id=request.POST.get("message_id"))
        new_status = request.POST.get("status", "").strip()
        admin_note = request.POST.get("admin_note", "").strip()
        if new_status in dict(ContactMessage.STATUS_CHOICES):
            msg.status = new_status
        msg.admin_note = admin_note
        msg.save(update_fields=["status", "admin_note"])
        messages.success(request, f"Enquiry #{msg.id} updated.")
        return redirect("server_enquiries")

    enquiries = ContactMessage.objects.all()
    return render(
        request,
        "store/server_enquiries.html",
        {
            "enquiries": enquiries,
            "status_choices": ContactMessage.STATUS_CHOICES,
        },
    )


# =========================================================
# JSON BACKEND APIs
# =========================================================

@require_GET
def api_health(request):
    return JsonResponse({
        "status": "ok",
        "service": "VastramStudios Backend",
        "categories": Category.objects.filter(slug__in=WOMEN_CATEGORY_SLUGS).count(),
        "products": Product.objects.filter(category__slug__in=WOMEN_CATEGORY_SLUGS).count(),
    })


@require_GET
def api_products(request):
    products = Product.objects.select_related("category").filter(
        category__slug__in=WOMEN_CATEGORY_SLUGS
    )
    category_slug = request.GET.get("category", "").strip()
    search = request.GET.get("search", "").strip()

    if category_slug:
        products = products.filter(category__slug=category_slug)
    if search:
        products = products.filter(name__icontains=search)

    data = [
        {
            "id": p.id,
            "name": p.name,
            "category": p.category.name,
            "category_slug": p.category.slug,
            "price": str(p.price),
            "discount_price": str(p.discount_price) if p.discount_price is not None else None,
            "stock": p.stock,
            "sizes": [s.strip() for s in (p.sizes or "").split(",") if s.strip()],
            "colors": [c.strip() for c in (p.colors or "").split(",") if c.strip()],
            "image": p.image,
            "is_new": p.is_new,
            "is_bestseller": p.is_bestseller,
        }
        for p in products
    ]
    return JsonResponse({"count": len(data), "products": data})


@require_GET
def api_order_detail(request, order_id):
    order = get_object_or_404(
        Order.objects.prefetch_related("items", "return_requests"),
        id=order_id,
    )
    if not user_can_access_order(request, order):
        return JsonResponse({"status": "error", "message": "Unauthorized"}, status=403)

    return JsonResponse({
        "id": order.id,
        "status": order.status,
        "status_display": order.get_status_display(),
        "payment_method": order.payment_method,
        "payment_status": order.payment_status,
        "total_amount": str(order.total_amount),
        "can_cancel": order.can_cancel,
        "can_return": order.can_return,
        "created_at": order.created_at.isoformat(),
        "items": [
            {
                "id": item.id,
                "product_id": item.product_id,
                "product_name": item.product_name,
                "size": item.size,
                "color": item.color,
                "price": str(item.price),
                "quantity": item.quantity,
            }
            for item in order.items.all()
        ],
        "return_requests": [
            {
                "id": rr.id,
                "request_type": rr.request_type,
                "reason": rr.reason,
                "quantity": rr.quantity,
                "refund_amount": str(rr.refund_amount),
                "status": rr.status,
                "status_display": rr.get_status_display(),
            }
            for rr in order.return_requests.all()
        ],
    })
