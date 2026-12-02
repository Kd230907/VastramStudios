import os
from datetime import date, datetime
from zoneinfo import ZoneInfo

from django.core.exceptions import ValidationError
from django.utils import timezone
from PIL import Image, UnidentifiedImageError

IST_TIMEZONE = ZoneInfo("Asia/Kolkata")
MAX_FESTIVAL_GIF_BYTES = 3 * 1024 * 1024  # 3 MB limit for fast storefront loading
MAX_FESTIVAL_GIF_DIMENSION = 1600

# Official Indian Festival Calendar (Asia/Kolkata)
# "fixed": tuple of (month, day) matching every year
# "dates": explicit date objects across multiple years for lunar/lunisolar festivals
INDIAN_FESTIVAL_CALENDAR = {
    "new-year": {
        "fixed": [(1, 1)],
        "dates": [],
    },
    "makar-sankranti": {
        "fixed": [(1, 14)],
        "dates": [],
    },
    "republic-day": {
        "fixed": [(1, 26)],
        "dates": [],
    },
    "holi": {
        "fixed": [],
        "dates": [
            date(2025, 3, 14),
            date(2026, 3, 3),
            date(2026, 3, 4),
            date(2027, 3, 22),
            date(2028, 3, 11),
            date(2029, 3, 1),
        ],
    },
    "eid": {
        "fixed": [],
        "dates": [
            date(2025, 3, 31), date(2025, 6, 7),
            date(2026, 3, 21), date(2026, 5, 27),
            date(2027, 3, 10), date(2027, 5, 17),
            date(2028, 2, 27), date(2028, 5, 5),
            date(2029, 2, 14), date(2029, 4, 24),
        ],
    },
    "independence-day": {
        "fixed": [(8, 15)],
        "dates": [],
    },
    "raksha-bandhan": {
        "fixed": [],
        "dates": [
            date(2025, 8, 9),
            date(2026, 8, 28),
            date(2027, 8, 17),
            date(2028, 8, 5),
            date(2029, 8, 24),
        ],
    },
    "janmashtami": {
        "fixed": [],
        "dates": [
            date(2025, 8, 16),
            date(2026, 9, 4),
            date(2027, 8, 25),
            date(2028, 8, 13),
            date(2029, 9, 2),
        ],
    },
    "ganesh-chaturthi": {
        "fixed": [],
        "dates": [
            date(2025, 8, 27),
            date(2026, 9, 14),
            date(2027, 9, 4),
            date(2028, 8, 23),
            date(2029, 9, 11),
        ],
    },
    "navratri": {
        "fixed": [],
        "dates": (
            [date(2025, 9, d) for d in range(22, 31)] + [date(2025, 10, 1)]
            + [date(2026, 10, d) for d in range(11, 20)]
            + [date(2027, 9, 30)] + [date(2027, 10, d) for d in range(1, 9)]
            + [date(2028, 9, d) for d in range(19, 28)]
            + [date(2029, 10, d) for d in range(8, 17)]
        ),
    },
    "dussehra": {
        "fixed": [],
        "dates": [
            date(2025, 10, 2),
            date(2026, 10, 20),
            date(2027, 10, 9),
            date(2028, 9, 28),
            date(2029, 10, 17),
        ],
    },
    "diwali": {
        "fixed": [],
        "dates": [
            date(2025, 10, 20), date(2025, 10, 21),
            date(2026, 11, 8),
            date(2027, 10, 29),
            date(2028, 10, 17),
            date(2029, 11, 5),
        ],
    },
    "christmas": {
        "fixed": [(12, 25)],
        "dates": [],
    },
}


