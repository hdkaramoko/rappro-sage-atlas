from django import template

register = template.Library()


@register.inclusion_tag("components/column_filter.html", takes_context=True)
def column_filter(context, name):
    return {"filter": context.get("column_filters", {}).get(name)}
