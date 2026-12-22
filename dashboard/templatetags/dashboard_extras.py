"""Small template helpers used by the Settings page, where field values
come from a {key: value} dict keyed by each schema field's own key — a
lookup Django's template language has no built-in syntax for.
"""

from django import template

register = template.Library()


@register.filter
def get_item(mapping, key):
    if mapping is None:
        return ""
    return mapping.get(key, "")
