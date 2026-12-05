"""Block recognizable credential literals in supported Codex tool inputs."""

import json
import re
import sys


CREDENTIAL = re.compile(
    r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----"
    r"|\bgh[pousr]_[A-Za-z0-9]{36}\b"
    r"|\bgithub_pat_[A-Za-z0-9_]{70,}\b"
    r"|\bsk-proj-[A-Za-z0-9_-]{40,}"
)


def strings(value):
    pending = [value]
    while pending:
        item = pending.pop()
        if isinstance(item, str):
            yield item
        elif isinstance(item, dict):
            pending.extend(item)
            pending.extend(item.values())
        elif isinstance(item, list):
            pending.extend(item)


def tool_arguments(event):
    if not isinstance(event, dict) or event.get("hook_event_name") != "PreToolUse":
        raise ValueError
    name = event.get("tool_name")
    arguments = event.get("tool_input")
    if not isinstance(name, str) or not isinstance(arguments, dict):
        raise ValueError
    if name in ("Bash", "apply_patch"):
        if not isinstance(arguments.get("command"), str):
            raise ValueError
    elif not name.startswith("mcp__"):
        raise ValueError
    return arguments


def deny(reason):
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": reason,
    }}))


def main():
    try:
        arguments = tool_arguments(json.load(sys.stdin))
    except (ValueError, RecursionError):
        deny("Credential guard received an invalid PreToolUse payload.")
        return
    if any(CREDENTIAL.search(value) for value in strings(arguments)):
        deny("Credential literal blocked. Use a credential reference instead.")


if __name__ == "__main__":
    main()
