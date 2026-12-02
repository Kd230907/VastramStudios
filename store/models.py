
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.templatetags.static import static

from .festivals import (
    get_ist_date,
    get_next_festival_date,
    is_festival_calendar_match,
    validate_festival_gif,
)


class Category(models.Model):
    name = models.CharField(max_length=100)
    slug = models.SlugField(unique=True)
    image = models.URLField(blank=True)
    description = models.TextField(blank=True)

    class Meta:
        verbose_name_plural = "Categories"

    def __str__(self):
        return self.name


class SubCategory(models.Model):
    category = models.ForeignKey(
        Category,
        on_delete=models.CASCADE,
        related_name="subcategories"
    )
    name = models.CharField(max_length=100)
    slug = models.SlugField()

    def __str__(self):
        return f"{self.category.name} - {self.name}"


class Product(models.Model):
    name = models.CharField(max_length=200)
    category = models.ForeignKey(
        Category,
        on_delete=models.CASCADE,
        related_name="products"
    )
    subcategory = models.ForeignKey(
        SubCategory,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="products"
    )
    description = models.TextField()
    price = models.DecimalField(max_digits=10, decimal_places=2)
    discount_price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True
    )
    image = models.URLField()
    image_2 = models.URLField(blank=True)
    image_3 = models.URLField(blank=True)
    sizes = models.CharField(
        max_length=200,
        blank=True,
        help_text="Example: XS,S,M,L,XL"
    )
    colors = models.CharField(
        max_length=200,
        blank=True,
        help_text="Example: Black,White,Beige"
    )
    stock = models.PositiveIntegerField(default=0)
    is_new = models.BooleanField(default=False)
    is_bestseller = models.BooleanField(default=False)
    is_featured = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.name

    @property
    def sizes_list(self):
        return [s.strip() for s in (self.sizes or "").split(",") if s.strip()]

    @property
    def colors_list(self):
        return [c.strip() for c in (self.colors or "").split(",") if c.strip()]

    @property
    def approved_reviews(self):
        return self.reviews.filter(is_approved=True)

    @property
    def average_rating(self):
        approved = self.reviews.filter(is_approved=True)
        if not approved.exists():
            return None
        avg = approved.aggregate(models.Avg("rating"))["rating__avg"]
        return round(avg, 1) if avg is not None else None

    @property
    def reviews_count(self):
        return self.reviews.filter(is_approved=True).count()


# CUSTOMER PROFILE
class CustomerProfile(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="customer_profile"
    )
    phone = models.CharField(max_length=20, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Profile: {self.user}"


# CUSTOMER SAVED ADDRESSES
class CustomerAddress(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="saved_addresses"
    )
    full_name = models.CharField(max_length=150)
    phone = models.CharField(max_length=20)
    address_line1 = models.CharField(
        max_length=255,
        verbose_name="House/Flat, Street, Area"
    )
    address_line2 = models.CharField(
        max_length=255,
        blank=True,
        verbose_name="Landmark (optional)"
    )
    city = models.CharField(max_length=100)
    state = models.CharField(max_length=100)
    postal_code = models.CharField(max_length=10)
    country = models.CharField(max_length=100, default="India")
    is_default = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-is_default", "-created_at"]
        verbose_name_plural = "Customer addresses"

    def __str__(self):
        return f"{self.full_name} - {self.city}"


# CUSTOMER ORDER
class Order(models.Model):
    STATUS_CHOICES = [
        ("pending", "Pending"),
        ("confirmed", "Confirmed"),
        ("shipped", "Shipped"),
        ("delivered", "Delivered"),
        ("cancelled", "Cancelled"),
    ]

    PAYMENT_METHOD_CHOICES = [
        ("COD", "Cash on Delivery"),
        ("UPI", "UPI"),
        ("CARD", "Credit / Debit Card"),
    ]

    PAYMENT_STATUS_CHOICES = [
        ("pending", "Pending"),
        ("paid", "Paid"),
        ("refunded", "Refunded"),
    ]

    # Optional so existing guest orders remain valid.
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="orders"
    )

    full_name = models.CharField(max_length=150)
    email = models.EmailField()
    phone = models.CharField(max_length=20)
    address = models.TextField()
    city = models.CharField(max_length=100)
    state = models.CharField(max_length=100)
    postal_code = models.CharField(max_length=10)
    notes = models.TextField(blank=True)
    payment_method = models.CharField(
        max_length=30,
        choices=PAYMENT_METHOD_CHOICES,
        default="COD",
    )
    payment_status = models.CharField(
        max_length=20,
        choices=PAYMENT_STATUS_CHOICES,
        default="pending",
    )
    subtotal = models.DecimalField(max_digits=10, decimal_places=2)
    shipping_charge = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=0
    )
    total_amount = models.DecimalField(max_digits=10, decimal_places=2)
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="pending"
    )
    cancel_reason = models.CharField(max_length=255, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    delivered_at = models.DateTimeField(null=True, blank=True)
    tracking_number = models.CharField(
        max_length=100,
        blank=True,
        help_text="Courier tracking or AWB number"
    )
    carrier = models.CharField(
        max_length=100,
        blank=True,
        help_text="Courier partner, e.g. Blue Dart, Delhivery, DTDC"
    )
    estimated_delivery = models.DateField(
        null=True,
        blank=True,
        help_text="Estimated date of delivery"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["-created_at"]),
            models.Index(fields=["status"]),
        ]

    def __str__(self):
        return f"Order #{self.pk} - {self.full_name}"

    @property
    def total(self):
        return self.total_amount

    @property
    def can_cancel(self):
        return self.status in ("pending", "confirmed")

    @property
    def can_return(self):
        return self.status == "delivered"

    @property
    def tracking_step(self):
        """Returns 1..4 representing current progress step or -1 if cancelled."""
        if self.status == "cancelled":
            return -1
        step_map = {
            "pending": 1,
            "confirmed": 2,
            "shipped": 3,
            "delivered": 4,
            "returned": 4,
            "refunded": 4,
        }
        return step_map.get(self.status, 1)

    @property
    def masked_email(self):
        if not self.email or "@" not in self.email:
            return "******"
        user_part, domain = self.email.split("@", 1)
        if len(user_part) <= 2:
            masked_user = user_part[0] + "***"
        else:
            masked_user = user_part[0] + "***" + user_part[-1]
        return f"{masked_user}@{domain}"

    @property
    def masked_phone(self):
        if not self.phone or len(self.phone) < 4:
            return "******"
        return f"******{self.phone[-4:]}"


