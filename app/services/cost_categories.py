"""Editable and importable cost categories, including service pricebook entries."""

from app.models.cost_item import COST_ITEM_CATEGORIES as BASE_CATEGORIES

# Keep Other last in the pricebook editor and CSV validation messages.
_other = BASE_CATEGORIES.index("Other")
COST_ITEM_CATEGORIES = BASE_CATEGORIES[:_other] + ("Service",) + BASE_CATEGORIES[_other:]
