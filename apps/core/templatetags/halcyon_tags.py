from django import template

register = template.Library()

STATUS_MAP = {
    "Confirmed": ("hc-status-confirmed", "Confirmed"),
    "Completed": ("hc-status-completed", "Completed"),
    "Cancelled": ("hc-status-cancelled", "Cancelled"),
    "No-show": ("hc-status-no-show", "No-show"),
    "Pending": ("hc-status-pending", "Pending"),
    "Blocked": ("hc-status-blocked", "Blocked"),
}


@register.inclusion_tag("partials/_status_badge.html")
def status_badge(status):
    css_class, label = STATUS_MAP.get(status, ("hc-status-blocked", status or "Unknown"))
    return {"css_class": css_class, "label": label}


@register.filter
def money_inr(value):
    try:
        amount = int(value)
    except (TypeError, ValueError):
        return "₹0"
    return f"₹{amount:,}"


@register.filter
def mask_mobile(mobile):
    if not mobile:
        return ""
    s = str(mobile).strip()
    if len(s) <= 3:
        return "xxx"
    return f"{s[:-3]}xxx"


@register.inclusion_tag("partials/_time_ruler.html")
def time_ruler(bars=None):
    return {"bars": bars or []}