DEFAULT_FESTIVALS = [
    {
        "name": "Diwali",
        "slug": "diwali",
        "kicker": "VASTRAM FESTIVAL OF LIGHTS",
        "headline": "Shubh Deepavali",
        "message": "May your celebrations shimmer with timeless grace, prosperity, and warmth. Celebrate in signature handcrafted silks.",
        "default_gif_path": "store/images/festivals/diwali.gif",
        "cta_text": "Shop Festive Couture",
        "cta_url": "/collections/traditional/",
        "priority": 1,
        "display_mode": "popup",
        "accent_color": "#a66a45",
    },
    {
        "name": "Holi",
        "slug": "holi",
        "kicker": "VASTRAM COLOURS OF JOY",
        "headline": "Happy Holi",
        "message": "Wishing you a luminous celebration filled with vibrant hues, elegance, and cherished moments.",
        "default_gif_path": "store/images/festivals/holi.gif",
        "cta_text": "Explore Festive Edit",
        "cta_url": "/collections/?category=all",
        "priority": 2,
        "display_mode": "popup",
        "accent_color": "#b23a48",
    },
    {
        "name": "Navratri",
        "slug": "navratri",
        "kicker": "VASTRAM HERITAGE CELEBRATION",
        "headline": "Shubh Navratri",
        "message": "Nine radiant nights of devotion, rhythm, and regal craftsmanship curated for every celebration.",
        "default_gif_path": "store/images/festivals/navratri.gif",
        "cta_text": "Shop Traditional Edit",
        "cta_url": "/collections/traditional/",
        "priority": 3,
        "display_mode": "popup",
        "accent_color": "#a66a45",
    },
    {
        "name": "Dussehra",
        "slug": "dussehra",
        "kicker": "VASTRAM FESTIVE WISHES",
        "headline": "Happy Vijayadashami",
        "message": "Celebrating the triumph of light, grace, and enduring heritage. Dress for auspicious new beginnings.",
        "default_gif_path": "store/images/festivals/dussehra.gif",
        "cta_text": "Discover Traditional Couture",
        "cta_url": "/collections/traditional/",
        "priority": 4,
        "display_mode": "popup",
        "accent_color": "#a66a45",
    },
    {
        "name": "Raksha Bandhan",
        "slug": "raksha-bandhan",
        "kicker": "VASTRAM BONDS OF LOVE",
        "headline": "Happy Raksha Bandhan",
        "message": "Honouring timeless bonds with thoughtful silhouettes and heirloom-worthy jewellery.",
        "default_gif_path": "store/images/festivals/raksha-bandhan.gif",
        "cta_text": "Explore Gifting & Jewellery",
        "cta_url": "/collections/jewellery-accessories/",
        "priority": 5,
        "display_mode": "popup",
        "accent_color": "#9b3d4a",
    },
    {
        "name": "Janmashtami",
        "slug": "janmashtami",
        "kicker": "VASTRAM DIVINE FESTIVITIES",
        "headline": "Happy Krishna Janmashtami",
        "message": "May joy, harmony, and timeless beauty grace your home on this sacred celebration.",
        "default_gif_path": "store/images/festivals/janmashtami.gif",
        "cta_text": "Shop Ethnic Elegance",
        "cta_url": "/collections/traditional/",
        "priority": 6,
        "display_mode": "popup",
        "accent_color": "#3a5c98",
    },
    {
        "name": "Ganesh Chaturthi",
        "slug": "ganesh-chaturthi",
        "kicker": "VASTRAM AUSPICIOUS WISHES",
        "headline": "Ganpati Bappa Morya",
        "message": "Wishing you wisdom, auspicious beginnings, and serene splendour this Ganesh Chaturthi.",
        "default_gif_path": "store/images/festivals/ganesh-chaturthi.gif",
        "cta_text": "Explore Festive Collection",
        "cta_url": "/collections/traditional/",
        "priority": 7,
        "display_mode": "popup",
        "accent_color": "#c26a32",
    },
    {
        "name": "Makar Sankranti",
        "slug": "makar-sankranti",
        "kicker": "VASTRAM HARVEST CELEBRATION",
        "headline": "Happy Makar Sankranti",
        "message": "Soar into brighter days with warmth, sunlit silhouettes, and effortless poise.",
        "default_gif_path": "store/images/festivals/makar-sankranti.gif",
        "cta_text": "Explore New Arrivals",
        "cta_url": "/collections/?sort=newest",
        "priority": 8,
        "display_mode": "popup",
        "accent_color": "#a66a45",
    },
    {
        "name": "Eid",
        "slug": "eid",
        "kicker": "VASTRAM EID CELEBRATION",
        "headline": "Eid Mubarak",
        "message": "May this blessed occasion bring peace, radiance, and timeless elegance to you and your loved ones.",
        "default_gif_path": "store/images/festivals/eid.gif",
        "cta_text": "Shop Festive Adornments",
        "cta_url": "/collections/jewellery-accessories/",
        "priority": 9,
        "display_mode": "popup",
        "accent_color": "#2e7d5c",
    },
    {
        "name": "Christmas",
        "slug": "christmas",
        "kicker": "VASTRAM WINTER EDIT",
        "headline": "Merry Christmas",
        "message": "Warm wishes for a luminous holiday season filled with timeless style and celebration.",
        "default_gif_path": "store/images/festivals/christmas.gif",
        "cta_text": "Explore Holiday Edit",
        "cta_url": "/collections/western-casual-wear/",
        "priority": 10,
        "display_mode": "popup",
        "accent_color": "#2e7d5c",
    },
    {
        "name": "New Year",
        "slug": "new-year",
        "kicker": "VASTRAM NEW BEGINNINGS",
        "headline": "Happy New Year",
        "message": "Stepping into a luminous year ahead—crafted with purpose, grace, and enduring style.",
        "default_gif_path": "store/images/festivals/new-year.gif",
        "cta_text": "Shop The New Edit",
        "cta_url": "/collections/?sort=newest",
        "priority": 11,
        "display_mode": "popup",
        "accent_color": "#a66a45",
    },
    {
        "name": "Independence Day",
        "slug": "independence-day",
        "kicker": "VASTRAM SALUTES INDIA",
        "headline": "Happy Independence Day",
        "message": "Celebrating India's timeless artistry, rich handloom heritage, and enduring spirit.",
        "default_gif_path": "store/images/festivals/independence-day.gif",
        "cta_text": "Celebrate Indian Craft",
        "cta_url": "/collections/traditional/",
        "priority": 12,
        "display_mode": "popup",
        "accent_color": "#2e7d5c",
    },
    {
        "name": "Republic Day",
        "slug": "republic-day",
        "kicker": "VASTRAM HERITAGE PRIDE",
        "headline": "Happy Republic Day",
        "message": "Honouring the spirit of our nation and the artisans who weave its enduring legacy.",
        "default_gif_path": "store/images/festivals/republic-day.gif",
        "cta_text": "Explore Heritage Weaves",
        "cta_url": "/collections/traditional/",
        "priority": 13,
        "display_mode": "popup",
        "accent_color": "#a66a45",
    },
]


