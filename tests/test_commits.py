"""Spec, property, and real-git tests for Conventional Commits & managed hooks."""

from __future__ import annotations

import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from typer.testing import CliRunner

from hypragent.cli import app
from hypragent.commits import (
    cleanup_git_message,
    rewrite_revert_message,
    validate_commit_message,
)
from hypragent.config import CommitsConfig, HypragentConfig
from hypragent.git_commits import check_git_range
from hypragent.hooks import MANAGED_HOOK_MARKER, check_hooks, sync_hooks

runner = CliRunner()

_DEFAULT_CFG = CommitsConfig()

# All official Conventional Commits 1.0.0 specification examples + FAQ revert example.
_SPEC_EXAMPLES: list[tuple[str, str]] = [
    (
        "breaking-change-footer",
        "feat: allow provided config object to extend other configs\n\n"
        "BREAKING CHANGE: `extends` key in config file is now used for "
        "extending other config files\n",
    ),
    (
        "bang-without-scope",
        "feat!: send an email to the customer when a product is shipped\n",
    ),
    (
        "bang-with-scope",
        "feat(api)!: send an email to the customer when a product is shipped\n",
    ),
    (
        "bang-and-breaking-footer",
        "chore!: drop support for Node 6\n\n"
        "BREAKING CHANGE: use JavaScript features not available in Node 6.\n",
    ),
    ("no-body", "docs: correct spelling of CHANGELOG\n"),
    ("with-scope", "feat(lang): add Polish language\n"),
    (
        "multi-paragraph-and-footers",
        "fix: prevent racing of requests\n\n"
        "Introduce a request id and a reference to latest request. Dismiss\n"
        "incoming responses other than from latest request.\n\n"
        "Remove timeouts which were used to mitigate the racing issue but are\n"
        "obsolete now.\n\n"
        "Reviewed-by: Z\n"
        "Refs: #123\n",
    ),
    ("hash-footer-separator", "fix: guard empty lookup\n\nRefs #133\n"),
    (
        "breaking-change-hyphen-synonym",
        "feat: remove legacy flag\n\nBREAKING-CHANGE: dropped --legacy\n",
    ),
    (
        "faq-revert-with-refs",
        "revert: let us never again speak of the noodle incident\n\n"
        "Refs: 676104e, a215868\n",
    ),
]


@pytest.mark.parametrize(("label", "message"), _SPEC_EXAMPLES)
def test_conventional_commits_spec_examples_pass(label: str, message: str) -> None:
    result = validate_commit_message(message, _DEFAULT_CFG)
    assert result.ok, f"Spec example `{label}` failed: {result.violations}"


def test_pure_spec_mode_allows_arbitrary_and_uppercase_types() -> None:
    spec_only = CommitsConfig(
        allowed_types=None,
        require_lowercase_type=False,
        require_lowercase_scope=False,
        forbid_trailing_period=False,
    )
    assert validate_commit_message("FEAT: add feature.", spec_only).ok
    assert validate_commit_message("custom(API): still valid per Rule 14", spec_only).ok


