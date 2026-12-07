# VASTRAM Studios

A full-stack fashion e-commerce storefront built with **Django**. It covers the customer journey from browsing to returns, plus a staff back office for running the store day to day.

---

## Features

### Storefront
- Home, About, Contact and Collections pages, with category and sub-category browsing
- Product detail pages with sizes, colours, discount pricing, stock levels and *New*, *Bestseller* and *Featured* badges
- Product reviews with verified-purchase tagging; reviews stay hidden until an admin approves them
- Wishlist for guests (stored in the session) that syncs to the account on login
- Festival greetings: popups on Indian festivals (Diwali, Holi, Eid, Navratri, Independence Day and more), dated on the Asia/Kolkata calendar and dismissible per day

### Cart, Checkout & Orders
- Session cart keyed by product, size and colour
- Atomic checkout that reserves stock in a database transaction
- Payment methods: Cash on Delivery, UPI, Credit/Debit Card
- Order lifecycle: `pending → confirmed → shipped → delivered` (or `cancelled`), with carrier, tracking number and estimated delivery
- Customers can cancel orders (stock is restored automatically)
- Public order tracking page
- Returns and exchanges for size, fit, damaged or wrong items, with per-item returnable quantity checks and optional restocking

### Accounts
- Email/password registration and login
- **Google Sign-In** (Google Identity Services ID-token verification)
- **WhatsApp OTP login** (HMAC-verified OTP, with a demo mode for local development)
- Profile management and multiple saved addresses with a default

### Smart Shopping
- **AI stylist**: a rule-based parser that reads natural-language requests such as *"red kurta for a wedding under ₹2000, size M"* and pulls out occasion, category, colour, size and budget
- Product recommendations based on product, category and user history
- Voice search parsing endpoint

### Staff Back Office (`/server/`)
Only staff accounts can open these pages (`@staff_member_required`).
- Dashboard with sales and order metrics
- Order management and status updates
- Return/exchange processing
- Product and inventory overview
- Customer enquiry inbox (contact form messages)

The standard Django admin is also available at `/admin/`.

---

## Tech Stack

| Layer      | Technology                                         |
|------------|----------------------------------------------------|
| Backend    | Python 3, Django 6.x                               |
| Database   | PostgreSQL (default) or SQLite (local fallback)    |
| Frontend   | Django templates, vanilla CSS and JavaScript       |
| Images     | Pillow (festival GIF validation)                   |
| Timezone   | `Asia/Kolkata`                                     |

---

## Project Structure

```
VastramStudios/
├── config/                  # Django project (settings, urls, wsgi/asgi)
├── store/                   # Main application
│   ├── models.py            # Category, Product, Order, ReturnRequest, Review, FestivalGreeting…
│   ├── views.py             # Storefront, cart, checkout, accounts, auth, AI endpoints
│   ├── server_views.py      # Staff back office and JSON APIs
│   ├── services.py          # Business logic (cart, orders, returns, AI parsing, festivals)
│   ├── festivals.py         # Indian festival calendar and GIF validation
│   ├── context_processors.py
│   ├── admin.py
│   ├── migrations/
│   ├── static/store/        # CSS, JS, images, festival GIFs
│   ├── templates/store/     # HTML templates
│   └── tests.py
├── datadump.json            # Sample catalogue fixture
├── check_category_images.py # Utility: checks that category image URLs respond
├── .env.example             # Environment variable template
└── manage.py
```

---

## Getting Started

### 1. Prerequisites
- Python 3.12+
- PostgreSQL (optional; SQLite works for local development)

### 2. Clone and set up a virtual environment

```bash
git clone https://github.com/Kd230907/VastramStudios.git
cd VastramStudios

python3 -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate

pip install "django>=6.0" pillow "psycopg[binary]"
```

### 3. Configure environment variables

```bash
cp .env.example .env
```

Edit `.env`. To get going quickly without PostgreSQL, set:

```env
USE_SQLITE=1
```

Otherwise create the database first (`createdb vastram_db`) and fill in the `DB_*` values.

### 4. Migrate and load sample data

```bash
python manage.py migrate
python manage.py loaddata datadump.json   # optional sample catalogue
python manage.py createsuperuser          # for /admin/ and /server/
```

### 5. Run the development server

```bash
python manage.py runserver
```

Open <http://127.0.0.1:8000/>.

---

## Environment Variables

| Variable                        | Default                            | Description                                              |
|---------------------------------|------------------------------------|----------------------------------------------------------|
| `DJANGO_DEBUG`                  | `True`                             | Set `False` in production                                |
| `DJANGO_SECRET_KEY`             | dev key (debug only)               | **Required** when `DEBUG=False`                          |
| `DJANGO_ALLOWED_HOSTS`          | `127.0.0.1,localhost`              | Comma-separated host list                                |
| `DJANGO_CSRF_TRUSTED_ORIGINS`   | local origins in debug             | Comma-separated origins, e.g. `https://example.com`      |
| `DJANGO_SECURE_SSL_REDIRECT`    | `True` (prod)                      | Redirect HTTP to HTTPS                                   |
| `DJANGO_HSTS_SECONDS`           | `31536000` (prod)                  | HSTS max-age                                             |
| `USE_SQLITE`                    | `0`                                | `1` uses `db.sqlite3` instead of PostgreSQL              |
| `DB_ENGINE`                     | `django.db.backends.postgresql`    | Django database backend                                  |
| `DB_NAME` / `DB_USER` / `DB_PASSWORD` / `DB_HOST` / `DB_PORT` | `vastram_db` / `postgres` / – / `127.0.0.1` / `5432` | Database connection |
| `GOOGLE_CLIENT_ID`              | *(empty)*                          | OAuth 2.0 Web Client ID; turns on Google Sign-In         |
| `WHATSAPP_DEMO_MODE`            | `0`                                | `1` shows the OTP on screen (works only with `DEBUG`)    |

The `.env` file is read automatically and is never committed.

---

## Key Routes

| Path                         | Description                     |
|------------------------------|---------------------------------|
| `/`                          | Home                            |
| `/collections/[<category>/]` | Product listing                 |
| `/product/<id>/`             | Product detail and reviews      |
| `/cart/`, `/checkout/`       | Cart and checkout               |
| `/orders/track/`             | Public order tracking           |
| `/account/`                  | Customer account and orders     |
| `/wishlist/`                 | Wishlist                        |
| `/server/`                   | Staff back office               |
| `/admin/`                    | Django admin                    |

### JSON APIs

| Endpoint                       | Description                         |
|--------------------------------|-------------------------------------|
| `GET /api/health/`             | Health check                        |
| `GET /api/products/`           | Product listing                     |
| `GET /api/orders/<id>/`        | Order detail                        |
| `/api/ai/recommendations/`     | Product recommendations             |
| `/api/ai/stylist/`             | Natural-language AI stylist         |
| `/api/voice-search/parse/`     | Parse a voice search transcript     |

---

## Running Tests

```bash
python manage.py test store
```

---

## Deployment Notes

- Set `DJANGO_DEBUG=False`, a strong `DJANGO_SECRET_KEY`, and explicit `DJANGO_ALLOWED_HOSTS` / `DJANGO_CSRF_TRUSTED_ORIGINS`.
- In production the app turns on secure cookies, an HTTPS redirect, HSTS, `nosniff` and `X-Frame-Options: DENY`.
- Behind a reverse proxy, forward `X-Forwarded-Proto` so HTTPS is detected.
- Set `STATIC_ROOT` and run `python manage.py collectstatic`, then serve static and media files with your web server or a CDN.

---

## License

All rights reserved © VASTRAM Studios.
