"""Checks that a commit message follows Conventional Commits, for example "feat: add the login form".

The commit-msg hook runs it with --message-file and the file that holds the message.
"""

import re
import sys

TYPES = ["build", "chore", "ci", "docs", "feat", "fix", "perf", "refactor", "revert", "style", "test"]
MESSAGE = re.compile(rf"({'|'.join(TYPES)})(\([\w-]+\))?!?: \S.*")
MAX_LENGTH = 72
# Made by git itself.
SKIPPED = ("Merge ", "Revert ", "fixup! ", "squash! ", "amend! ")


def subject(message):
    for line in message.splitlines():
        if line.strip() and not line.startswith("#"):
            return line.strip()
    return ""


def message_errors(message):
    first = subject(message)
    if first.startswith(SKIPPED) or (MESSAGE.fullmatch(first) and len(first) <= MAX_LENGTH):
        return []
    return [
        f'Commit message "{first}" is not valid. Expected a Conventional Commit such as '
        f'"feat: add the login form" or "fix(api): reject empty queries": a type '
        f"({', '.join(TYPES)}), an optional scope, a colon, a space and a description, "
        f"at most {MAX_LENGTH} characters."
    ]


def main():
    with open(sys.argv[2], encoding="utf-8") as stream:
        errors = message_errors(stream.read())
    for error in errors:
        print(error, file=sys.stderr)
    if errors:
        sys.exit(1)


if __name__ == "__main__":
    main()
