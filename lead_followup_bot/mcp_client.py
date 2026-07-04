"""One choke point for talking to Claude with a remote MCP server attached.

Uses Anthropic's server-side MCP connector: Claude connects directly to
the MCP server's URL, discovers whatever tools it exposes, and decides
which one(s) to call based on the prompt -- we never hardcode tool names,
since those belong to whichever server is plugged in (Composio, Zapier,
a hand-rolled one, doesn't matter).

Docs: https://platform.claude.com/docs/en/agents-and-tools/mcp-connector
"""

import os
from typing import Optional, TypedDict

MODEL = "claude-sonnet-5"
MCP_BETA_HEADER = "mcp-client-2025-11-20"


class MCPCallResult(TypedDict):
    text: str
    tool_calls: list
    tool_errors: list
    error: Optional[str]


def _result_content_to_text(content) -> str:
    """mcp_tool_result content can be a plain string or a list of content
    blocks (usually {"type": "text", "text": ...}) -- normalize either
    into one string for error messages."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            text = getattr(item, "text", None) if not isinstance(item, dict) else item.get("text")
            if text:
                parts.append(text)
        return " ".join(parts) if parts else str(content)
    return str(content)


def call_with_mcp(
    server_url: str,
    server_name: str,
    user_prompt: str,
    system_prompt: str = "",
    token: Optional[str] = None,
    max_tokens: int = 1500,
) -> MCPCallResult:
    """Send one message to Claude with a remote MCP server attached.

    Tool discovery and execution both happen server-side, inside this
    single call -- no manual tool-result round trip needed, same as the
    built-in web_search tool.

    Checks two different things that can each independently fail: whether
    a tool was called at all (tool_calls), and whether the tool itself
    reported success (tool_errors) -- an MCP server can return a
    perfectly valid response that is, at the application level, a
    failure ("insufficient permissions", "recipient invalid"), and that's
    invisible if you only check that a tool_use block exists.
    """
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        return {"text": "", "tool_calls": [], "tool_errors": [], "error": "ANTHROPIC_API_KEY not set"}

    mcp_server: dict = {"type": "url", "url": server_url, "name": server_name}
    if token:
        mcp_server["authorization_token"] = token

    try:
        import anthropic

        client = anthropic.Anthropic()
        response = client.beta.messages.create(
            model=MODEL,
            max_tokens=max_tokens,
            system=system_prompt,
            messages=[{"role": "user", "content": user_prompt}],
            mcp_servers=[mcp_server],
            extra_headers={"anthropic-beta": MCP_BETA_HEADER},
        )
    except Exception as exc:  # noqa: BLE001 — network/auth/server errors all land here
        return {"text": "", "tool_calls": [], "tool_errors": [], "error": str(exc)}

    text_parts = []
    tool_calls = []
    tool_errors = []
    for block in response.content:
        block_type = getattr(block, "type", None)
        if block_type == "text":
            text_parts.append(block.text)
        elif block_type == "mcp_tool_use":
            tool_calls.append(
                {"name": getattr(block, "name", None), "input": getattr(block, "input", None)}
            )
        elif block_type == "mcp_tool_result":
            if getattr(block, "is_error", False):
                tool_errors.append(_result_content_to_text(getattr(block, "content", "")))

    return {
        "text": "".join(text_parts).strip(),
        "tool_calls": tool_calls,
        "tool_errors": tool_errors,
        "error": None,
    }
