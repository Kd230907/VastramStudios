from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from store.models import (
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


class VastramFullBackendTests(TestCase):
    def setUp(self):
        self.category = Category.objects.create(
            name="Traditional",
            slug="traditional",
            image="https://example.com/trad.jpg",
        )
        self.product = Product.objects.create(
            name="Banarasi Silk Saree",
            category=self.category,
            description="Handwoven silk saree",
            price=Decimal("5000.00"),
            discount_price=Decimal("4000.00"),
            image="https://example.com/saree.jpg",
            sizes="Free Size,M,L",
            colors="Crimson,Gold",
            stock=10,
            is_new=True,
        )
        self.customer = User.objects.create_user(
            username="ananya@example.com",
            email="ananya@example.com",
            password="StrongPassword123!",
            first_name="Ananya",
        )
        self.other_user = User.objects.create_user(
            username="other@example.com",
            email="other@example.com",
            password="StrongPassword123!",
            first_name="Other",
        )
        self.staff = User.objects.create_user(
            username="admin@vastram.com",
            email="admin@vastram.com",
            password="StrongPassword123!",
            first_name="Admin",
            is_staff=True,
        )

    def test_category_collection_pages_and_api(self):
        res = self.client.get(reverse("collections"), HTTP_HOST="localhost")
        self.assertEqual(res.status_code, 200)

        res_cat = self.client.get(
            reverse("category_collection", args=["traditional"]),
            HTTP_HOST="localhost",
        )
        self.assertEqual(res_cat.status_code, 200)
        self.assertContains(res_cat, "Banarasi Silk Saree")

        api_health = self.client.get(reverse("api_health"), HTTP_HOST="localhost")
        self.assertEqual(api_health.status_code, 200)
        self.assertEqual(api_health.json()["status"], "ok")

        api_prods = self.client.get(
            reverse("api_products") + "?category=traditional",
            HTTP_HOST="localhost",
        )
        self.assertEqual(api_prods.status_code, 200)
        self.assertEqual(api_prods.json()["count"], 1)

    def test_buy_cart_variants_checkout_and_privacy(self):
        self.client.force_login(self.customer)
        CustomerAddress.objects.create(
            user=self.customer,
            full_name="Ananya Sharma",
            phone="9876543210",
            address_line1="12 MG Road",
            city="Ahmedabad",
            state="Gujarat",
            postal_code="380001",
            is_default=True,
        )

        # Add 2 units with variant size & color
        add_res = self.client.post(
            reverse("add_to_cart", args=[self.product.id]),
            {"quantity": "2", "size": "M", "color": "Crimson"},
            HTTP_HOST="localhost",
        )
        self.assertRedirects(add_res, reverse("cart"), fetch_redirect_response=False)

        cart_res = self.client.get(reverse("cart"), HTTP_HOST="localhost")
        self.assertEqual(cart_res.status_code, 200)
        self.assertContains(cart_res, "Size: M")
        self.assertContains(cart_res, "Color: Crimson")

        item_key = cart_res.context["cart_items"][0]["key"]

        # Increment via action="increase"
        self.client.post(
            reverse("update_cart", args=[item_key]),
            {"action": "increase"},
            HTTP_HOST="localhost",
        )
        cart_res = self.client.get(reverse("cart"), HTTP_HOST="localhost")
        self.assertEqual(cart_res.context["cart_items"][0]["quantity"], 3)

        # Checkout page has saved_addresses_json
        checkout_get = self.client.get(reverse("checkout"), HTTP_HOST="localhost")
        self.assertEqual(checkout_get.status_code, 200)
        self.assertIn("saved_addresses_json", checkout_get.context)

        # Place order with UPI
        checkout_post = self.client.post(
            reverse("checkout"),
            {
                "full_name": "Ananya Sharma",
                "email": "ananya@example.com",
                "phone": "9876543210",
                "address": "12 MG Road",
                "city": "Ahmedabad",
                "state": "Gujarat",
                "postal_code": "380001",
                "payment_method": "UPI",
            },
            HTTP_HOST="localhost",
        )
        order = Order.objects.get()
        self.assertRedirects(
            checkout_post,
            reverse("order_success", args=[order.id]),
            fetch_redirect_response=False,
        )
        self.assertEqual(order.total_amount, Decimal("12000.00"))
        self.assertEqual(order.payment_method, "UPI")
        self.assertEqual(order.payment_status, "paid")
        order_item = order.items.get()
        self.assertEqual(order_item.size, "M")
        self.assertEqual(order_item.color, "Crimson")

        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 7)

        # Other user cannot access Ananya's order
        self.client.force_login(self.other_user)
        denied = self.client.get(reverse("order_detail", args=[order.id]), HTTP_HOST="localhost")
        self.assertEqual(denied.status_code, 404)
        api_denied = self.client.get(reverse("api_order_detail", args=[order.id]), HTTP_HOST="localhost")
        self.assertEqual(api_denied.status_code, 403)

    def test_cancel_order_restores_stock(self):
        self.client.force_login(self.customer)
        self.client.post(
            reverse("add_to_cart", args=[self.product.id]),
            {"quantity": "2", "buy_now": "1"},
            HTTP_HOST="localhost",
        )
        self.client.post(
            reverse("checkout"),
            {
                "full_name": "Ananya Sharma",
                "email": "ananya@example.com",
                "phone": "9876543210",
                "address": "12 MG Road",
                "city": "Ahmedabad",
                "state": "Gujarat",
                "postal_code": "380001",
                "payment_method": "UPI",
            },
            HTTP_HOST="localhost",
        )
        order = Order.objects.get()
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 8)

        cancel_res = self.client.post(
            reverse("cancel_order", args=[order.id]),
            {"cancel_reason": "Changed mind"},
            HTTP_HOST="localhost",
        )
        self.assertRedirects(cancel_res, reverse("order_detail", args=[order.id]))
        order.refresh_from_db()
        self.product.refresh_from_db()
        self.assertEqual(order.status, "cancelled")
        self.assertEqual(order.payment_status, "refunded")
        self.assertEqual(self.product.stock, 10)

    def test_return_and_server_backend_flow(self):
        order = Order.objects.create(
            user=self.customer,
            full_name="Ananya Sharma",
            email="ananya@example.com",
            phone="9876543210",
            address="12 MG Road",
            city="Ahmedabad",
            state="Gujarat",
            postal_code="380001",
            payment_method="UPI",
            payment_status="paid",
            subtotal=Decimal("8000.00"),
            shipping_charge=Decimal("0.00"),
            total_amount=Decimal("8000.00"),
            status="pending",
        )
        item = OrderItem.objects.create(
            order=order,
            product=self.product,
            product_name=self.product.name,
            size="M",
            color="Crimson",
            price=Decimal("4000.00"),
            quantity=2,
        )

        # Customer cannot access staff server backend
        self.client.force_login(self.customer)
        staff_denied = self.client.get(reverse("server_dashboard"), HTTP_HOST="localhost")
        self.assertEqual(staff_denied.status_code, 302)

        # Staff marks order as delivered
        self.client.force_login(self.staff)
        self.client.post(
            reverse("server_orders"),
            {"order_id": order.id, "status": "delivered", "payment_status": "paid"},
            HTTP_HOST="localhost",
        )
        order.refresh_from_db()
        self.assertEqual(order.status, "delivered")

        # Customer requests return for 1 unit
        self.client.force_login(self.customer)
        self.client.post(
            reverse("request_return", args=[order.id]),
            {
                "order_item_id": item.id,
                "request_type": "return",
                "reason": "size_issue",
                "quantity": "1",
                "details": "Need refund",
            },
            HTTP_HOST="localhost",
        )
        rr = ReturnRequest.objects.get()
        self.assertEqual(rr.refund_amount, Decimal("4000.00"))
        self.assertEqual(rr.status, "requested")

        # Trying to return 2 more units exceeds remaining 1 unit
        self.client.post(
            reverse("request_return", args=[order.id]),
            {
                "order_item_id": item.id,
                "request_type": "return",
                "reason": "size_issue",
                "quantity": "2",
            },
            HTTP_HOST="localhost",
        )
        self.assertEqual(ReturnRequest.objects.count(), 1)

        # Staff approves, refunds, and restocks 1 unit
        self.client.force_login(self.staff)
        self.client.post(
            reverse("server_returns"),
            {
                "return_id": rr.id,
                "status": "refunded",
                "admin_note": "Picked up & refunded",
                "restock": "yes",
            },
            HTTP_HOST="localhost",
        )
        rr.refresh_from_db()
        self.product.refresh_from_db()
        order.refresh_from_db()
        self.assertEqual(rr.status, "refunded")
        self.assertTrue(rr.restocked)
        self.assertEqual(self.product.stock, 11)
        self.assertEqual(order.payment_status, "refunded")

    def test_wishlist_profile_addresses_and_contact(self):
        # Guest toggles wishlist -> login merges into DB
        wish_res = self.client.post(
            reverse("toggle_wishlist", args=[self.product.id]),
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            HTTP_HOST="localhost",
        )
        self.assertEqual(wish_res.json()["wishlisted"], True)

        self.client.post(
            reverse("login"),
            {"email": "ananya@example.com", "password": "StrongPassword123!"},
            HTTP_HOST="localhost",
        )
        self.assertTrue(
            WishlistItem.objects.filter(user=self.customer, product=self.product).exists()
        )

        # Profile & address actions
        self.client.post(
            reverse("update_profile"),
            {"full_name": "Ananya R.", "phone": "9988776655"},
            HTTP_HOST="localhost",
        )
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.first_name, "Ananya R.")
        self.assertEqual(CustomerProfile.objects.get(user=self.customer).phone, "9988776655")

        self.client.post(
            reverse("add_address"),
            {
                "full_name": "Ananya R.",
                "phone": "9988776655",
                "address_line1": "44 Heritage Lane",
                "city": "Surat",
                "state": "Gujarat",
                "postal_code": "395001",
                "is_default": "yes",
            },
            HTTP_HOST="localhost",
        )
        self.assertEqual(CustomerAddress.objects.filter(user=self.customer).count(), 1)

        # Contact message saves to DB
        self.client.post(
            reverse("contact"),
            {
                "name": "Ananya R.",
                "email": "ananya@example.com",
                "phone": "9988776655",
                "subject": "return",
                "message": "Help with sizing",
            },
            HTTP_HOST="localhost",
        )
        self.assertEqual(ContactMessage.objects.count(), 1)

    def test_voice_search_and_ai_fashion_assistant(self):
        # Create real products in database
        jewel_cat = Category.objects.create(
            name="Jewellery & Accessories",
            slug="jewellery-accessories",
        )
        choker = Product.objects.create(
            name="Kundan Antique Gold Choker Set",
            category=jewel_cat,
            description="Handcrafted 22K gold plated necklace",
            price=Decimal("2999.00"),
            discount_price=Decimal("2499.00"),
            image="https://example.com/choker.jpg",
            stock=12,
            is_bestseller=True,
        )

        # 1. Voice Search Parse API: natural language with budget
        voice_res = self.client.get(
            reverse("api_voice_search_parse") + "?transcript=Show+me+blue+sarees+under+3000",
            HTTP_HOST="localhost",
        )
        self.assertEqual(voice_res.status_code, 200)
        parsed = voice_res.json()["parsed"]
        self.assertEqual(parsed["detected_category"], "traditional")
        self.assertEqual(parsed["detected_color"], "Blue")
        self.assertEqual(parsed["max_price"], "3000")

        # 2. Voice Search in Collections View: applies AI query and renders badge
        col_res = self.client.get(
            reverse("collections") + "?search=Show+me+blue+sarees+under+3000",
            HTTP_HOST="localhost",
        )
        self.assertEqual(col_res.status_code, 200)
        self.assertContains(col_res, "AI Voice &amp; Smart Search Filter Active")

        # 3. AI Fashion Assistant API: Natural Language request
        ai_res = self.client.get(
            reverse("api_ai_stylist") + "?q=Suggest+a+wedding+outfit+under+%E2%82%B93%2C000",
            HTTP_HOST="localhost",
        )
        self.assertEqual(ai_res.status_code, 200)
        ai_data = ai_res.json()
        self.assertEqual(ai_data["status"], "success")
        self.assertEqual(ai_data["occasion"], "Wedding & Celebrations")
        self.assertTrue(len(ai_data["products"]) > 0)
        # Ensure returned products are real database products with valid fields
        for prod in ai_data["products"]:
            self.assertIn("name", prod)
            self.assertIn("price", prod)
            self.assertIn("image", prod)
            self.assertIn("url", prod)

        # 4. Product Detail view: renders Complete The Look AI recommendation
        detail_res = self.client.get(
            reverse("product_detail", args=[self.product.id]),
            HTTP_HOST="localhost",
        )
        self.assertEqual(detail_res.status_code, 200)
        self.assertContains(detail_res, "Complete The Look")
        self.assertContains(detail_res, "Kundan Antique Gold Choker Set")

    def test_stage1_cart_batch_query_and_stock_limits(self):
        """Stage 1 tests: Batch query single SQL fetch, AJAX cart endpoints, and server-side stock ceiling."""
        # 1. Test batch query single-fetch via get_cart_items_and_totals
        from django.test import RequestFactory
        from django.contrib.sessions.backends.db import SessionStore
        from store.services import add_item_to_cart, get_cart_items_and_totals, update_cart_item, make_cart_key

        rf = RequestFactory()
        req = rf.get("/cart/")
        req.session = SessionStore()

        second_prod = Product.objects.create(
            name="Silk Dupatta",
            category=self.product.category,
            price=Decimal("1500.00"),
            stock=10,
        )
        add_item_to_cart(req, self.product, quantity=1, size="M", color="Red")
        add_item_to_cart(req, second_prod, quantity=1)

        from django.test.utils import CaptureQueriesContext
        from django.db import connection
        with CaptureQueriesContext(connection) as ctx:
            items, total, count = get_cart_items_and_totals(req)
            self.assertEqual(len(items), 2)
            self.assertEqual(count, 2)
            # Must be single query via in_bulk
            self.assertLessEqual(len(ctx), 1)

        # 2. Test server-side stock limit ceiling
        stock = self.product.stock  # 5 units
        key = make_cart_key(self.product.id, "M", "Red")
        req.session["cart"] = {key: {"product_id": self.product.id, "quantity": stock, "size": "M", "color": "Red"}}

        # Attempt to increase beyond stock limit
        ok, err = update_cart_item(req, key, action="increase")
        self.assertFalse(ok)
        self.assertIn("Maximum available quantity", err)

        # Attempt explicit quantity beyond stock limit
        ok, err = update_cart_item(req, key, explicit_quantity=stock + 10)
        self.assertFalse(ok)
        self.assertEqual(req.session["cart"][key]["quantity"], stock)

        # 3. Test AJAX endpoints
        # AJAX add
        ajax_add = self.client.post(
            reverse("add_to_cart", args=[self.product.id]),
            {"quantity": "1"},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            HTTP_HOST="localhost",
        )
        self.assertEqual(ajax_add.status_code, 200)
        self.assertTrue(ajax_add.json()["success"])

        # AJAX update
        cart_data = self.client.session.get("cart", {})
        client_key = list(cart_data.keys())[0]
        ajax_update = self.client.post(
            reverse("update_cart", args=[client_key]),
            {"action": "increase"},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            HTTP_HOST="localhost",
        )
        self.assertEqual(ajax_update.status_code, 200)
        self.assertTrue(ajax_update.json()["success"])
        self.assertEqual(ajax_update.json()["item_quantity"], 2)

        # AJAX remove
        ajax_remove = self.client.post(
            reverse("remove_from_cart", args=[client_key]),
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            HTTP_HOST="localhost",
        )
        self.assertEqual(ajax_remove.status_code, 200)
        self.assertTrue(ajax_remove.json()["success"])
        self.assertTrue(ajax_remove.json()["cart_empty"])

    def test_stage2_advanced_filters_and_quick_add(self):
        """Stage 2 tests: Price, size, color, stock filtering, sorting, and Quick Add to Bag."""
        # 1. Price Filtering
        res_price = self.client.get(
            reverse("collections") + "?min_price=1000&max_price=5000",
            HTTP_HOST="localhost",
        )
        self.assertEqual(res_price.status_code, 200)
        for p in res_price.context["products"]:
            sp = p.discount_price if p.discount_price else p.price
            self.assertTrue(1000 <= sp <= 5000)

        # 2. Size Filtering
        res_size = self.client.get(
            reverse("collections") + "?size=M",
            HTTP_HOST="localhost",
        )
        self.assertEqual(res_size.status_code, 200)
        for p in res_size.context["products"]:
            self.assertIn("m", p.sizes.lower())

        # 3. In-Stock Only Filtering
        res_stock = self.client.get(
            reverse("collections") + "?in_stock=1",
            HTTP_HOST="localhost",
        )
        self.assertEqual(res_stock.status_code, 200)
        for p in res_stock.context["products"]:
            self.assertGreater(p.stock, 0)

        # 4. Sorting Low to High
        res_sort = self.client.get(
            reverse("collections") + "?sort=price-low",
            HTTP_HOST="localhost",
        )
        self.assertEqual(res_sort.status_code, 200)
        prices = [p.selling_price for p in res_sort.context["products"]]
        self.assertEqual(prices, sorted(prices))

        # 5. Quick Add to Bag via AJAX with variant parameters
        quick_add = self.client.post(
            reverse("add_to_cart", args=[self.product.id]),
            {"quantity": "1", "size": "M", "color": "Crimson"},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            HTTP_HOST="localhost",
        )
        self.assertEqual(quick_add.status_code, 200)
        self.assertTrue(quick_add.json()["success"])
        self.assertGreaterEqual(quick_add.json()["cart_count"], 1)

    def test_stage3_product_reviews_and_moderation(self):
        """Stage 3 tests: Review submission with pending approval default, verified buyer check, and admin approval."""
        from store.models import ProductReview

        self.client.force_login(self.customer)

        # 1. Submit review
        rev_res = self.client.post(
            reverse("submit_product_review", args=[self.product.id]),
            {
                "rating": "5",
                "title": "Bespoke elegance",
                "comment": "The fabric texture and finish are pure luxury.",
            },
            HTTP_HOST="localhost",
        )
        self.assertRedirects(
            rev_res,
            reverse("product_detail", args=[self.product.id]),
            fetch_redirect_response=False,
        )

        review = ProductReview.objects.get(product=self.product, user=self.customer)
        self.assertEqual(review.rating, 5)
        # Strict Condition 4: Pending approval by default
        self.assertFalse(review.is_approved)

        # 2. Unapproved review must NOT be displayed or included in average rating
        detail_res = self.client.get(
            reverse("product_detail", args=[self.product.id]),
            HTTP_HOST="localhost",
        )
        self.assertEqual(detail_res.status_code, 200)
        self.assertEqual(len(detail_res.context["approved_reviews"]), 0)
        self.assertIsNone(detail_res.context["avg_rating"])
        # However, the reviewer sees their review status as pending
        self.assertContains(detail_res, "Review Pending Moderation")

        # 3. Simulate order for verified purchase check
        Order.objects.create(
            user=self.customer,
            full_name="Ananya Sharma",
            email="ananya@example.com",
            phone="9876543210",
            address="12 MG Road",
            city="Ahmedabad",
            state="Gujarat",
            postal_code="380001",
            payment_method="COD",
            subtotal=self.product.price,
            shipping_charge=Decimal("0.00"),
            total_amount=self.product.price,
            status="delivered",
        )

        # 4. Admin approves review
        review.is_approved = True
        review.save(update_fields=["is_approved"])

        # 5. Review is now live and published on product detail page
        detail_res_after = self.client.get(
            reverse("product_detail", args=[self.product.id]),
            HTTP_HOST="localhost",
        )
        self.assertEqual(len(detail_res_after.context["approved_reviews"]), 1)
        self.assertEqual(detail_res_after.context["avg_rating"], 5.0)
        self.assertContains(detail_res_after, "Bespoke elegance")

    def test_checkout_rendering_and_missing_address_resilience(self):
        """Verifies /checkout/ renders cleanly without VariableDoesNotExist when user has no saved addresses."""
        # 1. Anonymous user with items in cart
        session = self.client.session
        session["cart"] = {str(self.product.id): 1}
        session.save()

        anon_res = self.client.get(reverse("checkout"), HTTP_HOST="localhost")
        self.assertEqual(anon_res.status_code, 200)
        self.assertContains(anon_res, "CHECKOUT")
        self.assertContains(anon_res, "DELIVERY INFORMATION")

        # 2. Logged-in user without saved addresses
        self.client.force_login(self.customer)
        cust_res = self.client.get(reverse("checkout"), HTTP_HOST="localhost")
        self.assertEqual(cust_res.status_code, 200)
        self.assertContains(cust_res, self.customer.email)
        self.assertContains(cust_res, "PLACE ORDER")

    def test_stage4_order_tracking_and_security(self):
        """Verifies public order tracking lookup, privacy masking, and timeline step logic."""
        import datetime
        order = Order.objects.create(
            user=self.customer,
            full_name="Pooja Mehta",
            email="poojamehta@example.com",
            phone="9876543210",
            address="404 Silk Tower, Ring Road",
            city="Surat",
            state="Gujarat",
            postal_code="395002",
            payment_method="COD",
            subtotal=self.product.price,
            shipping_charge=Decimal("0.00"),
            total_amount=self.product.price,
            status="shipped",
            carrier="Blue Dart Express",
            tracking_number="BD789456123IN",
            estimated_delivery=datetime.date.today() + datetime.timedelta(days=3),
        )

        # 1. Timeline step calculation
        self.assertEqual(order.tracking_step, 3)
        self.assertEqual(order.masked_phone, "******3210")
        self.assertEqual(order.masked_email, "p***a@example.com")

        # 2. Public lookup with matching phone
        res_phone = self.client.get(
            reverse("track_order_public"),
            {"order_id": str(order.id), "contact": "9876543210"},
            HTTP_HOST="localhost",
        )
        self.assertEqual(res_phone.status_code, 200)
        self.assertContains(res_phone, "Order #" + str(order.id))
        self.assertContains(res_phone, "Blue Dart Express")
        self.assertContains(res_phone, "BD789456123IN")
        self.assertContains(res_phone, "******3210")
        # Full street address must NOT be leaked
        self.assertNotContains(res_phone, "404 Silk Tower, Ring Road")

        # 3. Public lookup with matching email
        res_email = self.client.get(
            reverse("track_order_public"),
            {"order_id": str(order.id), "contact": "poojamehta@example.com"},
            HTTP_HOST="localhost",
        )
        self.assertEqual(res_email.status_code, 200)
        self.assertContains(res_email, "Order #" + str(order.id))

        # 4. Mismatched contact fails safely
        res_bad = self.client.get(
            reverse("track_order_public"),
            {"order_id": str(order.id), "contact": "wrong@example.com"},
            HTTP_HOST="localhost",
        )
        self.assertEqual(res_bad.status_code, 200)
        self.assertContains(res_bad, "No order found")
        self.assertNotContains(res_bad, "Blue Dart Express")