# ORDER ITEMS
class OrderItem(models.Model):
    order = models.ForeignKey(
        Order,
        on_delete=models.CASCADE,
        related_name="items"
    )
    product = models.ForeignKey(
        Product,
        on_delete=models.SET_NULL,
        null=True,
        blank=True
    )
    product_name = models.CharField(max_length=200)
    size = models.CharField(max_length=50, blank=True)
    color = models.CharField(max_length=50, blank=True)
    price = models.DecimalField(max_digits=10, decimal_places=2)
    quantity = models.PositiveIntegerField()

    def __str__(self):
        return f"{self.product_name} x {self.quantity}"

    @property
    def line_total(self):
        return self.price * self.quantity


# RETURN & EXCHANGE REQUESTS
class ReturnRequest(models.Model):
    TYPE_CHOICES = [
        ("return", "Return & Refund"),
        ("exchange", "Size / Color Exchange"),
    ]

    REASON_CHOICES = [
        ("size_issue", "Size / Fit Issue"),
        ("defective", "Damaged or Defective Item"),
        ("wrong_item", "Wrong Item Delivered"),
        ("not_as_expected", "Not as Expected"),
        ("other", "Other"),
    ]

    STATUS_CHOICES = [
        ("requested", "Requested"),
        ("approved", "Approved"),
        ("picked_up", "Picked Up"),
        ("refunded", "Refunded"),
        ("exchanged", "Exchanged"),
        ("rejected", "Rejected"),
    ]

    order = models.ForeignKey(
        Order,
        on_delete=models.CASCADE,
        related_name="return_requests",
    )
    order_item = models.ForeignKey(
        OrderItem,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="return_requests",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="return_requests",
    )
    request_type = models.CharField(
        max_length=20,
        choices=TYPE_CHOICES,
        default="return",
    )
    reason = models.CharField(
        max_length=30,
        choices=REASON_CHOICES,
        default="other",
    )
    quantity = models.PositiveIntegerField(default=1)
    details = models.TextField(blank=True)
    exchange_size = models.CharField(max_length=50, blank=True)
    exchange_color = models.CharField(max_length=50, blank=True)
    refund_amount = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=0,
    )
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="requested",
    )
    admin_note = models.TextField(blank=True)
    restocked = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Return #{self.pk} for Order #{self.order_id} ({self.get_status_display()})"


# CUSTOMER WISHLIST
class WishlistItem(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="wishlist_items",
    )
    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name="wishlisted_by",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("user", "product")
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.user} ♥ {self.product.name}"


# CONTACT & CONCIERGE ENQUIRIES
class ContactMessage(models.Model):
    STATUS_CHOICES = [
        ("new", "New"),
        ("in_progress", "In Progress"),
        ("resolved", "Resolved"),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="contact_messages",
    )
    name = models.CharField(max_length=150)
    email = models.EmailField()
    phone = models.CharField(max_length=20, blank=True)
    subject = models.CharField(max_length=50, blank=True)
    message = models.TextField()
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="new",
    )
    admin_note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Enquiry from {self.name} ({self.get_status_display()})"


