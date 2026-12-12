from .codec import encode

PAGE = {
    "pageRev": 7,
    "items": [float("nan"), {"x": float("inf"), "y": -float("inf")}, 2.25],
    "title": "NaN ∞ Infinity",
    "active": True,
}


def response(path):
    return 200, encode(PAGE if path == "/context" else {"pageRev": 1})
