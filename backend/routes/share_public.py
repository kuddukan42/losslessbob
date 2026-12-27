"""Token-gated share downloads. Served only by the share server, never by the main API."""

from pathlib import Path

from flask import Blueprint, Response, abort, request, send_file, stream_with_context

from backend import sharing

bp = Blueprint("share_public", __name__)


@bp.route("/api/share/<token>/", methods=["GET"])
def share_listing(token):
    """Serve the self-contained HTML file listing for a share.

    Args:
        token: Share token.
    """
    share = sharing.get_share(token)
    if share is None:
        abort(404)
    base_url = request.url.rstrip("/")
    html = sharing.render_listing(token, share, base_url)
    return Response(html, mimetype="text/html")


@bp.route("/api/share/<token>/file/<path:filename>", methods=["GET"])
def share_file(token, filename):
    """Serve a single audio file from a share (supports Range / 206).

    Args:
        token: Share token.
        filename: Bare filename within the share folder.
    """
    share = sharing.get_share(token)
    if share is None:
        abort(404)
    if filename not in share["files"]:
        abort(404)
    full_path = Path(share["folder_path"]) / filename
    return send_file(full_path, conditional=True, as_attachment=True)


@bp.route("/api/share/<token>/zip", methods=["GET"])
def share_zip(token):
    """Stream the entire share as a ZIP archive (chunked transfer).

    Args:
        token: Share token.
    """
    share = sharing.get_share(token)
    if share is None:
        abort(404)
    lb = share.get("lb_number") or "share"
    disposition = f'attachment; filename="LB-{lb:05d}.zip"' if isinstance(lb, int) else f'attachment; filename="{lb}.zip"'
    return Response(
        stream_with_context(sharing.stream_zip(share["folder_path"], share["files"])),
        mimetype="application/zip",
        headers={"Content-Disposition": disposition},
    )
