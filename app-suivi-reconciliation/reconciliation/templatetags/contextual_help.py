"""Select help from the rendered navigation state, without database access."""

from django import template

register = template.Library()


@register.inclusion_tag("help/content.html", takes_context=True)
def contextual_help(context):
    data = context.flatten()
    match = context["request"].resolver_match
    name = match.url_name if match else ""
    kind = ""
    if match and match.namespace == "dashboard":
        kind = "dashboard"
    elif context.get("control_channel") == "salary":
        kind = "salary"
    elif name == "reviews":
        kind = (
            (context.get("control_channel") or "financial")
            if context.get("active_view") == "controls"
            else "sent"
        )
    elif name == "review-detail":
        kind = "sent_detail"
    elif name == "inventory-detail":
        kind = "incomplete_detail" if context.get("incomplete_workflow") else "sent_detail"
    elif name == "incomplete-project":
        kind = "incomplete_project"
    elif name == "global-control-detail":
        kind = "financial_detail"
    elif name in ("accounting-list", "accounting-detail"):
        kind = "accounting"
    elif name.startswith("salary-"):
        kind = "salary"
    data["help_kind"] = kind
    return data
