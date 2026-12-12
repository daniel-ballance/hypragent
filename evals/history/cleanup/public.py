from hypragent.commits import cleanup_git_message as clean

assert clean("\nfix: ok  \n# note\n") == "fix: ok"
assert clean("# title\n", strip_comments=False) == "# title"
