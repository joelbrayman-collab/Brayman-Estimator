"""Serve only the appropriate retained change order once signing has started."""
from io import BytesIO

from flask import current_app, send_file

from app.models.signing import DOCUMENT_FAMILY_CHANGE_ORDER
from app.project_controls.pdf import generate_change_order_pdf, sanitize_change_order_filename
from app.services import signing
from app.services.change_order_review import SENT_SIGNING_STATUSES


def change_order_pdf_response(order, org_id, overlay, *, office, back):
    name = sanitize_change_order_filename(order)
    try:
        if overlay.request_status in SENT_SIGNING_STATUSES:
            req = signing.get_signing_request(overlay.request_id, org_id)
            if (req.document_family != DOCUMENT_FAMILY_CHANGE_ORDER or req.source_record_id != order.id
                    or req.status != overlay.request_status):
                raise signing.SigningServiceError(signing.BLOCK_SOURCE_NOT_FOUND)
            # Review links only authorize the original sent for review.
            if office and req.status == "EXECUTED":
                stream = BytesIO(signing.retrieve_executed_artifact_bytes(req.id, org_id))
                name = (name[:-4] if name.lower().endswith(".pdf") else name) + "-signed.pdf"
            else:
                frozen = req.frozen_artifact
                if (not frozen or frozen.organization_id != org_id or frozen.source_record_id != order.id
                        or frozen.document_family != DOCUMENT_FAMILY_CHANGE_ORDER):
                    raise signing.SigningServiceError(signing.BLOCK_ARTIFACT_NOT_RETAINED)
                stream = BytesIO(signing.retrieve_frozen_artifact_bytes(frozen))
        else:
            stream = generate_change_order_pdf(order)
    except signing.SigningServiceError as exc:
        current_app.logger.error("Change order %s PDF unavailable: %s", order.id, exc.code)
        template = current_app.jinja_env.get_template("errors/recovery.html")
        response = current_app.response_class(template.render(
            title="We couldn’t open this change order",
            guidance="The saved copy is unavailable. Ask the office to check the document before signing.",
            destination=back, action="Back to the change order", uncertain=False, signing=False,
        ), status=503, mimetype="text/html")
    else:
        response = send_file(stream, mimetype="application/pdf", as_attachment=office, download_name=name)
    response.cache_control.no_store = True
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response