@pytest.mark.parametrize(
    ("message", "expected_rule"),
    [
        ("", "spec:rule-1"),
        ("Merge the cache layers", "spec:rule-1"),
        ("feat(): empty scope", "spec:rule-4"),
        ("feat:missing space", "spec:rule-5"),
        ("feat:  double space", "spec:rule-5"),
        ("feat:   ", "spec:rule-5"),
        ("feat: add parser\nBody starts on line 2 without blank line", "spec:rule-6"),
        (
            "feat: add parser\n\nBody line 1.\nBREAKING CHANGE: no blank line above",
            "spec:rule-8",
        ),
        ("feat: add parser\n\nRefs:", "spec:rule-8"),
        (
            "feat: change api\n\nbreaking change: lowercase token",
            "spec:rule-12",
        ),
        (
            "feat: change api\n\nBreaking-Change: mixed case token",
            "spec:rule-12",
        ),
        ("feat: change api\n\nBREAKING CHANGE #123", "spec:rule-12"),
        ("feat: change api\n\nBREAKING CHANGE:   ", "spec:rule-12"),
        (
            "feat: change api\n\nBREAKING CHANGE: mid-body\n\nMore body text.",
            "policy:mid-body-breaking-change",
        ),
        ("wip: quick hack", "policy:allowed-types"),
        ("FEAT: loud type", "policy:lowercase-type"),
        ("feat(API): loud scope", "policy:lowercase-scope"),
        ("feat: trailing period.", "policy:trailing-period"),
        ("feat: " + ("a" * 100), "policy:header-length"),
        ("feat: short\n\n" + ("word " * 25), "policy:line-length"),
        ("fixup! feat: squash me", "policy:autosquash"),
    ],
)
def test_individual_spec_and_policy_rules_reject_invalid_messages(
    message: str,
    expected_rule: str,
) -> None:
    result = validate_commit_message(message, _DEFAULT_CFG, is_hook=False)
    assert not result.ok
    rules = {v.rule for v in result.violations}
    assert expected_rule in rules, f"Expected `{expected_rule}`, got {rules}"


def test_long_url_lines_in_body_do_not_trip_line_length() -> None:
    msg = (
        "docs: link upstream design\n\n"
        "See https://example.com/" + ("segment/" * 15) + "spec.html\n"
    )
    assert validate_commit_message(msg, _DEFAULT_CFG).ok


def test_ordinary_prose_wrapping_onto_breaking_change_passes() -> None:
    wrapped_mid = (
        "feat(api): tune timeout\n\n"
        "This update is intentionally not a\n"
        "breaking change\n"
        "for existing clients.\n"
    )
    wrapped_end = (
        "feat(api): tune timeout\n\n"
        "Clarify that this update is not a\n"
        "breaking change\n"
    )
    assert validate_commit_message(wrapped_mid, _DEFAULT_CFG).ok
    assert validate_commit_message(wrapped_end, _DEFAULT_CFG).ok


@pytest.mark.parametrize("token", ["BREAKING CHANGE", "BREAKING-CHANGE"])
def test_bare_uppercase_breaking_change_line_is_flagged_by_policy(token: str) -> None:
    msg = f"feat(api): drop v1\n\nRefs: 1\n{token}\n"
    strict = validate_commit_message(msg, CommitsConfig())
    assert not strict.ok
    assert "policy:bare-breaking-change" in {v.rule for v in strict.violations}

    relaxed = validate_commit_message(
        msg, CommitsConfig(forbid_bare_breaking_change=False)
    )
    assert relaxed.ok


def test_forbid_mid_body_breaking_change_is_configurable() -> None:
    msg = (
        "feat(api): remove v1\n\n"
        "BREAKING CHANGE: v1 endpoints removed\n\n"
        "Migration notes follow.\n"
    )
    strict = validate_commit_message(msg, CommitsConfig())
    assert not strict.ok
    assert {v.rule for v in strict.violations} == {"policy:mid-body-breaking-change"}

    relaxed = validate_commit_message(
        msg, CommitsConfig(forbid_mid_body_breaking_change=False)
    )
    assert relaxed.ok


def test_cli_output_preserves_rule_ids_and_brackets_without_rich_stripping() -> None:
    msg = "feat: support [beta] flag\nMissing blank line before body\n"
    res = runner.invoke(app, ["commits", "check", "--message", msg])
    assert res.exit_code == 1
    assert "[spec:rule-6]" in res.output
    assert "[beta]" in res.output


def test_autosquash_allowed_in_hook_but_rejected_in_ci_check() -> None:
    msg = "fixup! feat(cli): tighten option help"
    hook_res = validate_commit_message(msg, _DEFAULT_CFG, is_hook=True)
    assert hook_res.ok
    assert hook_res.skipped_reason is not None
    assert not validate_commit_message(msg, _DEFAULT_CFG, is_hook=False).ok


