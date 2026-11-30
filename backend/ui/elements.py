def text(value, variant="body"):
    return {"type": "text", "value": value, "variant": variant}


def button(label, action, variant="primary"):
    return {"type": "button", "label": label, "variant": variant, "action": action}


def _with_optional(payload, **optional):
    return {**payload, **{key: value for key, value in optional.items() if value is not None}}


def card(title, *, subtitle=None, lines=None, badge=None, image_url=None, action=None):
    return _with_optional(
        {"type": "card", "title": title},
        subtitle=subtitle, lines=lines, badge=badge, image_url=image_url, action=action,
    )


def list_(items, empty_text):
    return {"type": "list", "items": items, "empty_text": empty_text}


def form(id, fields, submit):
    return {"type": "form", "id": id, "fields": fields, "submit": submit}


def field(key, label, type="text", required=False, *, options=None, value=None, hint=None):
    return _with_optional(
        {"key": key, "label": label, "type": type, "required": required},
        options=options, value=value, hint=hint,
    )


def menu(items):
    return {"type": "menu", "items": items}


def progress(value, label=None):
    return _with_optional({"type": "progress", "value": value}, label=label)


def container(children):
    return {"type": "container", "children": children}


def screen_response(screen, title, elements, navigation=None):
    return {
        "schema_version": 1, "screen": screen, "title": title,
        "navigation": navigation, "elements": elements,
    }
