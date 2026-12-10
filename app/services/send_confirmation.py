"""Nothing goes to a client without a confirmation (Joel, 10 Dec 2026).

Every document that is emailed to a client (a change order, a contract, a proposal or customer estimate, a signing
invitation, a final walkthrough invitation) is sent from a form that carries a "Confirm this is ready to send to
<client>" tick box. The server checks it too, so a stray click, a repeated request or a script cannot send without it.
"""

from __future__ import annotations

from flask import current_app, flash, redirect, request

CONFIRM_FIELD = "confirm_ready_to_send"

# Endpoints that email a client. invite / resend are checked by document family (an internal approval goes to Ben).
CLIENT_SEND_ENDPOINTS = {
    "signing_office.send_for_signature",
    "signing_office.send_contract_for_signature",
    "proposals.send_to_client",
    "final_walkthrough.invite",
}
SIGNING_REQUEST_ENDPOINTS = {"signing_office.invite", "signing_office.resend"}
CLIENT_FAMILIES = {"CHANGE_ORDER", "CONTRACT", "QUOTATION"}


def enforced() -> bool:
    """On everywhere except the automated unit-test app, which opts in with REQUIRE_SEND_CONFIRMATION."""
    return bool(current_app.config.get("REQUIRE_SEND_CONFIRMATION", not current_app.testing))


def _signing_request(request_id):
    from app.models.signing import SigningRequest
    from app.services.organizations import get_current_organization_id

    return SigningRequest.query.filter_by(id=request_id, organization_id=get_current_organization_id()).first()


def _recipient_and_is_client():
    """The client's name for the message, and whether this request goes to a client at all."""
    endpoint = request.endpoint
    args = request.view_args or {}
    name = ""
    try:
        if endpoint in SIGNING_REQUEST_ENDPOINTS:
            row = _signing_request(args.get("request_id"))
            if row is None or row.document_family not in CLIENT_FAMILIES:
                return "", False
            name = getattr(getattr(row, "client", None), "name", "") or ""
        elif endpoint == "signing_office.send_for_signature":
            from app.project_controls import repository as repo

            co = repo.get_change_order(args.get("change_order_id"))
            name = co.project.client.name if co and co.project and co.project.client else ""
        elif endpoint == "proposals.send_to_client":
            name = (request.form.get("client_name") or "").strip()
        else:
            from app.models import Project

            project = Project.query.get(args.get("project_id"))
            name = project.client.name if project and project.client else ""
    except Exception:  # noqa: BLE001 - the name is only for the message
        name = ""
    return name or "the client", True


def check_client_send():
    """before_request: refuse a client send that was not confirmed. Nothing is sent."""
    if request.method != "POST" or request.endpoint is None:
        return None
    if request.endpoint not in CLIENT_SEND_ENDPOINTS and request.endpoint not in SIGNING_REQUEST_ENDPOINTS:
        return None
    if not enforced() or (request.form.get(CONFIRM_FIELD) or "").strip() == "yes":
        return None
    recipient, is_client = _recipient_and_is_client()
    if not is_client:
        return None
    flash(f"Confirm this is ready to send to {recipient}. Nothing was sent.", "error")
    return redirect(request.referrer or "/", code=303)
