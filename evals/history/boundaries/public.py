from pathlib import Path
from tempfile import TemporaryDirectory

from hypragent.config import HypragentConfig
from hypragent.hygiene import check_hygiene


def violations(source, directory="core"):
    rule = {"from": "src/demo/core", "forbid": ["demo.cli"]}
    config = HypragentConfig.model_validate({"boundaries": {"forbid_imports": [rule]}})
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "src/demo" / directory / "util.py"
        path.parent.mkdir(parents=True)
        path.write_text(source)
        report = check_hygiene(Path(tmp), config)
        return [
            (d.path, d.line)
            for d in report.diagnostics
            if d.rule == "hygiene:forbid-import"
        ]


assert violations("import demo.cli") == [("src/demo/core/util.py", 1)]
assert not violations("import demo.other")
