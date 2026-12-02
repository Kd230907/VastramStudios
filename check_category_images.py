import urllib.request
from store.models import Category

for category in Category.objects.all():
    try:
        request = urllib.request.Request(
            category.image,
            headers={"User-Agent": "Mozilla/5.0"}
        )
        with urllib.request.urlopen(request, timeout=10) as response:
            print(
                category.name,
                "| HTTP:", response.status,
                "| Type:", response.headers.get("Content-Type")
            )
    except Exception as error:
        print(category.name, "| ERROR:", error)
