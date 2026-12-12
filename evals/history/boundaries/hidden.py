from public import violations

for source in (
    "from demo import foo, cli as c",
    "from .. import cli",
    "from ..cli import run",
    "import demo.cli.app as a",
):
    assert violations("# leading\n" + source) == [("src/demo/core/util.py", 2)], source
assert not violations("from . import cli")
assert not violations("import demo.cli", "core_ext")
assert not violations("from demo import client\n# import demo.cli\ns='import demo.cli'")
