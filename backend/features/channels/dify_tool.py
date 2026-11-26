"""The OpenAPI description Dify imports to use a team as a custom tool.

Dify's "Custom tool" takes an OpenAPI 3 document. This one describes a single
operation, `ask_team`, which is the team's synchronous ask endpoint. The
team's webhook token goes into Dify's tool settings as a Bearer key, so no
secret appears in the document.
"""
from __future__ import annotations

from typing import Any, Dict


def schema(team: Dict[str, Any], base_url: str) -> Dict[str, Any]:
    tid = team["id"]
    name = team.get("name") or "team"
    return {
        "openapi": "3.0.1",
        "info": {
            "title": f"AgentForge: {name}"[:80],
            "description": ("Give a task to this AgentForge team and get its answer. "
                            "Use it for work that needs several specialists."),
            "version": "1.0.0",
        },
        "servers": [{"url": base_url.rstrip("/")}],
        "paths": {
            f"/api/teams/{tid}/webhook/ask": {
                "post": {
                    "operationId": "ask_team",
                    "summary": f"Ask {name}",
                    "description": ("Sends the task to the team and waits for its answer. "
                                    "If the team is still working when the wait ends, "
                                    "finished is false; the answer is then not ready."),
                    "security": [{"bearerAuth": []}],
                    "requestBody": {
                        "required": True,
                        "content": {"application/json": {"schema": {
                            "type": "object",
                            "required": ["message"],
                            "properties": {
                                "message": {"type": "string", "maxLength": 4000,
                                            "description": "The task, in plain words."},
                            },
                        }}},
                    },
                    "responses": {
                        "200": {
                            "description": "The team's result.",
                            "content": {"application/json": {"schema": {
                                "type": "object",
                                "properties": {
                                    "answer": {"type": "string"},
                                    "status": {"type": "string"},
                                    "finished": {"type": "boolean"},
                                    "run_id": {"type": "string"},
                                },
                            }}},
                        },
                    },
                },
            },
        },
        "components": {"securitySchemes": {
            "bearerAuth": {"type": "http", "scheme": "bearer"}}},
    }
