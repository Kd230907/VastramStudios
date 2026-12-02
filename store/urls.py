from django.urls import path
from . import server_views, views

urlpatterns = [
    # Storefront & Collections
    path("", views.home, name="home"),
    path("collections/", views.collections, name="collections"),
    path(
        "collections/<slug:category_slug>/",
        views.collections,
        name="category_collection",
    ),
    path("about/", views.about, name="about"),
    path("contact/", views.contact, name="contact"),

    path(
        "product/<int:product_id>/",
        views.product_detail,
        name="product_detail",
    ),
    path(
        "product/<int:product_id>/review/",
        views.submit_product_review,
        name="submit_product_review",
    ),

    # Cart & Checkout (User-Side Buying)
    path("cart/add/<int:product_id>/", views.add_to_cart, name="add_to_cart"),
    path("cart/", views.cart, name="cart"),
    path(
        "cart/update/<str:item_key>/",
        views.update_cart,
        name="update_cart",
    ),
    path(
        "cart/remove/<str:item_key>/",
        views.remove_from_cart,
        name="remove_from_cart",
    ),
    path("checkout/", views.checkout, name="checkout"),
    path(
        "order-success/<int:order_id>/",
        views.order_success,
        name="order_success",
    ),

    # Customer Orders, Cancellation, Returns/Exchanges & Public Tracking
    path("orders/track/", views.track_order_public, name="track_order_public"),
    path("orders/<int:order_id>/", views.order_detail, name="order_detail"),
    path("orders/<int:order_id>/cancel/", views.cancel_order, name="cancel_order"),
    path("orders/<int:order_id>/return/", views.request_return, name="request_return"),

    # Wishlist
    path("wishlist/", views.wishlist_view, name="wishlist"),
    path(
        "wishlist/toggle/<int:product_id>/",
        views.toggle_wishlist,
        name="toggle_wishlist",
    ),

    # Customer Account, Profile & Addresses
    path("register/", views.register, name="register"),
    path("login/", views.customer_login, name="login"),
    path("logout/", views.customer_logout, name="logout"),
    path("account/", views.account, name="account"),
    path("account/profile/", views.update_profile, name="update_profile"),
    path("account/addresses/add/", views.add_address, name="add_address"),
    path(
        "account/addresses/<int:address_id>/delete/",
        views.delete_address,
        name="delete_address",
    ),
    path(
        "account/addresses/<int:address_id>/default/",
        views.set_default_address,
        name="set_default_address",
    ),

    # Social & Quick Connect Auth
    path("auth/google/", views.google_login, name="google_login"),
    path("auth/whatsapp/", views.whatsapp_login, name="whatsapp_login"),

    # Server-Side Staff Backend
    path("server/", server_views.server_dashboard, name="server_dashboard"),
    path("server/orders/", server_views.server_orders, name="server_orders"),
    path("server/returns/", server_views.server_returns, name="server_returns"),
    path("server/products/", server_views.server_products, name="server_products"),
    path("server/enquiries/", server_views.server_enquiries, name="server_enquiries"),

    # JSON Backend APIs
    path("api/health/", server_views.api_health, name="api_health"),
    path("api/products/", server_views.api_products, name="api_products"),
    path(
        "api/orders/<int:order_id>/",
        server_views.api_order_detail,
        name="api_order_detail",
    ),
    path(
        "api/ai/recommendations/",
        views.api_ai_recommendations,
        name="api_ai_recommendations",
    ),
    path(
        "api/ai/stylist/",
        views.api_ai_fashion_assistant,
        name="api_ai_stylist",
    ),
    path(
        "api/voice-search/parse/",
        views.api_voice_search_parse,
        name="api_voice_search_parse",
    ),
    path(
        "festival-greeting/dismiss/<slug:slug>/",
        views.dismiss_festival_greeting,
        name="dismiss_festival_greeting",
    ),
]