# CUSTOMER PRODUCT REVIEWS & RATINGS
class ProductReview(models.Model):
    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name="reviews"
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="product_reviews"
    )
    rating = models.PositiveSmallIntegerField(
        choices=[(i, f"{i} Stars") for i in range(1, 6)],
        help_text="Rating from 1 to 5 stars"
    )
    title = models.CharField(max_length=150, blank=True)
    comment = models.TextField()
    is_verified_purchase = models.BooleanField(default=False)
    is_approved = models.BooleanField(default=False)  # Strictly pending admin approval by default
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        unique_together = ("product", "user")
        indexes = [
            models.Index(fields=["product", "is_approved"]),
            models.Index(fields=["-created_at"]),
        ]

    def __str__(self):
        status = "Approved" if self.is_approved else "Pending"
        return f"{self.rating}★ review by {self.user} for {self.product.name} ({status})"


# FESTIVAL WISHES & ANIMATED GREETINGS
class FestivalGreeting(models.Model):
    DISPLAY_MODE_CHOICES = [
        ("popup", "Luxury Corner Card"),
        ("banner", "Top Festive Banner"),
    ]

    name = models.CharField(max_length=100)
    slug = models.SlugField(unique=True)
    kicker = models.CharField(
        max_length=120,
        default="VASTRAM FESTIVE WISHES",
        help_text="Small luxury eyebrow text displayed above the headline.",
    )
    headline = models.CharField(
        max_length=160,
        help_text="Main greeting title, e.g. Shubh Deepavali",
    )
    message = models.TextField(
        help_text="Festival greeting message with VASTRAM branding.",
    )
    gif_file = models.FileField(
        upload_to="festivals/",
        blank=True,
        null=True,
        validators=[validate_festival_gif],
        help_text="Optional custom animated .gif upload (max 3 MB). Overrides default GIF when set.",
    )
    default_gif_path = models.CharField(
        max_length=255,
        blank=True,
        help_text="Static fallback GIF path under store/static/, e.g. store/images/festivals/diwali.gif",
    )
    cta_text = models.CharField(
        max_length=80,
        blank=True,
        help_text="Optional festive shopping button label, e.g. Shop Festive Couture",
    )
    cta_url = models.CharField(
        max_length=255,
        blank=True,
        help_text="Optional collection link, e.g. /collections/traditional/",
    )
    start_date = models.DateField(
        null=True,
        blank=True,
        help_text="Optional custom start date (Asia/Kolkata). Overrides auto-calendar when set.",
    )
    end_date = models.DateField(
        null=True,
        blank=True,
        help_text="Optional custom end date (Asia/Kolkata). Overrides auto-calendar when set.",
    )
    use_festival_calendar = models.BooleanField(
        default=True,
        help_text="Automatically match Indian festival dates (Asia/Kolkata) when custom start/end dates are blank.",
    )
    display_mode = models.CharField(
        max_length=20,
        choices=DISPLAY_MODE_CHOICES,
        default="popup",
    )
    accent_color = models.CharField(
        max_length=20,
        default="#a66a45",
        help_text="Hex accent colour matching VASTRAM luxury theme.",
    )
    priority = models.PositiveIntegerField(
        default=10,
        help_text="Lower number takes precedence if multiple festivals fall on the same date.",
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["priority", "name"]
        indexes = [
            models.Index(fields=["is_active", "priority"]),
            models.Index(fields=["start_date", "end_date"]),
        ]

    def __str__(self):
        state = "Active" if self.is_active else "Inactive"
        return f"{self.name} ({state})"

    def clean(self):
        super().clean()
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValidationError({"end_date": "End date cannot be earlier than start date."})
        if self.cta_url:
            clean_url = self.cta_url.strip()
            if not (
                clean_url.startswith("/")
                or clean_url.startswith("http://")
                or clean_url.startswith("https://")
            ):
                raise ValidationError({
                    "cta_url": "Shopping banner link must be a relative path (/collections/...) or an http(s) URL."
                })

    @property
    def gif_url(self):
        if self.gif_file:
            try:
                return self.gif_file.url
            except ValueError:
                pass
        if self.default_gif_path:
            return static(self.default_gif_path)
        return ""

    def is_scheduled_for_date(self, ist_date=None):
        target_date = ist_date or get_ist_date()
        if self.start_date or self.end_date:
            if self.start_date and target_date < self.start_date:
                return False
            if self.end_date and target_date > self.end_date:
                return False
            return True
        if self.use_festival_calendar:
            return is_festival_calendar_match(self.slug, target_date)
        return False

    @property
    def schedule_summary(self):
        if self.start_date or self.end_date:
            start_lbl = self.start_date.strftime("%d %b %Y") if self.start_date else "Any"
            end_lbl = self.end_date.strftime("%d %b %Y") if self.end_date else "Any"
            return f"{start_lbl} → {end_lbl} (IST)"
        if self.use_festival_calendar:
            nxt = get_next_festival_date(self.slug)
            if nxt:
                return f"Auto IST ({nxt.strftime('%d %b %Y')})"
            return "Auto IST Calendar"
        return "Unscheduled"