def validate_festival_gif(file_obj):
    """
    Securely validate uploaded festival GIF files:
    - Size <= 3 MB
    - .gif extension
    - Valid GIF87a/GIF89a header bytes
    - Valid Pillow GIF image within safe dimensions
    """
    if not file_obj:
        return

    name = getattr(file_obj, "name", "") or ""
    ext = os.path.splitext(name)[1].lower()
    if ext != ".gif":
        raise ValidationError("Only animated or static .gif files are permitted for festival greetings.")

    size = getattr(file_obj, "size", None)
    if size is not None and size > MAX_FESTIVAL_GIF_BYTES:
        raise ValidationError("GIF file size must be 3 MB or smaller for fast page performance.")

    content_type = getattr(file_obj, "content_type", None)
    if content_type and content_type.lower() not in ("image/gif", "application/octet-stream"):
        raise ValidationError("Invalid file content type. Please upload a valid GIF image (image/gif).")

    pos = None
    try:
        pos = file_obj.tell()
    except Exception:
        pos = None

    try:
        file_obj.seek(0)
        header = file_obj.read(6)
        if header not in (b"GIF87a", b"GIF89a"):
            raise ValidationError("Invalid GIF signature. Please upload a genuine GIF file.")

        file_obj.seek(0)
        with Image.open(file_obj) as img:
            if img.format != "GIF":
                raise ValidationError("Uploaded file is not a valid GIF image.")
            width, height = img.size
            if width <= 0 or height <= 0 or width > MAX_FESTIVAL_GIF_DIMENSION or height > MAX_FESTIVAL_GIF_DIMENSION:
                raise ValidationError(
                    f"GIF dimensions must be between 1x1 and {MAX_FESTIVAL_GIF_DIMENSION}x{MAX_FESTIVAL_GIF_DIMENSION} pixels."
                )
            img.verify()
    except ValidationError:
        raise
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise ValidationError(f"Corrupted or unsupported GIF file: {exc}") from exc
    finally:
        try:
            file_obj.seek(pos if pos is not None else 0)
        except Exception:
            pass


def get_ist_now(reference_dt=None):
    """Return timezone-aware datetime in Asia/Kolkata (IST)."""
    dt = reference_dt or timezone.now()
    if timezone.is_naive(dt):
        dt = timezone.make_aware(dt, IST_TIMEZONE)
    return dt.astimezone(IST_TIMEZONE)


def get_ist_date(reference_dt=None):
    """Return calendar date in Asia/Kolkata (IST)."""
    return get_ist_now(reference_dt).date()


def is_festival_calendar_match(slug, ist_date):
    """Check if the given IST date matches the built-in calendar entry for slug."""
    entry = INDIAN_FESTIVAL_CALENDAR.get(slug)
    if not entry:
        return False
    if (ist_date.month, ist_date.day) in entry.get("fixed", []):
        return True
    if ist_date in entry.get("dates", []):
        return True
    return False


def get_next_festival_date(slug, from_date=None):
    """Return the next upcoming date (or today if active) for a calendar festival."""
    today = from_date or get_ist_date()
    entry = INDIAN_FESTIVAL_CALENDAR.get(slug)
    if not entry:
        return None
    candidates = []
    for m, d in entry.get("fixed", []):
        for yr in (today.year, today.year + 1):
            try:
                dt = date(yr, m, d)
                if dt >= today:
                    candidates.append(dt)
            except ValueError:
                pass
    for dt in entry.get("dates", []):
        if dt >= today:
            candidates.append(dt)
    return min(candidates) if candidates else None