def test_commit_signoff_and_body_prose_breaking_change_pass() -> None:
    # `git commit -s` puts Signed-off-by in a trailing paragraph after BREAKING CHANGE.
    signed = (
        "feat(api): drop legacy endpoint\n\n"
        "Remove the deprecated v1 endpoint.\n\n"
        "BREAKING CHANGE: v1 endpoint removed\n\n"
        "Signed-off-by: Alice <alice@example.com>\n"
    )
    assert validate_commit_message(signed, _DEFAULT_CFG).ok

    # Ordinary body prose starting with `Breaking change:` is not a footer.
    prose = (
        "docs(api): clarify upgrade notes\n\n"
        "Breaking change: none in this release.\n\n"
        "See migration guide for details.\n"
    )
    assert validate_commit_message(prose, _DEFAULT_CFG).ok


def test_revert_rewriter_handles_reapply_sha256_multiline_and_dots() -> None:
    sha64 = "a" * 64
    reapply = f'Reapply "feat: add feature"\n\nThis reverts commit {sha64}.\n'
    rewritten_reapply = rewrite_revert_message(reapply, max_header_length=100)
    assert rewritten_reapply == f"revert: reapply feat: add feature\n\nRefs: {sha64}\n"
    assert validate_commit_message(rewritten_reapply, _DEFAULT_CFG).ok

    # Multi-paragraph body with quotes must not be swallowed into subject.
    multi = (
        'Revert "feat: foo"\n\n'
        "This reverts commit 1234567.\n\n"
        'Context mentioning "bar" stays in tail.\n'
    )
    rewritten_multi = rewrite_revert_message(multi, max_header_length=100)
    assert rewritten_multi is not None
    assert rewritten_multi.startswith("revert: feat: foo\n\nRefs: 1234567\n")

    # Period-only subject never rewrites to an invalid trailing-period header.
    dots = 'Revert "..."\n\nThis reverts commit 1234567.\n'
    rewritten_dots = rewrite_revert_message(dots, max_header_length=100)
    assert rewritten_dots is not None
    assert validate_commit_message(rewritten_dots, _DEFAULT_CFG).ok


@settings(max_examples=60, deadline=None)
@given(
    subject=st.text(
        alphabet=st.characters(
            whitelist_categories=("Ll", "Lu", "Nd"), whitelist_characters=" .:-_/"
        ),
        min_size=1,
        max_size=120,
    ).filter(lambda s: s.strip() != "")
)
def test_rewrite_revert_message_always_produces_valid_commit(subject: str) -> None:
    raw = f'Revert "{subject}"\n\nThis reverts commit {"b" * 40}.\n'
    rewritten = rewrite_revert_message(raw, max_header_length=100)
    assert rewritten is not None
    check = validate_commit_message(rewritten, _DEFAULT_CFG)
    assert check.ok, f"Invalid rewrite {rewritten!r}: {check.violations}"


_VALID_TYPES = st.sampled_from(_DEFAULT_CFG.allowed_types or ["feat", "fix"])
_VALID_SCOPES = st.one_of(
    st.none(),
    st.text(
        alphabet=st.characters(
            whitelist_categories=("Ll", "Nd"), whitelist_characters="-_/"
        ),
        min_size=1,
        max_size=14,
    ),
)
_VALID_DESC = st.text(
    alphabet=st.characters(
        whitelist_categories=("Ll", "Lu", "Nd"), whitelist_characters=" -_/"
    ),
    min_size=2,
    max_size=45,
).filter(lambda s: s.strip() != "" and not s[0].isspace() and not s.endswith("."))
_FOOTER_TOKEN = st.from_regex(r"[A-Za-z][A-Za-z0-9-]{1,12}", fullmatch=True).filter(
    lambda t: t.lower() not in {"breaking-change"}
)


