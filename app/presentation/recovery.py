"""Browser-only failure pages. No database, customer context, submitted fields or request URLs."""
from flask import current_app, request, url_for
from flask_wtf.csrf import CSRFError

_MESSAGES = {
    400: ("We couldn’t process this form", "Go back and check your entries before submitting again."),
    401: ("Please sign in again", "Your session has ended. Sign in to continue."),
    403: ("You don’t have access to this page", "Check that you’re using the right account or ask your administrator for access."),
    404: ("We couldn’t find this page", "Check the address or open the page again from your account."),
    405: ("This action isn’t available here", "Open the latest version of the page and check the available actions."),
    408: ("The connection timed out", "Check your connection and review the latest changes before trying again."),
    409: ("Something has changed", "Review the latest version before making another change."),
    410: ("This link is no longer available", "Ask the sender for a new link."),
    413: ("The upload is too large", "Go back and choose a smaller file or upload fewer files at a time."),
    415: ("We can’t open this file", "Go back and choose a supported file type."),
    422: ("Check your entries", "Go back and correct the form before submitting again."),
    429: ("Please wait a moment", "There have been too many attempts. Wait a few minutes before trying again."),
    500: ("Something went wrong", "We couldn’t finish this request. Check the latest record before trying again."),
    503: ("Temporarily unavailable", "Please wait a few minutes. Check the latest record before trying again."),
}


def browser_error(error):
    # Keep status and protocol headers (Allow, Retry-After, WWW-Authenticate).
    response = error.get_response()
    if error.response is not None or not 400 <= response.status_code < 600:
        return response
    code = response.status_code
    title, guidance = _MESSAGES.get(code, _MESSAGES[503 if code >= 500 else 400])
    if isinstance(error, CSRFError):
        if error.description == "The referrer header is missing.":
            current_app.logger.info("Form rejected: missing referrer header")
        title = "This page has expired"
        guidance = "This form wasn’t submitted. Open a fresh page and review your entries."
    if request.is_json or request.accept_mimetypes.best == "application/json" or request.path.startswith("/session/"):
        response.set_data(current_app.json.dumps({"error": guidance}))
        response.mimetype = "application/json"
    else:
        supplier = request.blueprint == "supplier_portal"
        field = request.blueprint == "field"
        target = "supplier_portal.login" if supplier else "auth.login"
        if code != 401:
            target = "supplier_portal.home" if supplier else ("field.today" if field else "main.dashboard")
        # Skip normal context processors. A database or account lookup may itself have failed.
        template = current_app.jinja_env.get_template("errors/recovery.html")
        response.set_data(template.render(
            title=title, guidance=guidance, destination=url_for(target),
            action="Sign in" if code == 401 else ("Return to Field" if field else "Go to home"),
            uncertain=request.method not in ("GET", "HEAD") and (code >= 500 or code == 408),
            signing=request.blueprint == "sign",
        ))
        response.mimetype = "text/html"
    response.cache_control.no_store = True
    response.headers["Referrer-Policy"] = "no-referrer"
    current_app.logger.info("Recovery page status=%d endpoint=%s method=%s", code, request.endpoint, request.method)
    return response


def supplier_copy_unavailable(*, destination, action):
    """Return to the authorized project or store without replaying a signature."""
    current_app.logger.warning("Supplier document unavailable at %s", request.endpoint)
    template = current_app.jinja_env.get_template("errors/recovery.html")
    response = current_app.response_class(template.render(
        title="We couldn’t open this document",
        guidance="The saved copy is unavailable. Contact the office for help. You don’t need to sign again.",
        destination=destination, action=action, uncertain=False, signing=False,
    ), status=503, mimetype="text/html")
    response.cache_control.no_store = True
    response.headers["Referrer-Policy"] = "no-referrer"
    return response
