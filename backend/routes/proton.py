"""Proton Drive bundle routes: paste LB numbers -> one Drive folder + share link."""

import logging

from flask import Blueprint, jsonify, request

from backend import proton_bundle

_log = logging.getLogger(__name__)

bp = Blueprint("proton", __name__)


@bp.route("/api/proton/status", methods=["GET"])
def proton_status():
    """Uploader location/availability and the remote root bundles go under."""
    return jsonify(proton_bundle.uploader_status())


@bp.route("/api/proton/resolve", methods=["POST"])
def proton_resolve():
    """Resolve a pasted LB list to collection folders (read-only).

    Request JSON: {text: str, include_private?: bool}

    Returns:
        JSON: {items, unmatched, unmatched_count, ok_count, total_bytes, default_name}
    """
    data = request.get_json(force=True) or {}
    lbs, unmatched = proton_bundle.parse_lb_list(str(data.get("text", "")))
    items = proton_bundle.resolve(lbs, bool(data.get("include_private", False)))
    ok = [i for i in items if i["ok"]]
    return jsonify({
        "items": items,
        "unmatched": unmatched[:200],
        "unmatched_count": len(unmatched),
        "ok_count": len(ok),
        "total_bytes": sum(i["bytes"] for i in ok),
        "default_name": proton_bundle.default_name(len(ok)),
    })


@bp.route("/api/proton/bundle", methods=["POST"])
def proton_bundle_start():
    """Upload the resolved folders into one Drive folder, then share it.

    Request JSON: {text: str, name?: str, include_private?: bool,
                   expiry?: none|24h|7d|30d, share?: bool}

    Returns:
        JSON: {id, remote_path, count} (202), or {error} (400).
    """
    data = request.get_json(force=True) or {}
    lbs, _ignored = proton_bundle.parse_lb_list(str(data.get("text", "")))
    items = proton_bundle.resolve(
        lbs, bool(data.get("include_private", False)), with_sizes=False
    )
    ok_count = sum(1 for i in items if i["ok"])
    name = proton_bundle.clean_name(str(data.get("name") or "")) \
        or proton_bundle.default_name(ok_count)
    try:
        result = proton_bundle.start_bundle(
            items, name,
            expiry=str(data.get("expiry", "none")),
            share=bool(data.get("share", True)),
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(result), 202


@bp.route("/api/proton/bundles", methods=["GET"])
def proton_bundles():
    """Bundle history, newest first (includes share links)."""
    return jsonify(proton_bundle.list_bundles())


@bp.route("/api/proton/bundle/<int:bundle_id>/share", methods=["POST"])
def proton_bundle_share(bundle_id: int):
    """Create (or re-fetch) the share link for a finished bundle."""
    try:
        return jsonify(proton_bundle.retry_share(bundle_id))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
