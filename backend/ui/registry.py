from django.urls import path


_patterns = {}


def screen(pattern):
    def register(handler):
        if pattern in _patterns:
            raise ValueError(f"Motif d’écran déjà enregistré : {pattern}")
        _patterns[pattern] = path(pattern, handler)
        return handler

    return register


def resolve_screen(path_info):
    for pattern in _patterns.values():
        match = pattern.resolve(path_info)
        if match is not None:
            return match
    return None
