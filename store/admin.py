from django.contrib import admin
from django.utils.html import format_html

from .models import (
    Category,
    ContactMessage,
    CustomerAddress,
    CustomerProfile,
    FestivalGreeting,
    Order,
    OrderItem,
    Product,
    ProductReview,
    ReturnRequest,
    SubCategory,
    WishlistItem,
)


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "slug")
    prepopulated_fields = {"slug": ("name",)}


@admin.register(SubCategory)
class SubCategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "category", "slug")
    list_filter = ("category",)
    prepopulated_fields = {"slug": ("name",)}


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "category",
        "subcategory",
        "price",
        "discount_price",
        "stock",
        "is_new",
        "is_bestseller",
        "is_featured",
    )
    list_filter = (
        "category",
        "subcategory",
        "is_new",
        "is_bestseller",
        "is_featured",
    )
    search_fields = ("name", "description")
    list_editable = ("stock", "is_new", "is_bestseller", "is_featured")


@admin.register(CustomerProfile)
class CustomerProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "phone", "created_at")
    search_fields = ("user__username", "user__email", "user__first_name", "phone")


@admin.register(CustomerAddress)
class CustomerAddressAdmin(admin.ModelAdmin):
    list_display = ("full_name", "user", "city", "state", "postal_code", "is_default")
    list_filter = ("is_default", "state")
    search_fields = ("full_name", "phone", "city", "postal_code", "user__email")


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0
    readonly_fields = ("product_name", "size", "color", "price", "quantity")
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "full_name",
        "email",
        "phone",
        "total_amount",
        "payment_method",
        "payment_status",
        "status",
        "carrier",
        "tracking_number",
        "estimated_delivery",
        "created_at",
    )
    list_filter = ("status", "payment_method", "payment_status", "carrier", "created_at")
    search_fields = ("id", "full_name", "email", "phone", "tracking_number", "carrier")
    readonly_fields = (
        "created_at",
        "updated_at",
        "cancelled_at",
        "delivered_at",
        "subtotal",
        "shipping_charge",
        "total_amount",
    )
    inlines = (OrderItemInline,)
    ordering = ("-created_at",)


@admin.register(OrderItem)
class OrderItemAdmin(admin.ModelAdmin):
    list_display = ("order", "product_name", "size", "color", "price", "quantity")
    search_fields = ("product_name", "order__full_name", "order__email")
    list_filter = ("order__status",)
    readonly_fields = ("order", "product", "product_name", "size", "color", "price", "quantity")

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ReturnRequest)
class ReturnRequestAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "order",
        "order_item",
        "request_type",
        "reason",
        "quantity",
        "refund_amount",
        "status",
        "restocked",
        "created_at",
    )
    list_filter = ("request_type", "status", "reason", "restocked", "created_at")
    search_fields = ("order__id", "order__full_name", "order__email", "details")
    readonly_fields = ("created_at", "updated_at")


@admin.register(WishlistItem)
class WishlistItemAdmin(admin.ModelAdmin):
    list_display = ("user", "product", "created_at")
    search_fields = ("user__email", "product__name")


@admin.register(ContactMessage)
class ContactMessageAdmin(admin.ModelAdmin):
    list_display = ("name", "email", "subject", "status", "created_at")
    list_filter = ("status", "subject", "created_at")
    search_fields = ("name", "email", "phone", "message")
    readonly_fields = ("created_at",)


@admin.register(ProductReview)
class ProductReviewAdmin(admin.ModelAdmin):
    list_display = (
        "product",
        "user",
        "rating",
        "is_verified_purchase",
        "is_approved",
        "created_at",
    )
    list_filter = (
        "is_approved",
        "is_verified_purchase",
        "rating",
        "created_at",
    )
    search_fields = (
        "product__name",
        "user__username",
        "user__email",
        "title",
        "comment",
    )
    actions = ["approve_reviews", "unapprove_reviews"]

    def approve_reviews(self, request, queryset):
        count = queryset.update(is_approved=True)
        self.message_user(
            request,
            f"{count} review(s) approved and published to storefront.",
        )
    approve_reviews.short_description = "Approve and publish selected reviews"

    def unapprove_reviews(self, request, queryset):
        count = queryset.update(is_approved=False)
        self.message_user(
            request,
            f"{count} review(s) set to pending approval.",
        )
    unapprove_reviews.short_description = "Unapprove / hide selected reviews"


@admin.register(FestivalGreeting)
class FestivalGreetingAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "headline",
        "is_active",
        "display_mode",
        "schedule_display",
        "priority",
        "gif_thumbnail",
        "updated_at",
    )
    list_filter = ("is_active", "display_mode", "use_festival_calendar")
    search_fields = ("name", "slug", "headline", "message")
    list_editable = ("is_active", "display_mode", "priority")
    prepopulated_fields = {"slug": ("name",)}
    readonly_fields = ("gif_preview", "schedule_display", "created_at", "updated_at")
    actions = ["activate_greetings", "deactivate_greetings"]
    fieldsets = (
        ("Festival Identity & Branding", {
            "fields": ("name", "slug", "kicker", "headline", "message", "accent_color"),
        }),
        ("Animated GIF Greeting", {
            "fields": ("gif_file", "default_gif_path", "gif_preview"),
            "description": "Upload a custom animated .gif (max 3 MB) or use the built-in Vastram festive GIF.",
        }),
        ("Schedule (Asia/Kolkata - IST)", {
            "fields": ("is_active", "start_date", "end_date", "use_festival_calendar", "schedule_display", "priority", "display_mode"),
            "description": "All scheduling uses India Standard Time (Asia/Kolkata). Leave start/end dates blank to follow the automatic Indian festival calendar.",
        }),
        ("Optional Festive Shopping Banner CTA", {
            "fields": ("cta_text", "cta_url"),
        }),
        ("Timestamps", {
            "fields": ("created_at", "updated_at"),
            "classes": ("collapse",),
        }),
    )

    @admin.display(description="Schedule (IST)")
    def schedule_display(self, obj):
        return obj.schedule_summary

    @admin.display(description="GIF")
    def gif_thumbnail(self, obj):
        url = obj.gif_url
        if not url:
            return "—"
        return format_html(
            '<img src="{}" alt="{}" style="height:36px; width:54px; object-fit:cover; border:1px solid #d8cbbd; border-radius:2px;">',
            url,
            obj.name,
        )

    @admin.display(description="Current GIF Preview")
    def gif_preview(self, obj):
        url = obj.gif_url
        if not url:
            return "No GIF assigned yet."
        return format_html(
            '<img src="{}" alt="{}" style="max-height:140px; border:1px solid #d8cbbd; border-radius:4px; background:#1f1a17;">',
            url,
            obj.name,
        )

    def activate_greetings(self, request, queryset):
        count = queryset.update(is_active=True)
        self.message_user(request, f"{count} festival greeting(s) activated.")
    activate_greetings.short_description = "Activate selected festival greetings"

    def deactivate_greetings(self, request, queryset):
        count = queryset.update(is_active=False)
        self.message_user(request, f"{count} festival greeting(s) deactivated.")
    deactivate_greetings.short_description = "Deactivate selected festival greetings"