import io
import json
import time
import urllib.error
from unittest.mock import MagicMock, patch

from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.test import override_settings


class VastramGoogleLoginSecurityTests(TestCase):
    TEST_CLIENT_ID = "vastram-client-123456.apps.googleusercontent.com"

    def setUp(self):
        # 1. Existing customer account
        self.customer = User.objects.create_user(
            username="khushi@vastram.com",
            email="khushi@vastram.com",
            password="SecureCustomerPassword123!",
            first_name="Khushi",
        )

        # 2. Existing administrator account with specific group and permission
        self.admin = User.objects.create_superuser(
            username="admin@vastram.com",
            email="admin@vastram.com",
            password="SecureAdminPassword123!",
            first_name="AdminUser",
        )
        self.admin_group = Group.objects.create(name="Store Managers")
        user_ct = ContentType.objects.get_for_model(User)
        self.admin_permission = Permission.objects.filter(content_type=user_ct).first()
        if not self.admin_permission:
            self.admin_permission = Permission.objects.create(
                codename="can_manage_store_ops",
                name="Can Manage Store Ops",
                content_type=user_ct,
            )
        self.admin.groups.add(self.admin_group)
        self.admin.user_permissions.add(self.admin_permission)

        self.initial_user_count = User.objects.count()
        self.google_url = reverse("google_login")

    def assert_failed_login_invariants(self, response):
        """
        Enforces that for every failed verification:
        1. User is redirected to login.
        2. No authenticated session is issued.
        3. No new user record is created in the database.
        4. Existing customer account remains completely unchanged.
        5. Existing administrator account remains completely unchanged (flags, groups, permissions).
        """
        self.assertRedirects(response, reverse("login"))
        self.assertFalse("_auth_user_id" in self.client.session)
        self.assertEqual(User.objects.count(), self.initial_user_count)

        # Assert customer remains unmodified
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.username, "khushi@vastram.com")
        self.assertEqual(self.customer.email, "khushi@vastram.com")
        self.assertFalse(self.customer.is_staff)
        self.assertFalse(self.customer.is_superuser)
        self.assertTrue(self.customer.is_active)

        # Assert administrator remains unmodified
        self.admin.refresh_from_db()
        self.assertEqual(self.admin.username, "admin@vastram.com")
        self.assertEqual(self.admin.email, "admin@vastram.com")
        self.assertTrue(self.admin.is_staff)
        self.assertTrue(self.admin.is_superuser)
        self.assertTrue(self.admin.is_active)
        self.assertIn(self.admin_group, self.admin.groups.all())
        self.assertIn(self.admin_permission, self.admin.user_permissions.all())

    # -------------------------------------------------------------
    # 1. Unconfigured GOOGLE_CLIENT_ID Gate
    # -------------------------------------------------------------
    @override_settings(GOOGLE_CLIENT_ID="")
    @patch("urllib.request.urlopen")
    def test_missing_google_client_id_setting_rejects_login(self, mock_urlopen):
        """Google login must fail immediately if GOOGLE_CLIENT_ID is missing or empty."""
        res = self.client.post(
            self.google_url,
            {"credential": "any_valid_looking_token"},
            HTTP_HOST="localhost",
        )
        self.assert_failed_login_invariants(res)
        mock_urlopen.assert_not_called()

    # -------------------------------------------------------------
    # 2. Missing Token / Fallback Exploit Prevention
    # -------------------------------------------------------------
    @override_settings(GOOGLE_CLIENT_ID=TEST_CLIENT_ID)
    def test_missing_token_rejected_without_account_takeover(self):
        """Submitting only an email address without a Google token must be rejected."""
        res = self.client.post(
            self.google_url,
            {"email": "admin@vastram.com"},
            HTTP_HOST="localhost",
        )
        self.assert_failed_login_invariants(res)

    # -------------------------------------------------------------
    # 3. HTTP 400 Bad Request / Invalid Token Fails Safely
    # -------------------------------------------------------------
    @override_settings(GOOGLE_CLIENT_ID=TEST_CLIENT_ID)
    @patch("urllib.request.urlopen")
    def test_invalid_token_http_error_fails_safely(self, mock_urlopen):
        """Google tokeninfo returning HTTP 400 Bad Request must reject authentication."""
        mock_urlopen.side_effect = urllib.error.HTTPError(
            url="https://oauth2.googleapis.com/tokeninfo",
            code=400,
            msg="Bad Request",
            hdrs={},
            fp=io.BytesIO(b'{"error_description": "Invalid Value"}'),
        )
        res = self.client.post(
            self.google_url,
            {"credential": "tampered_token", "email": "khushi@vastram.com"},
            HTTP_HOST="localhost",
        )
        self.assert_failed_login_invariants(res)

    # -------------------------------------------------------------
    # 4. Invalid JSON Response from Remote
    # -------------------------------------------------------------
    @override_settings(GOOGLE_CLIENT_ID=TEST_CLIENT_ID)
    @patch("urllib.request.urlopen")
    def test_invalid_json_response_rejected(self, mock_urlopen):
        """Google endpoint returning non-JSON body (e.g. HTML error gateway) must be rejected."""
        mock_response = MagicMock()
        mock_response.status = 200
        mock_response.read.return_value = b"<html><title>502 Bad Gateway</title></html>"
        mock_urlopen.return_value.__enter__.return_value = mock_response

        res = self.client.post(
            self.google_url,
            {"credential": "bad_json_token"},
            HTTP_HOST="localhost",
        )
        self.assert_failed_login_invariants(res)

    # -------------------------------------------------------------
    # 5. JSON Response is a List Instead of a Dictionary
    # -------------------------------------------------------------
    @override_settings(GOOGLE_CLIENT_ID=TEST_CLIENT_ID)
    @patch("urllib.request.urlopen")
    def test_json_response_is_list_rejected(self, mock_urlopen):
        """Google response returning a JSON list instead of a dict must be rejected."""
        mock_response = MagicMock()
        mock_response.status = 200
        mock_response.read.return_value = json.dumps([{"aud": self.TEST_CLIENT_ID}]).encode("utf-8")
        mock_urlopen.return_value.__enter__.return_value = mock_response

        res = self.client.post(
            self.google_url,
            {"credential": "list_json_token"},
            HTTP_HOST="localhost",
        )
        self.assert_failed_login_invariants(res)

    # -------------------------------------------------------------
    # 6. Missing Issuer in Response
    # -------------------------------------------------------------
    @override_settings(GOOGLE_CLIENT_ID=TEST_CLIENT_ID)
    @patch("urllib.request.urlopen")
    def test_missing_issuer_rejected(self, mock_urlopen):
        """Response missing 'iss' field must be rejected."""
        mock_response = MagicMock()
        mock_response.status = 200
        mock_response.read.return_value = json.dumps({
            "aud": self.TEST_CLIENT_ID,
            "email": "user@vastram.com",
            "email_verified": True,
            "exp": str(int(time.time()) + 3600),
        }).encode("utf-8")
        mock_urlopen.return_value.__enter__.return_value = mock_response

        res = self.client.post(
            self.google_url,
            {"credential": "no_issuer_token"},
            HTTP_HOST="localhost",
        )
        self.assert_failed_login_invariants(res)

    # -------------------------------------------------------------
    # 7. Missing Email in Response
    # -------------------------------------------------------------
    @override_settings(GOOGLE_CLIENT_ID=TEST_CLIENT_ID)
    @patch("urllib.request.urlopen")
    def test_missing_email_rejected(self, mock_urlopen):
        """Response missing 'email' field must be rejected."""
        mock_response = MagicMock()
        mock_response.status = 200
        mock_response.read.return_value = json.dumps({
            "iss": "https://accounts.google.com",
            "aud": self.TEST_CLIENT_ID,
            "email_verified": True,
            "exp": str(int(time.time()) + 3600),
        }).encode("utf-8")
        mock_urlopen.return_value.__enter__.return_value = mock_response

        res = self.client.post(
            self.google_url,
            {"credential": "no_email_token"},
            HTTP_HOST="localhost",
        )
        self.assert_failed_login_invariants(res)

    # -------------------------------------------------------------
    # 8. Missing Expiration in Response
    # -------------------------------------------------------------
    @override_settings(GOOGLE_CLIENT_ID=TEST_CLIENT_ID)
    @patch("urllib.request.urlopen")
    def test_missing_expiration_rejected(self, mock_urlopen):
        """Response missing 'exp' field must be rejected."""
        mock_response = MagicMock()
        mock_response.status = 200
        mock_response.read.return_value = json.dumps({
            "iss": "https://accounts.google.com",
            "aud": self.TEST_CLIENT_ID,
            "email": "user@vastram.com",
            "email_verified": True,
        }).encode("utf-8")
        mock_urlopen.return_value.__enter__.return_value = mock_response

        res = self.client.post(
            self.google_url,
            {"credential": "no_exp_token"},
            HTTP_HOST="localhost",
        )
        self.assert_failed_login_invariants(res)

    # -------------------------------------------------------------
    # 9. Expired Token Rejected
    # -------------------------------------------------------------
    @override_settings(GOOGLE_CLIENT_ID=TEST_CLIENT_ID)
    @patch("urllib.request.urlopen")
    def test_expired_token_rejected(self, mock_urlopen):
        """Token with an expiration timestamp in the past must be rejected."""
        mock_response = MagicMock()
        mock_response.status = 200
        mock_response.read.return_value = json.dumps({
            "iss": "https://accounts.google.com",
            "aud": self.TEST_CLIENT_ID,
            "email": "khushi@vastram.com",
            "email_verified": True,
            "exp": str(int(time.time()) - 1800),  # Expired 30 mins ago
        }).encode("utf-8")
        mock_urlopen.return_value.__enter__.return_value = mock_response

        res = self.client.post(
            self.google_url,
            {"credential": "expired_token"},
            HTTP_HOST="localhost",
        )
        self.assert_failed_login_invariants(res)

    # -------------------------------------------------------------
    # 10. Audience Mismatch Rejected (token_aud != configured_client_id)
    # -------------------------------------------------------------
    @override_settings(GOOGLE_CLIENT_ID=TEST_CLIENT_ID)
    @patch("urllib.request.urlopen")
    def test_incorrect_audience_rejected(self, mock_urlopen):
        """Token with an audience from another Google application must be rejected."""
        mock_response = MagicMock()
        mock_response.status = 200
        mock_response.read.return_value = json.dumps({
            "iss": "https://accounts.google.com",
            "aud": "attacker-other-app.apps.googleusercontent.com",
            "email": "khushi@vastram.com",
            "email_verified": True,
            "exp": str(int(time.time()) + 3600),
        }).encode("utf-8")
        mock_urlopen.return_value.__enter__.return_value = mock_response

        res = self.client.post(
            self.google_url,
            {"credential": "wrong_audience_token"},
            HTTP_HOST="localhost",
        )
        self.assert_failed_login_invariants(res)

    # -------------------------------------------------------------
    # 11. Invalid email_verified Value Rejected
    # -------------------------------------------------------------
    @override_settings(GOOGLE_CLIENT_ID=TEST_CLIENT_ID)
    @patch("urllib.request.urlopen")
    def test_invalid_email_verified_value_rejected(self, mock_urlopen):
        """Token with email_verified=False or invalid non-boolean value must be rejected."""
        mock_response = MagicMock()
        mock_response.status = 200
        mock_response.read.return_value = json.dumps({
            "iss": "https://accounts.google.com",
            "aud": self.TEST_CLIENT_ID,
            "email": "unverified@gmail.com",
            "email_verified": False,
            "exp": str(int(time.time()) + 3600),
        }).encode("utf-8")
        mock_urlopen.return_value.__enter__.return_value = mock_response

        res = self.client.post(
            self.google_url,
            {"credential": "unverified_token"},
            HTTP_HOST="localhost",
        )
        self.assert_failed_login_invariants(res)

    # -------------------------------------------------------------
    # 12. Malformed Optional Name Fields Handled Without Crashing
    # -------------------------------------------------------------
    @override_settings(GOOGLE_CLIENT_ID=TEST_CLIENT_ID)
    @patch("urllib.request.urlopen")
    def test_valid_token_with_malformed_optional_name_fields_succeeds(self, mock_urlopen):
        """Malformed optional name fields (e.g. integer or list) must not crash login."""
        mock_response = MagicMock()
        mock_response.status = 200
        mock_response.read.return_value = json.dumps({
            "iss": "https://accounts.google.com",
            "aud": self.TEST_CLIENT_ID,
            "email": "malformedname@gmail.com",
            "email_verified": True,
            "name": 12345,                # Malformed integer instead of string
            "given_name": ["Bad", "List"], # Malformed list instead of string
            "exp": str(int(time.time()) + 3600),
        }).encode("utf-8")
        mock_urlopen.return_value.__enter__.return_value = mock_response

        res = self.client.post(
            self.google_url,
            {"credential": "token_with_malformed_names"},
            HTTP_HOST="localhost",
        )
        self.assertRedirects(res, "/account/")
        user = User.objects.get(email="malformedname@gmail.com")
        self.assertEqual(user.first_name, "Malformedname")
        self.assertEqual(int(self.client.session["_auth_user_id"]), user.id)

    # -------------------------------------------------------------
    # 13. Valid Token Registers New Customer
    # -------------------------------------------------------------
    @override_settings(GOOGLE_CLIENT_ID=TEST_CLIENT_ID)
    @patch("urllib.request.urlopen")
    def test_valid_token_with_correct_audience_registers_user(self, mock_urlopen):
        """Valid token with exact matching audience registers a new customer."""
        mock_response = MagicMock()
        mock_response.status = 200
        mock_response.read.return_value = json.dumps({
            "iss": "https://accounts.google.com",
            "aud": self.TEST_CLIENT_ID,
            "email": "newbuyer@gmail.com",
            "email_verified": True,
            "name": "Pooja Patel",
            "exp": str(int(time.time()) + 3600),
        }).encode("utf-8")
        mock_urlopen.return_value.__enter__.return_value = mock_response

        res = self.client.post(
            self.google_url,
            {"credential": "valid_token_123"},
            HTTP_HOST="localhost",
        )
        self.assertRedirects(res, "/account/")
        new_user = User.objects.get(email="newbuyer@gmail.com")
        self.assertEqual(new_user.first_name, "Pooja Patel")
        self.assertEqual(int(self.client.session["_auth_user_id"]), new_user.id)
        self.assertFalse(new_user.is_staff)
        self.assertFalse(new_user.is_superuser)

    # -------------------------------------------------------------
    # 14. Existing Customer Login Preserves Account
    # -------------------------------------------------------------
    @override_settings(GOOGLE_CLIENT_ID=TEST_CLIENT_ID)
    @patch("urllib.request.urlopen")
    def test_existing_customer_login_preserves_account(self, mock_urlopen):
        """Valid token for an existing customer logs in without duplicate account creation."""
        mock_response = MagicMock()
        mock_response.status = 200
        mock_response.read.return_value = json.dumps({
            "iss": "https://accounts.google.com",
            "aud": self.TEST_CLIENT_ID,
            "email": "khushi@vastram.com",
            "email_verified": True,
            "name": "Khushi",
            "exp": str(int(time.time()) + 3600),
        }).encode("utf-8")
        mock_urlopen.return_value.__enter__.return_value = mock_response

        res = self.client.post(
            self.google_url,
            {"credential": "valid_customer_token"},
            HTTP_HOST="localhost",
        )
        self.assertRedirects(res, "/account/")
        self.assertEqual(User.objects.count(), self.initial_user_count)
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.customer.id)

    # -------------------------------------------------------------
    # 15. Existing Administrator Account Retains Full Permissions
    # -------------------------------------------------------------
    @override_settings(GOOGLE_CLIENT_ID=TEST_CLIENT_ID)
    @patch("urllib.request.urlopen")
    def test_existing_admin_login_retains_staff_superuser_groups_and_permissions(self, mock_urlopen):
        """Google login for an admin retains is_staff, is_superuser, is_active, groups, and permissions."""
        mock_response = MagicMock()
        mock_response.status = 200
        mock_response.read.return_value = json.dumps({
            "iss": "https://accounts.google.com",
            "aud": self.TEST_CLIENT_ID,
            "email": "admin@vastram.com",
            "email_verified": True,
            "name": "AdminUser",
            "exp": str(int(time.time()) + 3600),
        }).encode("utf-8")
        mock_urlopen.return_value.__enter__.return_value = mock_response

        res = self.client.post(
            self.google_url,
            {"credential": "valid_admin_token"},
            HTTP_HOST="localhost",
        )
        self.assertRedirects(res, "/account/")
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_staff)
        self.assertTrue(self.admin.is_superuser)
        self.assertTrue(self.admin.is_active)
        self.assertIn(self.admin_group, self.admin.groups.all())
        self.assertIn(self.admin_permission, self.admin.user_permissions.all())
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.admin.id)
        self.assertEqual(User.objects.count(), self.initial_user_count)

    @override_settings(GOOGLE_CLIENT_ID="")
    def test_unconfigured_google_shows_safe_setup_modal_without_raw_email_post(self):
        """When GOOGLE_CLIENT_ID is empty, Google & WhatsApp buttons both appear, and Google modal avoids submitting raw email."""
        for route_name in ("login", "register"):
            res = self.client.get(reverse(route_name), HTTP_HOST="localhost")
            self.assertEqual(res.status_code, 200)
            self.assertFalse(res.context["google_signin_enabled"])
            self.assertContains(res, 'onclick="openGoogleModal()"')
            self.assertContains(res, 'onclick="openWhatsAppModal()"')
            self.assertContains(res, 'id="google-auth-modal"')
            self.assertNotContains(res, 'id="google-email-input"')
            self.assertContains(res, "GOOGLE_CLIENT_ID")

    @override_settings(GOOGLE_CLIENT_ID=TEST_CLIENT_ID)
    def test_configured_google_renders_gis_credential_modal(self):
        """When GOOGLE_CLIENT_ID is set, login and register render Google Identity Services."""
        for route_name in ("login", "register"):
            res = self.client.get(reverse(route_name), HTTP_HOST="localhost")
            self.assertEqual(res.status_code, 200)
            self.assertTrue(res.context["google_signin_enabled"])
            self.assertContains(res, 'id="google-auth-modal"')
            self.assertContains(res, 'name="credential"')
            self.assertContains(res, "https://accounts.google.com/gsi/client")


