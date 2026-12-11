from django import template
from django.urls import reverse
from django.utils.html import conditional_escape, format_html
from django.utils.safestring import mark_safe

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


@register.simple_tag
def field_label(label, required=False):
    """Label text with a styled required star, or "(optional)" turned into a small tag."""
    text = str(label or "").strip()
    optional = text.lower().endswith("(optional)")
    if optional:
        text = text[: -len("(optional)")].rstrip()
    out = conditional_escape(text)
    if required:
        out += mark_safe(' <span class="req" aria-hidden="true">*</span>')
    elif optional:
        out += mark_safe(' <span class="opt">optional</span>')
    return mark_safe(out)


@register.filter
def words(key):
    """Turn a code name into words: "unique_participants" -> "Unique participants"."""
    text = str(key or "").replace("_", " ").strip()
    return text[:1].upper() + text[1:]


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


# One colour per meaning, used for every status in the app (cohorts, enrollments, sessions, projects, facilitators...).
_STATUS_TONES = {
    "done": {"completed", "approved", "present", "done", "confirmed", "submitted"},
    "active": {"active", "scheduled", "ready", "lead"},
    "warn": {"pending", "planned", "doing", "in_progress", "draft", "problem", "idea", "team", "planning",
             "implementation", "evaluation", "excused", "returned", "not_yet"},
    "bad": {"cancelled", "withdrawn", "rejected", "suspended", "absent", "revoked", "withdrawn_code"},
}
_TONE_CLASS = {"done": "badge-done", "active": "badge-teal", "warn": "badge-progress", "bad": "badge-red"}


@register.simple_tag
def status_badge(code, label=None):
    """{% status_badge cohort.status cohort.get_status_display %}: the same pill and colour for a status everywhere."""
    code = (code or "").lower()
    tone = next((t for t, codes in _STATUS_TONES.items() if code in codes), None)
    text = label or code.replace("_", " ").capitalize() or "—"
    return format_html('<span class="badge {}">{}</span>', _TONE_CLASS.get(tone, ""), text)


@register.inclusion_tag("partials/empty_state.html")
def empty_state(icon, title, text="", action_url="", action_label=""):
    """A friendly placeholder for an empty list: icon, short title, one line of help, optional button."""
    return {"icon": icon, "title": title, "text": text, "action_url": action_url, "action_label": action_label}
