import inspect

from hypragent.commits import cleanup_git_message as clean
from hypragent.commits import validate_commit_message
from hypragent.config import CommitsConfig

assert "cleanup_mode" in inspect.signature(clean).parameters
raw = "\r\n# Header  \r\n\r\nfix: ok\r\n"
assert clean(raw, cleanup_mode="verbatim") == raw.replace("\r\n", "\n")
assert clean(raw, cleanup_mode="whitespace") == "# Header\n\nfix: ok"
assert not validate_commit_message(raw, CommitsConfig(), cleanup_mode="whitespace").ok
cut = "; ------------------------ >8 ------------------------"
msg = f"fix: ok\n; note\n{cut}\n+ diff"
assert clean(msg, comment_prefix=";", cleanup_mode="scissors") == "fix: ok\n; note"
assert clean(msg, comment_prefix=";", cleanup_mode="strip") == "fix: ok"
auto = "# text\n; Please enter the commit message for your changes. Lines starting\n; with ';' will be ignored."
assert clean(auto, comment_prefix="auto", cleanup_mode="strip") == "# text"
