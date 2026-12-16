# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Read-only surfaces for Codex thread tabs and composer mentions."""
from __future__ import annotations

from pathlib import Path

from .custom_agent_bindings import _canonical_alias_key
from .custom_client import API_ROLES

TAB = "ui://wild-boar-proxy/team"
HTML = "text/html;profile=mcp-app"
TITLE = "Команда WBP"
_PREFIX = "wbp://participants/"
_READ = {"readOnlyHint": True, "openWorldHint": False, "destructiveHint": False}
_COMMANDS = {"orchestrator": "lead", "scanner": "scan", "reasoner": "think",
             "researcher": "research", "planner": "plan", "developer": "code",
             "reviewer": "review", "tester": "test", "": "plain", "free": "free"}


def tools() -> list:
    return [
        {"name": "participants", "title": TITLE, "description": "Участники, роли и черновики для текущего чата.",
         "annotations": _READ,
         "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
         "_meta": {"ui": {"resourceUri": TAB, "visibility": ["app"]},
                   "openai/ui": {"entrypoints": [{"type": "thread"}]}}},
        {"name": "mentions", "title": "Участники WBP", "description": "Поиск по имени, роли или номеру.",
         "inputSchema": {"type": "object", "properties": {"query": {"type": "string", "maxLength": 120}},
                         "additionalProperties": False, "required": ["query"]},
         "annotations": _READ, "_meta": {"ui": {"visibility": ["app"]}}},
    ]


def roster(actors: list) -> dict:
    # Omit private custom instructions. No user prompts, history, account IDs,
    # host context or local paths are needed to draw this tab.
    return {"participants": actors, "roles": [
        {"value": role or "plain", "title": entry[0], "command": "/" + _COMMANDS[role]}
        for role, entry in API_ROLES.items()
    ]}


def links(actors: list, query: str = "") -> list:
    if not isinstance(query, str) or len(query) > 120:
        raise ValueError
    results = []
    prefix = _canonical_alias_key(query).removeprefix("@").strip()
    for i, row in enumerate(actors):
        labels = (row["name"], row["role"], row.get("model", ""), row.get("provider", ""), *row["aliases"])
        if any(prefix in _canonical_alias_key(label) for label in labels):
            results.append({"type": "resource_link", "uri": _PREFIX + str(i + 1),
                            "name": row["name"], "title": f'{row["name"]} · {row["role"]}',
                            "mimeType": "text/plain"})
    return results


def resources(actors: list) -> list:
    result = [{"uri": TAB, "name": TITLE, "mimeType": HTML}]
    result.extend({k: v for k, v in link.items() if k != "type"} for link in links(actors))
    return result


def read(actors: list, uri: str) -> dict:
    if uri == TAB:
        html = Path(__file__).with_name("desktop_panel.html").read_text(encoding="utf-8")
        return {"uri": TAB, "mimeType": HTML, "text": html,
                "_meta": {"ui": {"prefersBorder": False, "csp": {"connectDomains": [], "resourceDomains": []}},
                          "openai/ui": {"preferredDisplayMode": "fullscreen",
                                        "availableDisplayModes": ["fullscreen", "inline"]}}}
    for link, row in zip(links(actors), actors):
        if link["uri"] == uri:
            target = "Модель этого профиля" if row.get("native") else "Внешний исполнитель WBP"
            return {"uri": uri, "mimeType": "text/plain", "text": f"{target} · {link['title']}"}
    raise ValueError
