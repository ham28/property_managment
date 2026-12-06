def text(value, variant="body", *, tone=None):
    return _with_optional({"type": "text", "value": value, "variant": variant}, tone=tone)


def button(label, action, variant="primary", *, pinned=None):
    return _with_optional({"type": "button", "label": label, "variant": variant, "action": action}, pinned=pinned)


def _with_optional(payload, **optional):
    return {**payload, **{key: value for key, value in optional.items() if value is not None}}


def card(title, *, subtitle=None, lines=None, badge=None, image_url=None, action=None, amount=None, buttons=None, tone=None,
         progress=None):
    return _with_optional(
        {"type": "card", "title": title},
        subtitle=subtitle, lines=lines, badge=badge, image_url=image_url, action=action, amount=amount, buttons=buttons,
        tone=tone, progress=progress,
    )


def list_(items, empty_text):
    return {"type": "list", "items": items, "empty_text": empty_text}


def form(id, fields, submit, *, cancel=None):
    return _with_optional({"type": "form", "id": id, "fields": fields, "submit": submit}, cancel=cancel)


def field(key, label, type="text", required=False, *, options=None, value=None, hint=None, placeholder=None,
          visible_when=None, validation=None):
    return _with_optional(
        {"key": key, "label": label, "type": type, "required": required},
        options=options, value=value, hint=hint, placeholder=placeholder, visible_when=visible_when, **(validation or {}),
    )


def menu(items):
    return {"type": "menu", "items": items}


def progress(value, label=None):
    return _with_optional({"type": "progress", "value": value}, label=label)


def container(children):
    return {"type": "container", "children": children}


def screen_response(screen, title, elements, navigation=None, *, subtitle=None, layout=None):
    return _with_optional({
        "schema_version": 1, "screen": screen, "title": title,
        "navigation": navigation, "elements": elements,
    }, subtitle=subtitle, layout=layout)


def steps(title, items):
    return {"type": "steps", "title": title, "items": items}


def switcher(label, options):
    return {"type": "switcher", "label": label, "options": options}


def chips(fills, items):
    return {"type": "chips", "fills": fills, "items": items}


def row(*fields):
    return {"type": "row", "fields": list(fields)}


def alert(title, text, *, tone, action=None):
    return _with_optional({"type": "alert", "title": title, "text": text, "tone": tone}, action=action)


def checklist(key, label, options, value, total_label):
    return {"type": "checklist", "key": key, "label": label, "options": options, "value": value,
            "total_label": total_label, "required": True}


def link(label, action):
    return {"type": "link", "label": label, "action": action}


def list_field(key, label, *, item_placeholder, add_label, suggestions, value):
    return {"type": "list", "key": key, "label": label, "item_placeholder": item_placeholder,
            "add_label": add_label, "suggestions": suggestions, "value": value}


def pdf_viewer(url, filename, *, exportable, sha256=None):
    return _with_optional({"type": "pdf_viewer", "url": url, "filename": filename, "exportable": exportable},
                          sha256=sha256)