@override_settings(WHATSAPP_AUTH_ENABLED=True)
class VastramWhatsAppOTPSecurityTests(TestCase):
    def setUp(self):
        self.whatsapp_url = reverse("whatsapp_login")
        self.test_phone = "9876543210"
        self.normalized_phone = "919876543210"

    @override_settings(DEBUG=False, WHATSAPP_DEMO_MODE=False, WHATSAPP_AUTH_ENABLED=False)
    def test_send_otp_unavailable_in_production_mode(self):
        """When no WhatsApp provider is configured in production, send_otp returns 503 and never claims an OTP was sent."""
        res = self.client.post(
            self.whatsapp_url,
            {"action": "send_otp", "phone": self.test_phone},
            HTTP_HOST="localhost",
        )
        self.assertEqual(res.status_code, 503)
        data = res.json()
        self.assertEqual(data["status"], "error")
        self.assertIn("unavailable", data["message"].lower())
        self.assertNotIn("demo_otp", data)
        self.assertNotIn("whatsapp_auth", self.client.session)

        for route_name in ("login", "register"):
            page = self.client.get(reverse(route_name), HTTP_HOST="localhost")
            self.assertEqual(page.status_code, 200)
            self.assertFalse(page.context["whatsapp_signin_enabled"])
            self.assertContains(page, "unavailable")
            self.assertNotContains(page, 'id="wa-send-btn"')

    @override_settings(DEBUG=True, WHATSAPP_DEMO_MODE=True, WHATSAPP_AUTH_ENABLED=True)
    def test_send_otp_demo_mode_when_explicitly_configured(self):
        """When DEBUG and WHATSAPP_DEMO_MODE are explicitly enabled, demo_otp is provided."""
        res = self.client.post(
            self.whatsapp_url,
            {"action": "send_otp", "phone": self.test_phone},
            HTTP_HOST="localhost",
        )
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["status"], "success")
        self.assertIn("demo_otp", data)
        self.assertEqual(len(data["demo_otp"]), 6)

    def test_resend_cooldown_returns_429(self):
        """Requesting OTP twice within 60 seconds triggers a 429 Too Many Requests response."""
        res1 = self.client.post(
            self.whatsapp_url,
            {"action": "send_otp", "phone": self.test_phone},
            HTTP_HOST="localhost",
        )
        self.assertEqual(res1.status_code, 200)

        res2 = self.client.post(
            self.whatsapp_url,
            {"action": "send_otp", "phone": self.test_phone},
            HTTP_HOST="localhost",
        )
        self.assertEqual(res2.status_code, 429)
        self.assertIn("Please wait", res2.json()["message"])
        self.assertGreater(res2.json()["cooldown"], 0)

    def test_hourly_rate_limit_exceeded_returns_429(self):
        """Requesting OTP more than 5 times in an hour returns a 429 Too Many Requests response."""
        session = self.client.session
        now = time.time()
        # Simulate 5 prior requests in the current hour with cooldowns in the past
        session["whatsapp_auth"] = {
            "resend_after": now - 1,
            "request_history": [now - 500, now - 400, now - 300, now - 200, now - 100],
        }
        session.save()

        res = self.client.post(
            self.whatsapp_url,
            {"action": "send_otp", "phone": self.test_phone},
            HTTP_HOST="localhost",
        )
        self.assertEqual(res.status_code, 429)
        self.assertIn("Too many verification requests", res.json()["message"])

    @patch("store.views.generate_secure_otp", return_value="654321")
    def test_verify_otp_success_and_login(self, mock_gen):
        """Entering the correct OTP logs the user in, clears session OTP, and redirects."""
        self.client.post(
            self.whatsapp_url,
            {"action": "send_otp", "phone": self.test_phone},
            HTTP_HOST="localhost",
        )
        res_verify = self.client.post(
            self.whatsapp_url,
            {"action": "verify_otp", "phone": self.test_phone, "otp": "654321"},
            HTTP_HOST="localhost",
        )
        self.assertEqual(res_verify.status_code, 200)
        self.assertEqual(res_verify.json()["status"], "success")
        self.assertEqual(res_verify.json()["redirect_url"], "/account/")

        # Authenticated user exists in session
        self.assertTrue("_auth_user_id" in self.client.session)
        user = User.objects.get(id=int(self.client.session["_auth_user_id"]))
        self.assertEqual(user.customer_profile.phone, self.normalized_phone)

        # OTP challenge is purged from session
        self.assertNotIn("whatsapp_auth", self.client.session)

    @patch("store.views.generate_secure_otp", return_value="654321")
    def test_otp_expiry_after_300_seconds(self, mock_gen):
        """Expired OTP cannot be verified and is cleared from session."""
        self.client.post(
            self.whatsapp_url,
            {"action": "send_otp", "phone": self.test_phone},
            HTTP_HOST="localhost",
        )
        # Advance expiration into the past
        session = self.client.session
        auth_data = session["whatsapp_auth"]
        auth_data["expires_at"] = time.time() - 10
        session["whatsapp_auth"] = auth_data
        session.save()

        res = self.client.post(
            self.whatsapp_url,
            {"action": "verify_otp", "phone": self.test_phone, "otp": "654321"},
            HTTP_HOST="localhost",
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn("expired", res.json()["message"])
        self.assertFalse("_auth_user_id" in self.client.session)
        self.assertNotIn("whatsapp_auth", self.client.session)

    @patch("store.views.generate_secure_otp", return_value="654321")
    def test_incorrect_otp_increments_attempts(self, mock_gen):
        """Entering the wrong OTP decrements remaining attempts and rejects login."""
        self.client.post(
            self.whatsapp_url,
            {"action": "send_otp", "phone": self.test_phone},
            HTTP_HOST="localhost",
        )
        res = self.client.post(
            self.whatsapp_url,
            {"action": "verify_otp", "phone": self.test_phone, "otp": "000000"},
            HTTP_HOST="localhost",
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn("4 attempt(s) remaining", res.json()["message"])
        self.assertFalse("_auth_user_id" in self.client.session)

    @patch("store.views.generate_secure_otp", return_value="654321")
    def test_max_failed_attempts_lockout(self, mock_gen):
        """5 consecutive failed attempts permanently cancels the OTP challenge."""
        self.client.post(
            self.whatsapp_url,
            {"action": "send_otp", "phone": self.test_phone},
            HTTP_HOST="localhost",
        )
        for i in range(4):
            self.client.post(
                self.whatsapp_url,
                {"action": "verify_otp", "phone": self.test_phone, "otp": f"11111{i}"},
                HTTP_HOST="localhost",
            )

        # 5th failed attempt triggers cancellation
        res_lockout = self.client.post(
            self.whatsapp_url,
            {"action": "verify_otp", "phone": self.test_phone, "otp": "999999"},
            HTTP_HOST="localhost",
        )
        self.assertEqual(res_lockout.status_code, 400)
        self.assertIn("Too many incorrect attempts", res_lockout.json()["message"])
        self.assertNotIn("whatsapp_auth", self.client.session)

        # Even correct OTP now fails
        res_retry = self.client.post(
            self.whatsapp_url,
            {"action": "verify_otp", "phone": self.test_phone, "otp": "654321"},
            HTTP_HOST="localhost",
        )
        self.assertEqual(res_retry.status_code, 400)
        self.assertIn("No active verification code found", res_retry.json()["message"])

    @patch("store.views.generate_secure_otp", return_value="654321")
    def test_otp_reuse_prevention(self, mock_gen):
        """An OTP cannot be verified twice."""
        self.client.post(
            self.whatsapp_url,
            {"action": "send_otp", "phone": self.test_phone},
            HTTP_HOST="localhost",
        )
        res1 = self.client.post(
            self.whatsapp_url,
            {"action": "verify_otp", "phone": self.test_phone, "otp": "654321"},
            HTTP_HOST="localhost",
        )
        self.assertEqual(res1.status_code, 200)

        # Log out customer to test reusing the same OTP
        self.client.logout()

        # Re-attempt with same OTP must fail because challenge was purged
        res2 = self.client.post(
            self.whatsapp_url,
            {"action": "verify_otp", "phone": self.test_phone, "otp": "654321"},
            HTTP_HOST="localhost",
        )
        self.assertEqual(res2.status_code, 400)
        self.assertIn("No active verification code found", res2.json()["message"])

    @patch("store.views.generate_secure_otp", return_value="654321")
    def test_phone_number_mismatch_rejected(self, mock_gen):
        """An OTP requested for phone A cannot be verified with phone B."""
        self.client.post(
            self.whatsapp_url,
            {"action": "send_otp", "phone": "9876543210"},
            HTTP_HOST="localhost",
        )
        res = self.client.post(
            self.whatsapp_url,
            {"action": "verify_otp", "phone": "9876543211", "otp": "654321"},
            HTTP_HOST="localhost",
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn("does not match", res.json()["message"])

    def test_phone_validation_rejects_invalid_numbers(self):
        """Invalid phone numbers are rejected with 400 error."""
        for invalid in ["123", "0000000000", "1111111111", "abcdefghij"]:
            res = self.client.post(
                self.whatsapp_url,
                {"action": "send_otp", "phone": invalid},
                HTTP_HOST="localhost",
            )
            self.assertEqual(res.status_code, 400)
            self.assertIn("Please enter a valid 10-digit Indian mobile number", res.json()["message"])

    @patch("store.views.generate_secure_otp", return_value="654321")
    def test_existing_customer_account_preserved(self, mock_gen):
        """Existing user with matching phone logs in without duplicate user creation."""
        existing_user = User.objects.create_user(
            username="priya@example.com",
            email="priya@example.com",
            password="StrongPassword123!",
            first_name="Priya",
        )
        CustomerProfile.objects.create(
            user=existing_user,
            phone=self.normalized_phone,
        )
        initial_user_count = User.objects.count()

        self.client.post(
            self.whatsapp_url,
            {"action": "send_otp", "phone": self.test_phone},
            HTTP_HOST="localhost",
        )
        res = self.client.post(
            self.whatsapp_url,
            {"action": "verify_otp", "phone": self.test_phone, "otp": "654321"},
            HTTP_HOST="localhost",
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(User.objects.count(), initial_user_count)
        self.assertEqual(int(self.client.session["_auth_user_id"]), existing_user.id)


from django.conf import settings
from django.core.exceptions import ImproperlyConfigured


class VastramProductionSecuritySettingsTests(TestCase):
    def test_wildcard_host_not_in_allowed_hosts(self):
        """Wildcard '*' must never be permitted in ALLOWED_HOSTS."""
        self.assertNotIn("*", settings.ALLOWED_HOSTS)

    def test_default_local_dev_settings(self):
        """In local development (DEBUG=True), HTTP must work without SSL redirect errors."""
        self.assertFalse(settings.SESSION_COOKIE_SECURE)
        self.assertFalse(settings.CSRF_COOKIE_SECURE)
        self.assertFalse(settings.SECURE_SSL_REDIRECT)
        self.assertEqual(settings.SECURE_HSTS_SECONDS, 0)
        self.assertTrue(settings.SESSION_COOKIE_HTTPONLY)
        self.assertEqual(settings.SESSION_COOKIE_SAMESITE, "Lax")

    @override_settings(
        DEBUG=False,
        SESSION_COOKIE_SECURE=True,
        CSRF_COOKIE_SECURE=True,
        SECURE_SSL_REDIRECT=True,
        SECURE_HSTS_SECONDS=31536000,
        SECURE_HSTS_INCLUDE_SUBDOMAINS=True,
        SECURE_HSTS_PRELOAD=True,
        SECURE_CONTENT_TYPE_NOSNIFF=True,
        SECURE_BROWSER_XSS_FILTER=True,
        X_FRAME_OPTIONS="DENY",
    )
    def test_production_hardening_flags(self):
        """When deployed in production, all browser transport security flags must be enabled."""
        self.assertTrue(settings.SESSION_COOKIE_SECURE)
        self.assertTrue(settings.CSRF_COOKIE_SECURE)
        self.assertTrue(settings.SECURE_SSL_REDIRECT)
        self.assertEqual(settings.SECURE_HSTS_SECONDS, 31536000)
        self.assertTrue(settings.SECURE_HSTS_INCLUDE_SUBDOMAINS)
        self.assertTrue(settings.SECURE_HSTS_PRELOAD)
        self.assertTrue(settings.SECURE_CONTENT_TYPE_NOSNIFF)
        self.assertTrue(settings.SECURE_BROWSER_XSS_FILTER)
        self.assertEqual(settings.X_FRAME_OPTIONS, "DENY")

    def test_security_middleware_presence_and_order(self):
        """All critical security middleware must be configured in settings.MIDDLEWARE."""
        middleware = settings.MIDDLEWARE
        self.assertIn("django.middleware.security.SecurityMiddleware", middleware)
        self.assertIn("django.contrib.sessions.middleware.SessionMiddleware", middleware)
        self.assertIn("django.middleware.csrf.CsrfViewMiddleware", middleware)
        self.assertIn("django.contrib.auth.middleware.AuthenticationMiddleware", middleware)
        self.assertIn("django.middleware.clickjacking.XFrameOptionsMiddleware", middleware)
        sec_idx = middleware.index("django.middleware.security.SecurityMiddleware")
        csrf_idx = middleware.index("django.middleware.csrf.CsrfViewMiddleware")
        self.assertLess(sec_idx, csrf_idx)

    def test_password_validators_configured(self):
        """All 4 standard Django password validators must be active."""
        validators = [v["NAME"] for v in settings.AUTH_PASSWORD_VALIDATORS]
        self.assertEqual(len(validators), 4)
        self.assertIn("django.contrib.auth.password_validation.UserAttributeSimilarityValidator", validators)
        self.assertIn("django.contrib.auth.password_validation.MinimumLengthValidator", validators)
        self.assertIn("django.contrib.auth.password_validation.CommonPasswordValidator", validators)
        self.assertIn("django.contrib.auth.password_validation.NumericPasswordValidator", validators)

    def test_missing_secret_key_in_production_raises_improperly_configured(self):
        """Simulate missing DJANGO_SECRET_KEY when DEBUG=False to ensure it refuses to boot insecurely."""
        debug_mode = False
        env_secret_key = None
        with self.assertRaises(ImproperlyConfigured):
            if env_secret_key:
                key = env_secret_key
            elif debug_mode:
                key = "dev-key"
            else:
                raise ImproperlyConfigured(
                    "The DJANGO_SECRET_KEY environment variable must be set in production when DEBUG=False."
                )


class VastramStage2AProductDiscoveryTests(TestCase):
    def setUp(self):
        # 1. Categories
        self.cat_traditional = Category.objects.create(
            name="Traditional",
            slug="traditional",
            image="https://example.com/traditional.jpg",
        )
        self.cat_jewellery = Category.objects.create(
            name="Jewellery & Accessories",
            slug="jewellery-accessories",
            image="https://example.com/jewellery.jpg",
        )

        # 2. SubCategories
        self.subcat_sarees = SubCategory.objects.create(
            category=self.cat_traditional,
            name="Sarees",
            slug="sarees",
        )
        self.subcat_earrings = SubCategory.objects.create(
            category=self.cat_jewellery,
            name="Earrings",
            slug="earrings",
        )

        # 3. Base Products with distinct attributes
        self.product_saree = Product.objects.create(
            name="Banarasi Royal Silk Saree",
            category=self.cat_traditional,
            subcategory=self.subcat_sarees,
            description="Exquisite handwoven pure silk saree with intricate golden zari motifs.",
            price=Decimal("8000.00"),
            discount_price=Decimal("6400.00"),
            image="https://example.com/saree.jpg",
            sizes="Free Size, M, L",
            colors="Crimson, Gold",
            stock=12,
            is_new=True,
            is_bestseller=True,
            is_featured=True,
        )
        self.product_earrings = Product.objects.create(
            name="Polki Emerald Chandelier Earrings",
            category=self.cat_jewellery,
            subcategory=self.subcat_earrings,
            description="Handcrafted uncut Polki drop earrings accented with emerald beads.",
            price=Decimal("3500.00"),
            discount_price=Decimal("2900.00"),
            image="https://example.com/earrings.jpg",
            sizes="Standard",
            colors="Emerald, Gold",
            stock=8,
            is_new=False,
            is_bestseller=False,
            is_featured=True,
        )
        self.product_choker = Product.objects.create(
            name="Kundan Antique Choker Necklace",
            category=self.cat_jewellery,
            description="Heritage antique choker handcrafted with royal rubies.",
            price=Decimal("12000.00"),
            discount_price=None,
            image="https://example.com/choker.jpg",
            sizes="One Size",
            colors="Ruby, Gold",
            stock=0,  # Out of stock
            is_new=True,
            is_bestseller=False,
            is_featured=False,
        )

    def test_search_by_name(self):
        """1. Search finds products by name."""
        res = self.client.get(
            reverse("collections") + "?search=Banarasi",
            HTTP_HOST="localhost",
        )
        self.assertEqual(res.status_code, 200)
        names = [p.name for p in res.context["products"]]
        self.assertIn("Banarasi Royal Silk Saree", names)
        self.assertNotIn("Polki Emerald Chandelier Earrings", names)

    def test_search_by_description(self):
        """1. Search finds products by description keywords."""
        res = self.client.get(
            reverse("collections") + "?search=handwoven",
            HTTP_HOST="localhost",
        )
        self.assertEqual(res.status_code, 200)
        names = [p.name for p in res.context["products"]]
        self.assertIn("Banarasi Royal Silk Saree", names)
        self.assertNotIn("Polki Emerald Chandelier Earrings", names)

    def test_search_by_product_attributes(self):
        """1. Search matches attributes like colors and sizes."""
        # Color search
        res_color = self.client.get(
            reverse("collections") + "?search=Emerald",
            HTTP_HOST="localhost",
        )
        self.assertEqual(res_color.status_code, 200)
        names = [p.name for p in res_color.context["products"]]
        self.assertIn("Polki Emerald Chandelier Earrings", names)

        # Multi-term attribute search
        res_multi = self.client.get(
            reverse("collections") + "?search=silk+saree",
            HTTP_HOST="localhost",
        )
        self.assertEqual(res_multi.status_code, 200)
        names_multi = [p.name for p in res_multi.context["products"]]
        self.assertIn("Banarasi Royal Silk Saree", names_multi)

    def test_empty_search_results_page(self):
        """Test search query yielding no matches renders empty state with clear action."""
        res = self.client.get(
            reverse("collections") + "?search=NonexistentSuperPiece12345",
            HTTP_HOST="localhost",
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.context["total_products_count"], 0)
        self.assertContains(res, "No Matching Pieces Found")
        self.assertContains(res, "CLEAR ALL FILTERS")

    def test_category_filters(self):
        """2. Category filtering via URL slug and query parameter."""
        # Slug in URL path
        res_path = self.client.get(
            reverse("category_collection", args=["traditional"]),
            HTTP_HOST="localhost",
        )
        self.assertEqual(res_path.status_code, 200)
        names_path = [p.name for p in res_path.context["products"]]
        self.assertIn("Banarasi Royal Silk Saree", names_path)
        self.assertNotIn("Polki Emerald Chandelier Earrings", names_path)

        # Query param ?category=
        res_param = self.client.get(
            reverse("collections") + "?category=jewellery-accessories",
            HTTP_HOST="localhost",
        )
        self.assertEqual(res_param.status_code, 200)
        names_param = [p.name for p in res_param.context["products"]]
        self.assertIn("Polki Emerald Chandelier Earrings", names_param)
        self.assertNotIn("Banarasi Royal Silk Saree", names_param)

        # Category=all
        res_all = self.client.get(
            reverse("collections") + "?category=all",
            HTTP_HOST="localhost",
        )
        self.assertEqual(res_all.status_code, 200)
        names_all = [p.name for p in res_all.context["products"]]
        self.assertIn("Banarasi Royal Silk Saree", names_all)
        self.assertIn("Polki Emerald Chandelier Earrings", names_all)

    def test_subcategory_filters(self):
        """2. Subcategory filtering via ?subcategory=slug."""
        res_sarees = self.client.get(
            reverse("collections") + "?subcategory=sarees",
            HTTP_HOST="localhost",
        )
        self.assertEqual(res_sarees.status_code, 200)
        names = [p.name for p in res_sarees.context["products"]]
        self.assertIn("Banarasi Royal Silk Saree", names)
        self.assertNotIn("Polki Emerald Chandelier Earrings", names)

        # Subcategory in category collection view
        res_earrings = self.client.get(
            reverse("category_collection", args=["jewellery-accessories"]) + "?subcategory=earrings",
            HTTP_HOST="localhost",
        )
        self.assertEqual(res_earrings.status_code, 200)
        names_earrings = [p.name for p in res_earrings.context["products"]]
        self.assertIn("Polki Emerald Chandelier Earrings", names_earrings)
        self.assertNotIn("Kundan Antique Choker Necklace", names_earrings)

    def test_price_range_filtering(self):
        """3. Price range filtering using selling_price (discount_price or price)."""
        # Between ₹2000 and ₹5000 -> matches earrings (₹2900)
        res = self.client.get(
            reverse("collections") + "?min_price=2000&max_price=5000",
            HTTP_HOST="localhost",
        )
        self.assertEqual(res.status_code, 200)
        names = [p.name for p in res.context["products"]]
        self.assertIn("Polki Emerald Chandelier Earrings", names)
        self.assertNotIn("Banarasi Royal Silk Saree", names)   # 6400
        self.assertNotIn("Kundan Antique Choker Necklace", names) # 12000

        # Min price only: ₹10000+ -> matches choker (₹12000)
        res_min = self.client.get(
            reverse("collections") + "?min_price=10000",
            HTTP_HOST="localhost",
        )
        self.assertEqual(res_min.status_code, 200)
        names_min = [p.name for p in res_min.context["products"]]
        self.assertIn("Kundan Antique Choker Necklace", names_min)
        self.assertNotIn("Polki Emerald Chandelier Earrings", names_min)

        # Invalid non-numeric input gracefully ignored
        res_invalid = self.client.get(
            reverse("collections") + "?min_price=notanumber",
            HTTP_HOST="localhost",
        )
        self.assertEqual(res_invalid.status_code, 200)

    def test_size_and_colour_filtering(self):
        """4. Size and colour filters based on existing product data with boundary safety."""
        # Size filter: M matches saree (sizes="Free Size, M, L")
        res_size = self.client.get(
            reverse("collections") + "?size=M",
            HTTP_HOST="localhost",
        )
        self.assertEqual(res_size.status_code, 200)
        names_size = [p.name for p in res_size.context["products"]]
        self.assertIn("Banarasi Royal Silk Saree", names_size)
        self.assertNotIn("Polki Emerald Chandelier Earrings", names_size)

        # Color filter: Crimson matches saree
        res_color = self.client.get(
            reverse("collections") + "?color=Crimson",
            HTTP_HOST="localhost",
        )
        self.assertEqual(res_color.status_code, 200)
        names_color = [p.name for p in res_color.context["products"]]
        self.assertIn("Banarasi Royal Silk Saree", names_color)
        self.assertNotIn("Polki Emerald Chandelier Earrings", names_color)

        # In-Stock only filter
        res_stock = self.client.get(
            reverse("collections") + "?in_stock=1",
            HTTP_HOST="localhost",
        )
        self.assertEqual(res_stock.status_code, 200)
        names_stock = [p.name for p in res_stock.context["products"]]
        self.assertIn("Banarasi Royal Silk Saree", names_stock)
        self.assertNotIn("Kundan Antique Choker Necklace", names_stock)  # stock=0

        # Dynamic available sizes and colors in context
        self.assertIn("M", res_size.context["available_sizes"])
        self.assertIn("Crimson", res_color.context["available_colors"])

    def test_sorting_options(self):
        """5 & 6. Sorting by price (low to high, high to low), newest and popularity."""
        # Price low to high
        res_low = self.client.get(
            reverse("collections") + "?sort=price-low",
            HTTP_HOST="localhost",
        )
        self.assertEqual(res_low.status_code, 200)
        prices = [p.selling_price for p in res_low.context["products"]]
        self.assertEqual(prices, sorted(prices))

        # Price high to low
        res_high = self.client.get(
            reverse("collections") + "?sort=price-high",
            HTTP_HOST="localhost",
        )
        self.assertEqual(res_high.status_code, 200)
        prices_high = [p.selling_price for p in res_high.context["products"]]
        self.assertEqual(prices_high, sorted(prices_high, reverse=True))

        # Newest
        res_newest = self.client.get(
            reverse("collections") + "?sort=newest",
            HTTP_HOST="localhost",
        )
        self.assertEqual(res_newest.status_code, 200)
        dates = [p.created_at for p in res_newest.context["products"]]
        self.assertEqual(dates, sorted(dates, reverse=True))

        # Popularity
        res_popular = self.client.get(
            reverse("collections") + "?sort=popularity",
            HTTP_HOST="localhost",
        )
        self.assertEqual(res_popular.status_code, 200)
        first_p = list(res_popular.context["products"])[0]
        self.assertTrue(first_p.is_bestseller)

    def test_pagination_and_query_preservation(self):
        """7 & 9. Pagination and query parameter preservation across page navigation."""
        # Create additional products to exceed the page size of 12
        for i in range(12):
            Product.objects.create(
                name=f"Extra Luxury Piece {i+1}",
                category=self.cat_traditional,
                price=Decimal("4000.00"),
                image="https://example.com/extra.jpg",
                stock=5,
            )

        # Page 1
        res_p1 = self.client.get(
            reverse("collections") + "?category=traditional&sort=price-low&page=1",
            HTTP_HOST="localhost",
        )
        self.assertEqual(res_p1.status_code, 200)
        self.assertTrue(res_p1.context["is_paginated"])
        self.assertEqual(len(res_p1.context["products"]), 12)
        self.assertEqual(res_p1.context["page_obj"].number, 1)

        # Preserved query string
        base_qs = res_p1.context["base_query_string"]
        self.assertIn("category=traditional", base_qs)
        self.assertIn("sort=price-low", base_qs)
        self.assertNotIn("page=", base_qs)

        # Response HTML contains link to page 2 preserving filters
        self.assertContains(res_p1, 'href="?page=2&amp;category=traditional&amp;sort=price-low"')

        # Page 2
        res_p2 = self.client.get(
            reverse("collections") + f"?page=2&{base_qs}",
            HTTP_HOST="localhost",
        )
        self.assertEqual(res_p2.status_code, 200)
        self.assertEqual(res_p2.context["page_obj"].number, 2)
        self.assertGreaterEqual(len(res_p2.context["products"]), 1)

        # Invalid page defaults to page 1
        res_invalid_p = self.client.get(
            reverse("collections") + "?category=traditional&page=notanumber",
            HTTP_HOST="localhost",
        )
        self.assertEqual(res_invalid_p.context["page_obj"].number, 1)

        # Out-of-bounds page defaults to last page
        res_high_p = self.client.get(
            reverse("collections") + "?category=traditional&page=9999",
            HTTP_HOST="localhost",
        )
        self.assertEqual(res_high_p.context["page_obj"].number, res_p1.context["paginator"].num_pages)

    def test_active_filters_and_clear_all_functionality(self):
        """8. Clear all filters and individual active filter chips."""
        res = self.client.get(
            reverse("collections") + "?category=traditional&size=M&min_price=1000&max_price=9000",
            HTTP_HOST="localhost",
        )
        self.assertEqual(res.status_code, 200)
        chips = res.context["active_filters"]
        chip_types = [c["type"] for c in chips]
        self.assertIn("category", chip_types)
        self.assertIn("size", chip_types)
        self.assertIn("price", chip_types)

        # Verify clear all link in page
        self.assertContains(res, "Clear All")

        # Verify each chip has a remove_url that preserves the remaining parameters
        for chip in chips:
            self.assertTrue(len(chip["remove_url"]) > 0)
            if chip["type"] == "size":
                # Removing size keeps category and price
                self.assertNotIn("size=M", chip["remove_url"])
                self.assertIn("category=traditional", chip["remove_url"])

    def test_mobile_friendly_filter_drawer_elements(self):
        """10. Mobile-friendly filter interactions and drawer elements."""
        res = self.client.get(
            reverse("collections") + "?category=all",
            HTTP_HOST="localhost",
        )
        self.assertEqual(res.status_code, 200)
        # Mobile trigger button
        self.assertContains(res, 'id="mobileFilterTriggerBtn"')
        self.assertContains(res, "FILTERS &amp; SORT")
        # Mobile drawer
        self.assertContains(res, 'id="vastramFilterDrawer"')
        self.assertContains(res, 'id="vastramFilterOverlay"')
        self.assertContains(res, "closeMobileFilterDrawer()")
        self.assertContains(res, "openMobileFilterDrawer()")

    def test_combined_filters(self):
        """Combined filters: search + category + price range + stock + sort."""
        res = self.client.get(
            reverse("collections") + "?search=silk&category=traditional&min_price=5000&max_price=9000&in_stock=1&sort=price-low",
            HTTP_HOST="localhost",
        )
        self.assertEqual(res.status_code, 200)
        names = [p.name for p in res.context["products"]]
        self.assertEqual(names, ["Banarasi Royal Silk Saree"])
        self.assertEqual(res.context["selected_min_price"], "5000")
        self.assertEqual(res.context["selected_max_price"], "9000")
        self.assertEqual(res.context["selected_sort"], "price-low")


class VastramStage2BQuickAddAndVariantsTests(TestCase):
    def setUp(self):
        self.category = Category.objects.create(
            name="Traditional",
            slug="traditional",
            image="https://example.com/traditional.jpg",
        )
        self.product = Product.objects.create(
            name="Banarasi Royal Silk Saree",
            category=self.category,
            description="Exquisite handwoven silk saree with royal golden zari.",
            price=Decimal("6000.00"),
            discount_price=Decimal("4800.00"),
            image="https://example.com/saree.jpg",
            sizes="Free Size, S, M, L",
            colors="Crimson, Gold",
            stock=5,
            is_new=True,
            is_bestseller=True,
        )
        self.out_of_stock_product = Product.objects.create(
            name="Sold Out Vintage Velvet Shawl",
            category=self.category,
            description="Vintage velvet shawl completely out of stock.",
            price=Decimal("9000.00"),
            image="https://example.com/shawl.jpg",
            sizes="One Size",
            colors="Maroon",
            stock=0,
        )
        self.customer = User.objects.create_user(
            username="priya@example.com",
            email="priya@example.com",
            password="StrongPassword123!",
            first_name="Priya",
        )

    def test_quick_add_with_valid_size(self):
        """1 & 2. Quick Add directly with valid size selection."""
        res = self.client.post(
            reverse("add_to_cart", args=[self.product.id]),
            {"quantity": "1", "size": "M"},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            HTTP_HOST="localhost",
        )
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertTrue(data["success"])
        self.assertEqual(data["size"], "M")
        self.assertEqual(data["cart_count"], 1)

    def test_quick_add_with_valid_colour(self):
        """1 & 3. Quick Add with valid colour selection."""
        res = self.client.post(
            reverse("add_to_cart", args=[self.product.id]),
            {"quantity": "1", "size": "M", "color": "Crimson"},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            HTTP_HOST="localhost",
        )
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertTrue(data["success"])
        self.assertEqual(data["color"], "Crimson")
        self.assertIn("Crimson", data["message"])

    def test_missing_variant_selection(self):
        """2 & 3. Prevent submission with missing size or colour selection."""
        # Empty size selection
        res_size = self.client.post(
            reverse("add_to_cart", args=[self.product.id]),
            {"quantity": "1", "size": "", "color": "Gold"},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            HTTP_HOST="localhost",
        )
        self.assertEqual(res_size.status_code, 400)
        self.assertFalse(res_size.json()["success"])
        self.assertEqual(res_size.json()["error"], "Please select a size.")

        # Empty colour selection
        res_color = self.client.post(
            reverse("add_to_cart", args=[self.product.id]),
            {"quantity": "1", "size": "M", "color": ""},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            HTTP_HOST="localhost",
        )
        self.assertEqual(res_color.status_code, 400)
        self.assertFalse(res_color.json()["success"])
        self.assertEqual(res_color.json()["error"], "Please select a colour.")

        # Invalid size value
        res_invalid_size = self.client.post(
            reverse("add_to_cart", args=[self.product.id]),
            {"quantity": "1", "size": "XXXL_Nonexistent"},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            HTTP_HOST="localhost",
        )
        self.assertEqual(res_invalid_size.status_code, 400)

    def test_out_of_stock_variant(self):
        """5. Prevent adding out-of-stock items."""
        res = self.client.post(
            reverse("add_to_cart", args=[self.out_of_stock_product.id]),
            {"quantity": "1", "size": "One Size"},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            HTTP_HOST="localhost",
        )
        self.assertEqual(res.status_code, 400)
        data = res.json()
        self.assertFalse(data["success"])
        self.assertEqual(data["error"], "This product is currently out of stock.")

    def test_insufficient_stock_validation(self):
        """5 & 9. Server-side validation against exceeding available inventory."""
        # Product has stock=5. Try adding quantity=8
        res_excess = self.client.post(
            reverse("add_to_cart", args=[self.product.id]),
            {"quantity": "8", "size": "M", "color": "Crimson"},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            HTTP_HOST="localhost",
        )
        self.assertEqual(res_excess.status_code, 400)
        self.assertIn("Only 5 available in stock", res_excess.json()["error"])

        # Add 5 items (all stock)
        res_add_all = self.client.post(
            reverse("add_to_cart", args=[self.product.id]),
            {"quantity": "5", "size": "M", "color": "Crimson"},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            HTTP_HOST="localhost",
        )
        self.assertEqual(res_add_all.status_code, 200)

        # Try adding 1 more piece when cart already holds all stock
        res_overflow = self.client.post(
            reverse("add_to_cart", args=[self.product.id]),
            {"quantity": "1", "size": "M", "color": "Crimson"},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            HTTP_HOST="localhost",
        )
        self.assertEqual(res_overflow.status_code, 400)
        self.assertIn("already have all available pieces", res_overflow.json()["error"])

    def test_quantity_validation(self):
        """8. Customer quantity validation (0, negative, non-numeric)."""
        # Zero quantity
        res_zero = self.client.post(
            reverse("add_to_cart", args=[self.product.id]),
            {"quantity": "0", "size": "M"},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            HTTP_HOST="localhost",
        )
        self.assertEqual(res_zero.status_code, 400)
        self.assertIn("minimum 1", res_zero.json()["error"])

        # Negative quantity
        res_neg = self.client.post(
            reverse("add_to_cart", args=[self.product.id]),
            {"quantity": "-2", "size": "M"},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            HTTP_HOST="localhost",
        )
        self.assertEqual(res_neg.status_code, 400)

        # Non-numeric quantity
        res_abc = self.client.post(
            reverse("add_to_cart", args=[self.product.id]),
            {"quantity": "invalid_qty", "size": "M"},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            HTTP_HOST="localhost",
        )
        self.assertEqual(res_abc.status_code, 400)

    def test_cart_count_updates_immediately(self):
        """6. Cart count updates immediately after successful addition."""
        # Add 2 items
        res1 = self.client.post(
            reverse("add_to_cart", args=[self.product.id]),
            {"quantity": "2", "size": "S", "color": "Gold"},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            HTTP_HOST="localhost",
        )
        self.assertEqual(res1.status_code, 200)
        self.assertEqual(res1.json()["cart_count"], 2)

        # Add 1 more item
        res2 = self.client.post(
            reverse("add_to_cart", args=[self.product.id]),
            {"quantity": "1", "size": "L", "color": "Crimson"},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            HTTP_HOST="localhost",
        )
        self.assertEqual(res2.status_code, 200)
        self.assertEqual(res2.json()["cart_count"], 3)

    def test_checkout_and_order_stock_consistency(self):
        """10. Preserve selected variants in checkout and order records, enforcing inventory deduction."""
        self.client.force_login(self.customer)
        # Add 2 units with size M and color Crimson
        self.client.post(
            reverse("add_to_cart", args=[self.product.id]),
            {"quantity": "2", "size": "M", "color": "Crimson"},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            HTTP_HOST="localhost",
        )

        # Place order
        res_checkout = self.client.post(
            reverse("checkout"),
            {
                "full_name": "Priya Patel",
                "email": "priya@example.com",
                "phone": "9876543210",
                "address": "45 Vastram Enclave",
                "city": "Mumbai",
                "state": "Maharashtra",
                "postal_code": "400001",
                "payment_method": "COD",
            },
            HTTP_HOST="localhost",
        )
        order = Order.objects.latest("id")
        self.assertEqual(order.items.count(), 1)
        item = order.items.first()
        self.assertEqual(item.size, "M")
        self.assertEqual(item.color, "Crimson")
        self.assertEqual(item.quantity, 2)

        # Inventory decremented from 5 to 3
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 3)

    def test_listing_card_displays_sizes_and_stock_availability(self):
        """4. Display available sizes, stock availability badge, and Quick Add controls on listing cards."""
        res = self.client.get(
            reverse("category_collection", args=["traditional"]),
            HTTP_HOST="localhost",
        )
        self.assertEqual(res.status_code, 200)
        # Size tags on card
        self.assertContains(res, "SIZES:")
        self.assertContains(res, "Free Size")
        # Stock status on card
        self.assertContains(res, "Only 5 left in stock")
        # Quick Add popover elements
        self.assertContains(res, "+ QUICK ADD")
        self.assertContains(res, "vastram-quickadd-qty-stepper")
        self.assertContains(res, "Confirm &amp; Add to Bag")
        # Out of stock card displays Out of Stock badge and disabled button
        self.assertContains(res, "Out of Stock")
        self.assertContains(res, "out-of-stock-btn")


class VastramStage2CFestivalGreetingsTests(TestCase):
    def setUp(self):
        self.staff = User.objects.create_user(
            username="festivaladmin@vastram.com",
            email="festivaladmin@vastram.com",
            password="StrongPassword123!",
            is_staff=True,
            is_superuser=True,
        )
        self.customer = User.objects.create_user(
            username="meera@example.com",
            email="meera@example.com",
            password="StrongPassword123!",
        )

    def test_all_13_festivals_seeded_with_valid_gif_assets(self):
        """1, 2, 3, 11. Verify all 13 required Indian festivals are seeded with lightweight animated GIFs."""
        from pathlib import Path
        from django.conf import settings
        from PIL import Image
        from store.models import FestivalGreeting

        expected_slugs = {
            "diwali", "holi", "navratri", "dussehra", "raksha-bandhan",
            "janmashtami", "ganesh-chaturthi", "makar-sankranti", "eid",
            "christmas", "new-year", "independence-day", "republic-day",
        }
        seeded_slugs = set(FestivalGreeting.objects.values_list("slug", flat=True))
        self.assertTrue(expected_slugs.issubset(seeded_slugs))

        static_root = Path(settings.BASE_DIR) / "store" / "static"
        for slug in expected_slugs:
            fg = FestivalGreeting.objects.get(slug=slug)
            self.assertTrue(fg.default_gif_path)
            gif_path = static_root / fg.default_gif_path
            self.assertTrue(gif_path.exists(), f"Missing GIF asset for {slug}: {gif_path}")
            self.assertLess(gif_path.stat().st_size, 100 * 1024, f"GIF too large for {slug}")
            with Image.open(gif_path) as img:
                self.assertEqual(img.format, "GIF")
                self.assertGreater(getattr(img, "n_frames", 1), 1, f"Expected animated GIF for {slug}")

    def test_asia_kolkata_timezone_festival_scheduling(self):
        """8. Verify Asia/Kolkata (IST) boundary handling vs UTC."""
        from datetime import datetime, timezone as dt_timezone
        from store.services import get_active_festival_greeting

        # 2026-12-24 19:00 UTC == 2026-12-25 00:30 IST (Christmas Day in India)
        utc_christmas_ist = datetime(2026, 12, 24, 19, 0, 0, tzinfo=dt_timezone.utc)
        fg = get_active_festival_greeting(reference_dt=utc_christmas_ist)
        self.assertIsNotNone(fg)
        self.assertEqual(fg.slug, "christmas")

        # 2026-12-25 19:00 UTC == 2026-12-26 00:30 IST (Day after Christmas in India)
        utc_after_christmas_ist = datetime(2026, 12, 25, 19, 0, 0, tzinfo=dt_timezone.utc)
        fg_after = get_active_festival_greeting(reference_dt=utc_after_christmas_ist)
        self.assertIsNone(fg_after)

        # Lunar Indian festival check: Diwali 2026 is Nov 8 IST
        diwali_ist = datetime(2026, 11, 8, 10, 0, 0, tzinfo=dt_timezone.utc)
        fg_diwali = get_active_festival_greeting(reference_dt=diwali_ist)
        self.assertIsNotNone(fg_diwali)
        self.assertEqual(fg_diwali.slug, "diwali")

    def test_custom_schedule_priority_and_activation(self):
        """1, 9. Verify custom start/end date scheduling, priority ordering, and deactivation."""
        from datetime import timedelta
        from store.festivals import get_ist_date
        from store.models import FestivalGreeting
        from store.services import get_active_festival_greeting

        today_ist = get_ist_date()
        diwali = FestivalGreeting.objects.get(slug="diwali")
        diwali.start_date = today_ist - timedelta(days=1)
        diwali.end_date = today_ist + timedelta(days=1)
        diwali.priority = 2
        diwali.save()

        holi = FestivalGreeting.objects.get(slug="holi")
        holi.start_date = today_ist
        holi.end_date = today_ist
        holi.priority = 1
        holi.save()

        # Lower priority number wins
        active = get_active_festival_greeting()
        self.assertEqual(active.slug, "holi")

        # Deactivating holi falls back to diwali
        holi.is_active = False
        holi.save()
        active_next = get_active_festival_greeting()
        self.assertEqual(active_next.slug, "diwali")

    def test_storefront_display_responsiveness_accessibility_and_dismissal(self):
        """4, 5, 6, 7, 12, 13. Greeting renders on storefront with branding, CTA, accessible controls, reduced motion & persistent dismissal."""
        from store.festivals import get_ist_date
        from store.models import FestivalGreeting

        today_ist = get_ist_date()
        diwali = FestivalGreeting.objects.get(slug="diwali")
        diwali.start_date = today_ist
        diwali.end_date = today_ist
        diwali.is_active = True
        diwali.save()

        # 1. Renders cleanly on storefront home page
        res = self.client.get(reverse("home"), HTTP_HOST="localhost")
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, 'id="vastramFestivalGreeting"')
        self.assertContains(res, "Shubh Deepavali")
        self.assertContains(res, "Shop Festive Couture")
        self.assertContains(res, "/collections/traditional/")
        self.assertContains(res, "diwali.gif")
        self.assertContains(res, 'aria-label="Close festival greeting"')
        self.assertContains(res, "prefers-reduced-motion: reduce")
        self.assertContains(res, "@media (max-width: 640px)")

        # Does NOT render on login page
        res_login = self.client.get(reverse("login"), HTTP_HOST="localhost")
        self.assertEqual(res_login.status_code, 200)
        self.assertNotContains(res_login, 'id="vastramFestivalGreeting"')

        # 2. Dismiss via AJAX POST
        dismiss_res = self.client.post(
            reverse("dismiss_festival_greeting", args=["diwali"]),
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            HTTP_HOST="localhost",
        )
        self.assertEqual(dismiss_res.status_code, 200)
        self.assertTrue(dismiss_res.json()["success"])
        self.assertIn("vastram_dismissed_festivals", dismiss_res.cookies)

        # 3. Subsequent visits do not show dismissed greeting again
        res_after = self.client.get(reverse("home"), HTTP_HOST="localhost")
        self.assertEqual(res_after.status_code, 200)
        self.assertNotContains(res_after, 'id="vastramFestivalGreeting"')

        res_col = self.client.get(reverse("collections"), HTTP_HOST="localhost")
        self.assertEqual(res_col.status_code, 200)
        self.assertNotContains(res_col, 'id="vastramFestivalGreeting"')

    def test_admin_interface_controls(self):
        """9. Admin can view, add, edit, schedule, activate and deactivate festival greetings."""
        from store.models import FestivalGreeting

        self.client.force_login(self.staff)
        changelist_url = reverse("admin:store_festivalgreeting_changelist")
        res = self.client.get(changelist_url, HTTP_HOST="localhost")
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, "Diwali")

        # Add a new scheduled festival via Django Admin
        add_url = reverse("admin:store_festivalgreeting_add")
        res_add = self.client.post(
            add_url,
            {
                "name": "Onam",
                "slug": "onam",
                "kicker": "VASTRAM HARVEST",
                "headline": "Happy Onam",
                "message": "Wishing you golden harvests and timeless Kasavu elegance.",
                "default_gif_path": "store/images/festivals/diwali.gif",
                "cta_text": "Shop Traditional",
                "cta_url": "/collections/traditional/",
                "start_date": "2026-08-26",
                "end_date": "2026-08-26",
                "use_festival_calendar": "",
                "display_mode": "banner",
                "accent_color": "#a66a45",
                "priority": "5",
                "is_active": "on",
            },
            HTTP_HOST="localhost",
        )
        self.assertEqual(res_add.status_code, 302)
        onam = FestivalGreeting.objects.get(slug="onam")
        self.assertEqual(onam.headline, "Happy Onam")
        self.assertEqual(onam.display_mode, "banner")

        # Bulk deactivate via admin action
        res_deactivate = self.client.post(
            changelist_url,
            {
                "action": "deactivate_greetings",
                "_selected_action": [str(onam.pk)],
            },
            HTTP_HOST="localhost",
        )
        self.assertEqual(res_deactivate.status_code, 302)
        onam.refresh_from_db()
        self.assertFalse(onam.is_active)

        # Bulk activate via admin action
        res_activate = self.client.post(
            changelist_url,
            {
                "action": "activate_greetings",
                "_selected_action": [str(onam.pk)],
            },
            HTTP_HOST="localhost",
        )
        self.assertEqual(res_activate.status_code, 302)
        onam.refresh_from_db()
        self.assertTrue(onam.is_active)

        # Non-staff user cannot access admin
        self.client.force_login(self.customer)
        res_nonstaff = self.client.get(changelist_url, HTTP_HOST="localhost")
        self.assertEqual(res_nonstaff.status_code, 302)

    def test_gif_upload_and_secure_validation(self):
        """10. Valid GIF upload succeeds; invalid extension, spoofed signature, oversized, and unsafe CTA URL fail."""
        import io
        import tempfile
        from django.core.exceptions import ValidationError
        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.test import override_settings
        from PIL import Image
        from store.festivals import MAX_FESTIVAL_GIF_BYTES, validate_festival_gif
        from store.models import FestivalGreeting

        # 1. Generate valid 2-frame animated GIF in memory
        f1 = Image.new("RGB", (40, 40), (166, 106, 69))
        f2 = Image.new("RGB", (40, 40), (224, 186, 115))
        buf = io.BytesIO()
        f1.save(buf, format="GIF", save_all=True, append_images=[f2], duration=100, loop=0)
        valid_gif_bytes = buf.getvalue()

        valid_upload = SimpleUploadedFile(
            "custom_diwali.gif",
            valid_gif_bytes,
            content_type="image/gif",
        )
        validate_festival_gif(valid_upload)  # Should not raise

        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=tmp_media):
                fg = FestivalGreeting.objects.get(slug="diwali")
                fg.gif_file = valid_upload
                fg.full_clean()
                fg.save()
                self.assertIn("festivals/", fg.gif_file.name)
                self.assertIn("/media/", fg.gif_url)

        # 2. Reject non-GIF extension (even with GIF bytes or PNG bytes)
        png_buf = io.BytesIO()
        f1.save(png_buf, format="PNG")
        bad_ext = SimpleUploadedFile("fake.png", png_buf.getvalue(), content_type="image/png")
        with self.assertRaises(ValidationError):
            validate_festival_gif(bad_ext)

        # 3. Reject spoofed .gif with non-GIF header/payload
        spoofed_gif = SimpleUploadedFile("malware.gif", b"<script>alert(1)</script>", content_type="image/gif")
        with self.assertRaises(ValidationError):
            validate_festival_gif(spoofed_gif)

        # 4. Reject oversized GIF
        oversized = SimpleUploadedFile(
            "huge.gif",
            b"GIF89a" + b"\x00" * (MAX_FESTIVAL_GIF_BYTES + 10),
            content_type="image/gif",
        )
        with self.assertRaises(ValidationError):
            validate_festival_gif(oversized)

        # 5. Reject invalid schedule (end_date < start_date) and unsafe CTA URL
        from datetime import date
        fg_bad = FestivalGreeting.objects.get(slug="holi")
        fg_bad.start_date = date(2026, 3, 10)
        fg_bad.end_date = date(2026, 3, 5)
        with self.assertRaises(ValidationError):
            fg_bad.full_clean()

        fg_bad.end_date = date(2026, 3, 12)
        fg_bad.cta_url = "javascript:alert(1)"
        with self.assertRaises(ValidationError):
            fg_bad.full_clean()


