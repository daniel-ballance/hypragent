import json


def response(path):
    records = {
        "first": {"revision": 2, "surfaces": ["chat", "files"]},
        "legacy": {"surfaces": {"revision": 1, "surfaces": ["old"]}},
        "empty": {"revision": 3, "surfaces": []},
        "broken": {"revision": "3", "surfaces": ["wrong"]},
        "partial": {"revision": 4, "surfaces": ["ok", 4]},
    }
    for key, value in records.items():
        if path == f"/threads/{key}/surfaces":
            return 200, json.dumps(value)
    return 503, json.dumps({"revision": 0, "surfaces": ["error"]})
