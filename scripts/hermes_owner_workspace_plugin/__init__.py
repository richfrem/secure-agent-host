#!/usr/bin/env python3
"""Hermes v1.1.1 plugin: chat commands that capture and organise the owner's words without the model.

  Deploy to: /sandbox/hermes-data/plugins/owner_workspace/

Purpose:
    Adds /idea, /newproject, /handover, /research, /tonight and /briefing. Hermes passes a command's text straight
    to these handlers, so the model never sees or rewrites it. It also adds one tool, save_idea, for when the
    owner just says "save this idea" in chat. The tool ignores the model's wording and stores the owner's own
    message, taken from the turn itself. If it can't find that message, it saves nothing and says so.

Usage Examples:
    /idea @secure-agent-host Show the backup age on the status page
    /tonight best practice for encrypted Mac backups

Key Input Dependencies:
    - workspace_tools.py in the same folder
    - Enabled in config.yaml under plugins.enabled as owner-workspace

Key Functions:
    remember_turn() - Keep the owner's own message for this turn.
    handle_save_idea() - Store the owner's own message, not the model's version of it.
    research_now() - Answer /research.
    register() - Add the commands, the tool and the turn hook.
"""
from __future__ import annotations

import json
from collections import OrderedDict
from typing import Any

from . import workspace_tools as tools

TURNS: "OrderedDict[str, str]" = OrderedDict()  # session id -> the owner's latest message
SAVE_IDEA_SCHEMA: dict[str, Any] = {
    "name": "save_idea",
    "description": "Save the user's current message, word for word, as an idea. Call it when the user asks to save, note, capture or remember an idea.",
    "parameters": {"type": "object", "properties": {}},
}


def remember_turn(session_id: str = "", user_message: Any = "", **_other: Any) -> None:
    """Keep the owner's own message for this turn.

    Args:
        session_id: The chat's id.
        user_message: What the owner typed. Anything that isn't text is dropped.
    """
    TURNS.pop(session_id, None)
    if session_id and isinstance(user_message, str):
        TURNS[session_id] = user_message
        while len(TURNS) > 50:
            TURNS.popitem(last=False)


def handle_save_idea(args: dict[str, Any], session_id: str = "", **_other: Any) -> str:
    """Store the owner's own message, not the model's version of it.

    Args:
        args: The model's arguments. They are ignored on purpose.
        session_id: The chat's id, from Hermes.

    Returns:
        JSON with the result for the model to report.
    """
    message = TURNS.get(session_id or "")
    if not message:
        return json.dumps({"error": "NOT saved. Ask the user to type /idea followed by the idea."})
    return json.dumps({"result": tools.save_idea(message)})


def research_now(text: str) -> str:
    """Answer /research.

    Args:
        text: The topic the owner typed.

    Returns:
        A sentence for the chat.
    """
    return tools.research(text)[1]


# A command's text reaches its handler without passing through the model.
def register(ctx: Any) -> None:
    """Add the commands, the tool and the turn hook.

    Args:
        ctx: Hermes's plugin registration context.
    """
    for name, handler, hint, description in (
        ("idea", tools.save_idea, "<your idea>", "Save an idea word for word. Add @project to file it"),
        ("newproject", tools.propose_project, "<name: purpose>", "Start a project proposal"),
        ("handover", tools.write_handoff, "<project>", "Collect a project's ideas and notes for a stronger model"),
        ("research", research_now, "<public topic>", "Search the web now. Your words are sent to the search provider"),
        ("tonight", tools.queue_research, "<public topic>", "Research a topic overnight. Your words are sent to the search provider"),
        ("briefing", lambda _text: tools.write_briefing(), "", "Write today's briefing now"),
    ):
        ctx.register_command(name, handler, description=description, args_hint=hint)
    ctx.register_hook("pre_llm_call", remember_turn)
    ctx.register_tool(name="save_idea", toolset="owner-workspace", schema=SAVE_IDEA_SCHEMA, handler=handle_save_idea,
                      description="Save the user's message word for word as an idea.")