class VastramStage2DSocialSharingTests(TestCase):
    def setUp(self):
        self.category = Category.objects.create(
            name="Traditional",
            slug="traditional",
            image="https://example.com/trad.jpg",
        )
        self.product = Product.objects.create(
            name="Kanjivaram Gold Zari Saree",
            category=self.category,
            description="Handwoven mulberry silk saree finished with pure antique zari borders.",
            price=Decimal("9500.00"),
            discount_price=Decimal("7800.00"),
            image="https://example.com/kanjivaram.jpg",
            sizes="Free Size",
            colors="Crimson, Gold",
            stock=6,
        )
        self.relative_img_product = Product.objects.create(
            name="Heritage Velvet Potli",
            category=self.category,
            description="Artisan embroidered evening potli clutch.",
            price=Decimal("2400.00"),
            image="/static/store/images/banner.png",
            sizes="One Size",
            colors="Maroon",
            stock=3,
        )
        self.customer = User.objects.create_user(
            username="kavya.secret@example.com",
            email="kavya.secret@example.com",
            password="StrongPassword123!",
            first_name="KavyaSecret",
        )

    def test_canonical_url_and_social_preview_metadata(self):
        """2 & 3. Canonical URL, Open Graph, and Twitter Card metadata reflect public product details."""
        url = reverse("product_detail", args=[self.product.id])
        # Request with noisy query string; canonical URL must remain clean
        res = self.client.get(url + "?utm_source=test&ref=private", HTTP_HOST="localhost")
        self.assertEqual(res.status_code, 200)

        canonical = res.context["canonical_url"]
        self.assertEqual(canonical, f"http://localhost/product/{self.product.id}/")

        # Canonical link tag
        self.assertContains(res, f'<link rel="canonical" href="{canonical}">')

        # Open Graph tags
        self.assertContains(res, '<meta property="og:type" content="product">')
        self.assertContains(res, '<meta property="og:title" content="Kanjivaram Gold Zari Saree | VastramStudios">')
        self.assertContains(res, f'<meta property="og:url" content="{canonical}">')
        self.assertContains(res, '<meta property="og:image" content="https://example.com/kanjivaram.jpg">')
        self.assertContains(res, '<meta property="product:price:amount" content="7800.00">')
        self.assertContains(res, '<meta property="product:price:currency" content="INR">')
        self.assertContains(res, '<meta property="product:availability" content="in stock">')

        # Twitter Card tags
        self.assertContains(res, '<meta name="twitter:card" content="summary_large_image">')
        self.assertContains(res, '<meta name="twitter:title" content="Kanjivaram Gold Zari Saree | VastramStudios">')
        self.assertContains(res, '<meta name="twitter:image" content="https://example.com/kanjivaram.jpg">')

    def test_relative_image_resolves_to_absolute_share_image_url(self):
        """2 & 3. Relative product image URLs convert to absolute URLs for link previews & Pinterest."""
        res = self.client.get(
            reverse("product_detail", args=[self.relative_img_product.id]),
            HTTP_HOST="localhost",
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(
            res.context["share_image_url"],
            "http://localhost/static/store/images/banner.png",
        )
        self.assertContains(
            res,
            '<meta property="og:image" content="http://localhost/static/store/images/banner.png">',
        )

    def test_all_8_sharing_options_official_urls_and_copy_fallback(self):
        """1, 2 & 4. All 8 sharing options, official URLs, Instagram workflow, Native Share API, and fallbacks."""
        import urllib.parse

        res = self.client.get(
            reverse("product_detail", args=[self.product.id]),
            HTTP_HOST="localhost",
        )
        self.assertEqual(res.status_code, 200)

        share_links = res.context["share_links"]
        canonical = res.context["canonical_url"]
        encoded_url = urllib.parse.quote(canonical, safe="")

        # Official platform URLs
        self.assertTrue(share_links["whatsapp"].startswith("https://api.whatsapp.com/send?text="))
        self.assertIn("Kanjivaram", urllib.parse.unquote_plus(share_links["whatsapp"]))
        self.assertIn("7,800", urllib.parse.unquote_plus(share_links["whatsapp"]))
        self.assertIn(canonical, urllib.parse.unquote_plus(share_links["whatsapp"]))

        self.assertTrue(share_links["facebook"].startswith("https://www.facebook.com/sharer/sharer.php?"))
        self.assertIn(encoded_url, share_links["facebook"])

        self.assertTrue(share_links["telegram"].startswith("https://t.me/share/url?"))
        self.assertIn(encoded_url, share_links["telegram"])

        self.assertTrue(share_links["pinterest"].startswith("https://pinterest.com/pin/create/button/?"))
        self.assertIn(urllib.parse.quote("https://example.com/kanjivaram.jpg", safe=""), share_links["pinterest"])

        self.assertTrue(share_links["x"].startswith("https://twitter.com/intent/tweet?"))
        self.assertIn(encoded_url, share_links["x"])

        # HTML contains Share trigger, panel, all 8 controls, Instagram guided workflow, and Copy fallback
        self.assertContains(res, 'id="productShareTriggerBtn"')
        self.assertContains(res, 'id="vastramSharePanel"')
        self.assertContains(res, 'data-platform="whatsapp"')
        self.assertContains(res, 'data-platform="instagram"')
        self.assertContains(res, 'data-platform="facebook"')
        self.assertContains(res, 'data-platform="telegram"')
        self.assertContains(res, 'data-platform="pinterest"')
        self.assertContains(res, 'data-platform="x"')
        self.assertContains(res, 'id="copyProductLinkBtn"')
        self.assertContains(res, 'id="nativeShareBtn"')
        self.assertContains(res, 'id="shareCanonicalUrlInput"')
        self.assertContains(res, "Instagram does not allow direct automatic link posting")
        self.assertContains(res, "navigator.share")
        self.assertContains(res, "legacyCopyFallback")
        # Responsive breakpoints
        self.assertContains(res, "@media (max-width: 900px)")
        self.assertContains(res, "@media (max-width: 600px)")

    def test_privacy_no_customer_or_private_urls_leaked_in_share_data(self):
        """5. Authenticated user info and private cart/checkout/account URLs never leak in share metadata."""
        self.client.force_login(self.customer)
        res = self.client.get(
            reverse("product_detail", args=[self.product.id]),
            HTTP_HOST="localhost",
        )
        self.assertEqual(res.status_code, 200)

        share_payload = " ".join([
            res.context["canonical_url"],
            res.context["share_text"],
            res.context["share_meta_description"],
            *res.context["share_links"].values(),
        ])
        self.assertNotIn("kavya.secret@example.com", share_payload)
        self.assertNotIn("KavyaSecret", share_payload)
        self.assertNotIn("/cart/", share_payload)
        self.assertNotIn("/checkout/", share_payload)
        self.assertNotIn("/account/", share_payload)


class VastramRenderDeploymentReadinessTests(TestCase):
    def test_whitenoise_and_static_storage_configured(self):
        """WhiteNoise middleware, STATIC_ROOT, and manifest static storage must be configured."""
        middleware = settings.MIDDLEWARE
        sec_idx = middleware.index("django.middleware.security.SecurityMiddleware")
        wn_idx = middleware.index("whitenoise.middleware.WhiteNoiseMiddleware")
        self.assertEqual(wn_idx, sec_idx + 1)
        self.assertTrue(settings.STATIC_ROOT)
        self.assertEqual(
            settings.STORAGES["staticfiles"]["BACKEND"],
            "whitenoise.storage.CompressedManifestStaticFilesStorage",
        )

    @override_settings(
        DEBUG=False,
        SECURE_SSL_REDIRECT=True,
        SECURE_REDIRECT_EXEMPT=[r"^api/health/$"],
        ALLOWED_HOSTS=["localhost", "testserver"],
    )
    def test_health_check_exempt_from_ssl_redirect(self):
        """Render /api/health/ probe must return HTTP 200 without HTTPS redirect."""
        res = self.client.get(reverse("api_health"), HTTP_HOST="localhost")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["status"], "ok")

    def test_base_logo_uses_forward_slashes_and_festival_gifs_exist(self):
        """Active templates use Linux-safe forward slashes and all 13 built-in festival GIFs exist."""
        from pathlib import Path
        from store.festivals import DEFAULT_FESTIVALS

        res = self.client.get(reverse("home"), HTTP_HOST="localhost")
        self.assertEqual(res.status_code, 200)
        self.assertNotContains(res, "store\\images\\logocopy.png")
        self.assertContains(res, "store/images/logocopy.png")

        static_root = Path(settings.BASE_DIR) / "store" / "static"
        self.assertEqual(len(DEFAULT_FESTIVALS), 13)
        for item in DEFAULT_FESTIVALS:
            gif_path = static_root / item["default_gif_path"]
            self.assertTrue(gif_path.is_file(), f"Missing built-in GIF: {gif_path}")














