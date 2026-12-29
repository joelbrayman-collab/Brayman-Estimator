"""Office screens for loading a company's customers and pricebook from a spreadsheet, and for taking them back out
(V2-103, V2-032). Office members only; a field-only member is refused. Nothing is written until the person ticks the
confirmation on the preview, and a repeated press creates nothing twice (see app/services/data_import.py)."""
from flask import Blueprint, Response, abort, flash, redirect, render_template, request, url_for

from app.services.organizations import get_current_organization_id
from app.services import data_import as di
from app.services.access_domains import require_office_financial_access

data_import_bp = Blueprint("data_import", __name__, url_prefix="/settings/data")


@data_import_bp.before_request
def _office_only():
    return require_office_financial_access()


def _kind(kind):
    if kind not in di.KINDS:
        abort(404)
    return kind


def _export_kind(kind):
    if kind not in di.KINDS and kind not in di.EXPORT_ONLY:
        abort(404)
    return kind


@data_import_bp.route("/")
def index():
    return render_template("data_import/index.html", kinds=di.KINDS, export_only=di.EXPORT_ONLY, exclusions=di.EXCLUSIONS)


@data_import_bp.route("/archive.zip")
def archive():
    return Response(di.archive_zip(get_current_organization_id()), mimetype="application/zip",
                    headers={"Content-Disposition": "attachment; filename=company-data.zip"})


@data_import_bp.route("/<kind>/template.csv")
def template(kind):
    return Response(di.template_csv(_kind(kind)), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename={kind}-template.csv"})


@data_import_bp.route("/<kind>/export.csv")
def export(kind):
    text = di.export_csv(_export_kind(kind), get_current_organization_id())
    return Response(text, mimetype="text/csv", headers={"Content-Disposition": f"attachment; filename={kind}.csv"})


@data_import_bp.route("/<kind>/import", methods=["GET", "POST"])
def import_preview(kind):
    _kind(kind)
    if request.method == "GET":
        return render_template("data_import/upload.html", kind=kind, spec=di.KINDS[kind])
    upload = request.files.get("file")
    try:
        if upload is None or not upload.filename:
            raise di.ImportFileError("Choose a CSV file first.")
        result = di.preview(kind, get_current_organization_id(), upload.read(di.MAX_BYTES + 1))
    except di.ImportFileError as exc:
        flash(str(exc), "error")
        return render_template("data_import/upload.html", kind=kind, spec=di.KINDS[kind]), 400
    return render_template("data_import/preview.html", kind=kind, spec=di.KINDS[kind], result=result)


@data_import_bp.route("/<kind>/import/confirm", methods=["POST"])
def import_confirm(kind):
    _kind(kind)
    text, digest = request.form.get("csv_text", ""), request.form.get("sha256", "")
    if request.form.get("confirm") != "yes":
        flash("Tick the box to confirm before anything is added.", "error")
        try:
            result = di.preview(kind, get_current_organization_id(), text)
        except di.ImportFileError as exc:
            flash(str(exc), "error")
            return redirect(url_for("data_import.import_preview", kind=kind))
        return render_template("data_import/preview.html", kind=kind, spec=di.KINDS[kind], result=result), 400
    try:
        outcome = di.apply(kind, get_current_organization_id(), text, digest)
    except di.ImportFileError as exc:
        flash(str(exc), "error")
        return redirect(url_for("data_import.import_preview", kind=kind))
    return render_template("data_import/done.html", kind=kind, spec=di.KINDS[kind], outcome=outcome)
