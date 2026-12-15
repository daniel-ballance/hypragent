"""Negative controls applied only to disposable copies of pinned reference fixes."""

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class PartialFix:
    mistake: str
    module: str
    original: str
    replacement: str

    def apply(self, workspace: Path) -> None:
        path = workspace / "src" / self.module
        source = path.read_text()
        if source.count(self.original) != 1 or self.original == self.replacement:
            raise ValueError(f"Expected one distinct edit in {path} for {self.mistake}")
        path.write_text(source.replace(self.original, self.replacement))


# The original example should still pass. Independent acceptance must reject
# the incomplete behavior, even when the public and dependency checks succeed.
PARTIAL_FIXES = {
    "cleanup": [
        PartialFix(
            "infer the comment prefix only from scissors",
            "hypragent/commits.py",
            "(_SCISSORS_AUTO_RE, _TEMPLATE_AUTO_RE)",
            "(_SCISSORS_AUTO_RE,)",
        ),
    ],
    "numeric": [
        PartialFix(
            "allow coercion of the warmup count",
            "hypragent/stage_config.py",
            "warmup: StrictInt = 1",
            "warmup: int = 1",
        ),
    ],
    "boundaries": [
        PartialFix(
            "check only the first imported name",
            "hypragent/boundaries.py",
            "for alias in node.names:",
            "for alias in node.names[:1]:",
        ),
    ],
    "badges": [
        PartialFix(
            "let saved status overwrite live status",
            "counts.ts",
            "[...saved, ...live]",
            "[...live, ...saved]",
        ),
    ],
    "usage": [
        PartialFix(
            "discard cached reads while preserving the total",
            "message.ts",
            "u.input_tokens_details?.cached_tokens ?? 0",
            "0",
        ),
        PartialFix(
            "accept a JSON array as a usage record",
            "message.ts",
            " || Array.isArray(usage)",
            "",
        ),
    ],
    "handshake": [
        PartialFix(
            "allow fractional protocol versions",
            "protocol.rs",
            " || offer.fract() != 0.0",
            "",
        ),
    ],
    "sessions": [
        PartialFix(
            "leave tied sessions in insertion order",
            "catalog.rs",
            "(std::cmp::Reverse(r.2), r.0)",
            "std::cmp::Reverse(r.2)",
        ),
    ],
    "activity": [
        PartialFix(
            "keep using the largest timestamp for listings",
            "metadata.rs",
            "info(*id, v)",
            "(*id, v.iter().flatten().copied().max().unwrap_or_default())",
        ),
    ],
    "surfaces": [
        PartialFix(
            "accept a stale response after navigation",
            "client.ts",
            "state.thread === thread &&",
            "",
        ),
    ],
    "context": [
        PartialFix(
            "substitute zero for non-finite numbers",
            "codec.py",
            "return None",
            "return 0",
        ),
    ],
}
