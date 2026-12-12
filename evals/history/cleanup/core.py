import importlib
import sys

importlib.import_module("hypragent.commits")
assert "typer" not in sys.modules
assert "rich" not in sys.modules