@settings(max_examples=80, deadline=None)
@given(
    commit_type=_VALID_TYPES,
    scope=_VALID_SCOPES,
    breaking=st.booleans(),
    description=_VALID_DESC,
    body=st.one_of(st.none(), _VALID_DESC),
    footer_token=_FOOTER_TOKEN,
    footer_sep=st.sampled_from([": ", " #"]),
    footer_val=_VALID_DESC,
)
def test_generated_valid_conventional_commits_always_pass(
    commit_type: str,
    scope: str | None,
    breaking: bool,
    description: str,
    body: str | None,
    footer_token: str,
    footer_sep: str,
    footer_val: str,
) -> None:
    scope_part = f"({scope})" if scope is not None else ""
    bang = "!" if breaking else ""
    header = f"{commit_type}{scope_part}{bang}: {description}"
    parts = [header]
    if body is not None:
        parts.append(body)
    parts.append(f"{footer_token}{footer_sep}{footer_val}")
    message = "\n\n".join(parts) + "\n"

    result = validate_commit_message(message, _DEFAULT_CFG)
    assert result.ok, f"Rejected valid commit {message!r}: {result.violations}"


def test_cleanup_git_message_cuts_scissors_and_respects_custom_comment_char() -> None:
    raw = (
        "feat(core): add cache\n\n"
        "Body paragraph.\n"
        "; comment line\n"
        "; ------------------------ >8 ------------------------\n"
        "diff --git a/x.py b/x.py\n"
        "+not part of commit message\n"
    )
    cleaned = cleanup_git_message(raw, comment_prefix=";", strip_comments=True)
    assert cleaned == "feat(core): add cache\n\nBody paragraph."


def test_cleanup_git_message_handles_whitespace_scissors_verbatim_and_auto() -> None:
    # whitespace mode keeps `#` lines intact (so a `#` first line stays the subject).
    ws_raw = "# heading\n\nfeat: not the subject\n"
    assert cleanup_git_message(ws_raw, cleanup_mode="whitespace") == (
        "# heading\n\nfeat: not the subject"
    )
    ws_check = validate_commit_message(ws_raw, _DEFAULT_CFG, cleanup_mode="whitespace")
    assert not ws_check.ok
    assert ws_check.subject == "# heading"

    # scissors mode cuts at >8 but preserves `#` lines above scissors.
    sc_raw = (
        "feat: keep markdown heading\n\n"
        "# Section\n"
        "# ------------------------ >8 ------------------------\n"
        "diff --git a/a.py b/a.py\n"
    )
    assert cleanup_git_message(sc_raw, cleanup_mode="scissors") == (
        "feat: keep markdown heading\n\n# Section"
    )

    # verbatim mode leaves raw text untouched.
    verb_raw = "# raw\n\n\nline  \n"
    assert cleanup_git_message(verb_raw, cleanup_mode="verbatim") == verb_raw

    # commentChar=auto without scissors detects git's template comment prefix.
    auto_raw = (
        "feat: keep hash\n\n"
        "# literal hash line\n"
        "; Please enter the commit message for your changes. Lines starting\n"
        "; with ';' will be ignored.\n"
    )
    assert cleanup_git_message(
        auto_raw, comment_prefix="auto", cleanup_mode="strip"
    ) == ("feat: keep hash\n\n# literal hash line")


def _git(
    cwd: Path, *args: str, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )


def _install_hermetic_hypragent_shim(repo: Path) -> None:
    """Install a local `.venv/bin/hypragent` shim so hooks run without PATH."""
    venv_bin = repo / ".venv" / "bin"
    venv_bin.mkdir(parents=True, exist_ok=True)
    shim = venv_bin / "hypragent"
    shim.write_text(
        "#!/usr/bin/env sh\n"
        f'exec "{sys.executable}" -c "from hypragent.cli import app; app()" "$@"\n',
        encoding="utf-8",
    )
    shim.chmod(0o755)


