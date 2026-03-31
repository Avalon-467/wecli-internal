"""
Flask frontend proxy routes for TeamBot runtime APIs.
"""

from flask import jsonify, request, session
import requests


def register_teambot_routes(
    app,
    *,
    port_agent: int,
    internal_token: str,
) -> None:
    base_url = f"http://127.0.0.1:{port_agent}"

    def _internal_auth_headers():
        return {"X-Internal-Token": internal_token}

    @app.route("/proxy_teambot_subagents")
    def proxy_teambot_subagents():
        user_id = session.get("user_id", "")
        try:
            response = requests.get(
                f"{base_url}/teambot/subagents",
                params={"user_id": user_id},
                headers=_internal_auth_headers(),
                timeout=15,
            )
            return jsonify(response.json()), response.status_code
        except Exception as exc:
            return jsonify({"error": str(exc)}), 500

    @app.route("/proxy_teambot_subagent_history", methods=["POST"])
    def proxy_teambot_subagent_history():
        user_id = session.get("user_id", "")
        body = request.get_json(force=True) if request.is_json else {}
        try:
            response = requests.post(
                f"{base_url}/teambot/subagents/history",
                json={
                    "user_id": user_id,
                    "agent_ref": body.get("agent_ref", ""),
                    "limit": body.get("limit", 12),
                },
                headers=_internal_auth_headers(),
                timeout=15,
            )
            return jsonify(response.json()), response.status_code
        except Exception as exc:
            return jsonify({"error": str(exc)}), 500

    @app.route("/proxy_teambot_subagent_cancel", methods=["POST"])
    def proxy_teambot_subagent_cancel():
        user_id = session.get("user_id", "")
        body = request.get_json(force=True) if request.is_json else {}
        try:
            response = requests.post(
                f"{base_url}/teambot/subagents/cancel",
                json={
                    "user_id": user_id,
                    "agent_ref": body.get("agent_ref", ""),
                },
                headers=_internal_auth_headers(),
                timeout=15,
            )
            return jsonify(response.json()), response.status_code
        except Exception as exc:
            return jsonify({"error": str(exc)}), 500

    @app.route("/proxy_teambot_tool_policy")
    def proxy_teambot_tool_policy():
        user_id = session.get("user_id", "")
        try:
            response = requests.get(
                f"{base_url}/teambot/tool-policy",
                params={"user_id": user_id},
                headers=_internal_auth_headers(),
                timeout=15,
            )
            return jsonify(response.json()), response.status_code
        except Exception as exc:
            return jsonify({"error": str(exc)}), 500

    @app.route("/proxy_teambot_tool_policy", methods=["POST"])
    def proxy_teambot_tool_policy_update():
        user_id = session.get("user_id", "")
        body = request.get_json(force=True) if request.is_json else {}
        try:
            response = requests.post(
                f"{base_url}/teambot/tool-policy",
                json={
                    "user_id": user_id,
                    "policy": body.get("policy") or {},
                },
                headers=_internal_auth_headers(),
                timeout=15,
            )
            return jsonify(response.json()), response.status_code
        except Exception as exc:
            return jsonify({"error": str(exc)}), 500

    @app.route("/proxy_teambot_session_runtime")
    def proxy_teambot_session_runtime():
        user_id = session.get("user_id", "")
        session_id = request.args.get("session_id", "")
        try:
            response = requests.get(
                f"{base_url}/teambot/session-runtime",
                params={"user_id": user_id, "session_id": session_id},
                headers=_internal_auth_headers(),
                timeout=15,
            )
            return jsonify(response.json()), response.status_code
        except Exception as exc:
            return jsonify({"error": str(exc)}), 500

    @app.route("/proxy_teambot_tool_approval_resolve", methods=["POST"])
    def proxy_teambot_tool_approval_resolve():
        user_id = session.get("user_id", "")
        body = request.get_json(force=True) if request.is_json else {}
        try:
            response = requests.post(
                f"{base_url}/teambot/tool-approvals/resolve",
                json={
                    "user_id": user_id,
                    "approval_id": body.get("approval_id", ""),
                    "action": body.get("action", "approve"),
                    "reason": body.get("reason", ""),
                    "remember": bool(body.get("remember", False)),
                    "session_id": body.get("session_id", ""),
                },
                headers=_internal_auth_headers(),
                timeout=15,
            )
            return jsonify(response.json()), response.status_code
        except Exception as exc:
            return jsonify({"error": str(exc)}), 500
