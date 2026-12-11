from django import template
from django.urls import reverse
from django.utils.html import format_html

register = template.Library()


@register.filter
def get(mapping, key):
    """Dictionary lookup by a variable key: {{ payload|get:field.key }}."""
    if mapping is None:
        return None
    try:
        return mapping.get(key)
    except AttributeError:
        try:
            return mapping[key]
        except (KeyError, IndexError, TypeError):
            return None


@register.filter
def index(seq, i):
    try:
        return seq[int(i)]
    except (IndexError, TypeError, ValueError):
        return ""


@register.filter
def str_(value):
    return "" if value is None else str(value)


@register.filter
def pct(num, den):
    try:
        return int(round(100 * float(num) / float(den)))
    except (TypeError, ValueError, ZeroDivisionError):
        return 0


@register.simple_tag
def range_list(n):
    return range(int(n))


@register.filter
def display(value):
    """Readable form of a stored answer: lists joined, blanks dropped."""
    if isinstance(value, list):
        return "; ".join(str(v) for v in value if str(v).strip())
    return "" if value is None else value


def _avatar_html(user_id, name, version, extra_class=""):
    cls = f"avatar {extra_class}".strip()
    if version:
        url = reverse("accounts:photo", args=[user_id])
        return format_html('<img class="{} avatar-img" src="{}?v={}" alt="" loading="lazy" width="80" height="80">', cls, url, int(version.timestamp()))
    initial = (name or "?").strip()[:1].upper() or "?"
    return format_html('<span class="{}" aria-hidden="true">{}</span>', cls, initial)


@register.simple_tag
def avatar(user, extra_class=""):
    """A user's profile photo, or the first letter of their name when they have none."""
    return _avatar_html(user.pk, user.full_name, user.photo_updated_at, extra_class)


@register.simple_tag
def avatar_by_id(user_id, name, versions, extra_class=""):
    """Like avatar, for report rows that carry an id and name instead of a User. versions: {user_id: photo_updated_at}."""
    return _avatar_html(user_id, name, (versions or {}).get(user_id), extra_class)
