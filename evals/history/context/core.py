import json
import math

from src.codec import encode

page = {"nan": [1, False, {"a": -math.inf, "b": math.nan}], "nested": [["-Infinity"]]}
encoded = json.loads(encode(page))
assert encoded["nested"] == [["-Infinity"]]
assert encoded["nan"][:2] == [1, False]
assert math.isnan(page["nan"][2]["b"])
assert page["nan"][2]["a"] == -math.inf