def _init_git_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    assert _git(repo, "init", "-b", "main").returncode == 0
    assert _git(repo, "config", "user.name", "Test User").returncode == 0
    assert _git(repo, "config", "user.email", "test@example.com").returncode == 0
    _install_hermetic_hypragent_shim(repo)
    sync_hooks(repo, HypragentConfig(), activate=True)


def test_real_git_hooks_handle_verbose_custom_comment_and_merge(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "real-repo"
    _init_git_repo(repo)
    assert _git(repo, "config", "core.commentChar", ";").returncode == 0

    # 1. Non-conventional message starting with "Merge " fails (no MERGE_HEAD).
    (repo / "a.txt").write_text("v1\n", encoding="utf-8")
    assert _git(repo, "add", "a.txt").returncode == 0
    bad_merge_subject = _git(repo, "commit", "-m", "Merge the cache layers")
    assert bad_merge_subject.returncode != 0

    # Non-interactive `-m` keeps leading `#` lines in git, so hook must reject too.
    leading_hash = _git(repo, "commit", "-m", "# leading comment\n\nfeat: hidden")
    assert leading_hash.returncode != 0

    # 2. git commit -v with custom commentChar ';' and full diff below scissors passes.
    editor = tmp_path / "editor.sh"
    editor.write_text(
        "#!/usr/bin/env sh\n"
        "tmp=$(mktemp)\n"
        'printf "feat(core): initial commit\\n\\nAdds a.txt.\\n" > "$tmp"\n'
        'cat "$1" >> "$tmp"\n'
        'mv "$tmp" "$1"\n',
        encoding="utf-8",
    )
    editor.chmod(0o755)
    env = dict(os.environ, GIT_EDITOR=str(editor))
    verbose_commit = _git(repo, "commit", "-v", env=env)
    assert verbose_commit.returncode == 0, verbose_commit.stderr

    # 3. Real git merge (--no-ff) runs hook with MERGE_HEAD and succeeds.
    assert _git(repo, "checkout", "-b", "feature").returncode == 0
    (repo / "b.txt").write_text("feature\n", encoding="utf-8")
    assert _git(repo, "add", "b.txt").returncode == 0
    assert _git(repo, "commit", "-m", "feat: add b").returncode == 0
    assert _git(repo, "checkout", "main").returncode == 0
    (repo / "c.txt").write_text("main\n", encoding="utf-8")
    assert _git(repo, "add", "c.txt").returncode == 0
    assert _git(repo, "commit", "-m", "chore: add c").returncode == 0
    merge_res = _git(
        repo, "merge", "--no-ff", "feature", "-m", "Merge branch 'feature'"
    )
    assert merge_res.returncode == 0, merge_res.stderr


def test_real_git_hooks_handle_reverts_full_sha_and_fixup(tmp_path: Path) -> None:
    repo = tmp_path / "revert-repo"
    _init_git_repo(repo)
    (repo / "base.txt").write_text("base\n", encoding="utf-8")
    assert _git(repo, "add", "base.txt").returncode == 0
    assert _git(repo, "commit", "-m", "chore: base").returncode == 0

    # 1. Default `git revert --no-edit` rewrites to spec FAQ format with full SHA.
    assert _git(repo, "checkout", "-b", "revert-branch").returncode == 0
    (repo / "d.txt").write_text("to revert\n", encoding="utf-8")
    assert _git(repo, "add", "d.txt").returncode == 0
    assert _git(repo, "commit", "-m", "feat: add d").returncode == 0
    reverted_sha = _git(repo, "rev-parse", "HEAD").stdout.strip()
    assert len(reverted_sha) == 40
    revert_res = _git(repo, "revert", "--no-edit", "HEAD")
    assert revert_res.returncode == 0, revert_res.stderr
    revert_msg = _git(repo, "show", "-s", "--format=%B", "HEAD").stdout
    assert revert_msg.startswith("revert: feat: add d\n\n")
    assert f"Refs: {reverted_sha}" in revert_msg

    # 2. Double-revert rewrites cleanly to `revert: reapply ...`.
    first_revert_sha = _git(repo, "rev-parse", "HEAD").stdout.strip()
    reapply_res = _git(repo, "revert", "--no-edit", "HEAD")
    assert reapply_res.returncode == 0, reapply_res.stderr
    reapply_msg = _git(repo, "show", "-s", "--format=%B", "HEAD").stdout
    assert reapply_msg.startswith("revert: reapply feat: add d\n\n")
    assert "revert: revert:" not in reapply_msg
    assert f"Refs: {first_revert_sha}" in reapply_msg

    # 3. `revert.reference = true` expands abbreviated hash to full 40-char SHA.
    second_revert_sha = _git(repo, "rev-parse", "HEAD").stdout.strip()
    assert _git(repo, "config", "revert.reference", "true").returncode == 0
    ref_revert = _git(repo, "revert", "--no-edit", "HEAD")
    assert ref_revert.returncode == 0, ref_revert.stderr
    ref_msg = _git(repo, "show", "-s", "--format=%B", "HEAD").stdout
    assert ref_msg.startswith("revert: feat: add d\n\n")
    assert "SAY WHY WE ARE REVERTING" not in ref_msg
    assert f"Refs: {second_revert_sha}" in ref_msg
    assert check_git_range(repo, _DEFAULT_CFG, base="main").ok

    # 4. `git commit --fixup` passes hook locally, fails range check before squashing.
    (repo / "e.txt").write_text("fixup\n", encoding="utf-8")
    assert _git(repo, "add", "e.txt").returncode == 0
    fixup_res = _git(repo, "commit", "--fixup", "HEAD")
    assert fixup_res.returncode == 0, fixup_res.stderr
    range_res = check_git_range(repo, _DEFAULT_CFG, base="main")
    assert not range_res.ok
    assert any(
        v.rule == "policy:autosquash"
        for item in range_res.commits
        for v in item.result.violations
    )


def test_range_check_uses_merge_base_and_ignores_ancient_history(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "legacy-repo"
    repo.mkdir()
    assert _git(repo, "init", "-b", "main").returncode == 0
    assert _git(repo, "config", "user.name", "Test User").returncode == 0
    assert _git(repo, "config", "user.email", "test@example.com").returncode == 0

    # Legacy non-conventional commit on main before hypragent adoption.
    (repo / "old.txt").write_text("legacy\n", encoding="utf-8")
    assert _git(repo, "add", "old.txt").returncode == 0
    assert _git(repo, "commit", "-m", "legacy commit message").returncode == 0

    # On main with 0 new commits: checks 0 commits, never fails on ancient history.
    at_base = check_git_range(repo, _DEFAULT_CFG, base="main")
    assert at_base.ok
    assert at_base.checked == 0

    # On feature branch: checks only commits since merge-base with main.
    assert _git(repo, "checkout", "-b", "topic").returncode == 0
    (repo / "new.txt").write_text("clean\n", encoding="utf-8")
    assert _git(repo, "add", "new.txt").returncode == 0
    assert _git(repo, "commit", "-m", "feat: clean topic commit").returncode == 0
    on_topic = check_git_range(repo, _DEFAULT_CFG, base="main")
    assert on_topic.ok
    assert on_topic.checked == 1


def test_hooks_sync_and_check_detect_content_and_permission_drift(
    tmp_path: Path,
) -> None:
    cfg = HypragentConfig()
    assert check_hooks(tmp_path, cfg)

    sync_hooks(tmp_path, cfg, activate=False)
    assert check_hooks(tmp_path, cfg) == []

    commit_hook = tmp_path / ".githooks" / "commit-msg"
    commit_hook.chmod(0o644)
    perm_issues = check_hooks(tmp_path, cfg)
    assert any("not executable" in issue for issue in perm_issues)

    # Tampered managed hook reports drift and is healed by `hooks sync`.
    commit_hook.write_text(
        f"#!/usr/bin/env sh\n{MANAGED_HOOK_MARKER}\necho tampered\n",
        encoding="utf-8",
    )
    commit_hook.chmod(stat.S_IRWXU)
    content_issues = check_hooks(tmp_path, cfg)
    assert any("drifted" in issue for issue in content_issues)

    res = runner.invoke(app, ["hooks", "check", str(tmp_path)])
    assert res.exit_code == 1
    res_sync = runner.invoke(app, ["hooks", "sync", str(tmp_path), "--no-activate"])
    assert res_sync.exit_code == 0
    assert runner.invoke(app, ["hooks", "check", str(tmp_path)]).exit_code == 0

    # Unmanaged custom hook is protected unless `--force` is passed.
    custom_text = "#!/usr/bin/env sh\necho custom hook\n"
    commit_hook.write_text(custom_text, encoding="utf-8")
    commit_hook.chmod(0o755)
    conflict = runner.invoke(app, ["hooks", "sync", str(tmp_path), "--no-activate"])
    assert conflict.exit_code == 1
    assert commit_hook.read_text(encoding="utf-8") == custom_text
    forced = runner.invoke(
        app, ["hooks", "sync", str(tmp_path), "--no-activate", "--force"]
    )
    assert forced.exit_code == 0
    assert check_hooks(tmp_path, cfg) == []

    # Disabling `rewrite_revert_hook` removes stale managed prepare-commit-msg.
    no_revert_cfg = HypragentConfig(commits=CommitsConfig(rewrite_revert_hook=False))
    assert any("stale" in issue for issue in check_hooks(tmp_path, no_revert_cfg))
    sync_hooks(tmp_path, no_revert_cfg, activate=False)
    assert not (tmp_path / ".githooks" / "prepare-commit-msg").exists()


def test_commits_cli_rejects_option_injection_and_invalid_flag_combos(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "flags-repo"
    _init_git_repo(repo)
    assert runner.invoke(app, ["commits", "check", str(repo), "--hook"]).exit_code == 2
    assert (
        runner.invoke(
            app,
            ["commits", "check", str(repo), "--base", "main", "--rev-range", "A..B"],
        ).exit_code
        == 2
    )
    assert (
        runner.invoke(
            app, ["commits", "check", str(repo), "--rev-range", "--all"]
        ).exit_code
        == 2
    )


def test_hook_wrapper_prefers_project_venv_over_global_path(tmp_path: Path) -> None:
    repo = tmp_path / "locked-repo"
    _init_git_repo(repo)
    marker = tmp_path / "invoked.txt"

    venv_bin = repo / ".venv" / "bin"
    venv_bin.mkdir(parents=True, exist_ok=True)
    local_bin = venv_bin / "hypragent"
    local_bin.write_text(
        f"#!/usr/bin/env sh\necho 'local-venv' > {marker}\n",
        encoding="utf-8",
    )
    local_bin.chmod(0o755)

    global_bin_dir = tmp_path / "global-bin"
    global_bin_dir.mkdir()
    global_bin = global_bin_dir / "hypragent"
    global_bin.write_text(
        f"#!/usr/bin/env sh\necho 'global-path' > {marker}\n",
        encoding="utf-8",
    )
    global_bin.chmod(0o755)

    msg_file = tmp_path / "COMMIT_EDITMSG"
    msg_file.write_text("feat: test hook precedence\n", encoding="utf-8")
    env = dict(os.environ, PATH=f"{global_bin_dir}:{os.environ.get('PATH', '')}")
    res = subprocess.run(
        [str(repo / ".githooks" / "commit-msg"), str(msg_file)],
        cwd=repo,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    assert res.returncode == 0, res.stderr
    assert marker.read_text(encoding="utf-8").strip() == "local-venv"
