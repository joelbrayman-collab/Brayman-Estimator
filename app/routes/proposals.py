from datetime import datetime

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, send_file, session, url_for

from app import db
from app.models.estimate import Estimate, EstimateVersion
from app.models.brand_profile import ProposalBrandSnapshot
from app.models.project import Project
from app.models.proposal import (
    PROPOSAL_STATUSES,
    Proposal,
    ProposalLineItem,
    ProposalSection,
    ProposalTemplate,
)
from app.services.brand_profile import (
    BrandProfileServiceError,
    brand_logo_filesystem_path,
    brand_logo_mimetype,
    get_proposal_brand_render_context,
)
from app.services.organizations import get_current_organization_id
from app.services.proposal_pdf import (
    generate_proposal_pdf,
    sanitize_pdf_filename,
)
from app.services.proposals import (
    ProposalServiceError,
    build_proposal_snapshot,
    create_proposal,
    get_active_templates,
    get_default_template,
    get_estimate_and_version,
    is_proposal_immutable,
    suggest_next_proposal_number,
    update_proposal,
    update_proposal_line_item,
    update_proposal_status,
)
from app.services.proposal_acceptance import (
    ProposalAcceptanceError,
    acceptance_for,
    decline_for,
    current_link,
    estimate_sign_off_blockers,
    proposal_content_sha256,
    proposal_send_blockers,
    record_office_acceptance,
    send_proposal_to_client,
    sign_off_estimate,
    withdraw_link_after_change,
)
from app.models.proposal_acceptance import OFFICE_ACCEPTANCE_CHANNELS

proposals_bp = Blueprint("proposals", __name__)

# Joel, 17 Oct 2026: a proposal is issued only by sending it to the client from
# CalibraytAI, and accepted only by the client (or recorded by the office).
ISSUED_BY_FLOW_ONLY = ("Issued", "Accepted")
ISSUED_BY_FLOW_MESSAGE = (
    "A proposal is issued by sending it to the client from CalibraytAI, and accepted when the "
    "client accepts it. Use Send proposal to client on the proposal page."
)
OFFICE_STATUSES = tuple(s for s in PROPOSAL_STATUSES if s not in ISSUED_BY_FLOW_ONLY)


def _parse_date(value):
    value = (value or "").strip()
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        raise ProposalServiceError("Choose a valid expiry date and try again.") from None


def _bool_field(name, default=False):
    if request.method != "POST":
        return default
    return request.form.get(name) == "on" or request.form.get(name) == "1"


def _proposal_form_from_request():
    return {
        "proposal_number": request.form.get("proposal_number", "").strip(),
        "proposal_template_id": request.form.get("proposal_template_id", "").strip(),
        "title": request.form.get("title", "").strip(),
        "status": request.form.get("status", "Draft").strip(),
        "client_name": request.form.get("client_name", "").strip(),
        "client_company": request.form.get("client_company", "").strip(),
        "client_address": request.form.get("client_address", "").strip(),
        "client_email": request.form.get("client_email", "").strip(),
        "client_phone": request.form.get("client_phone", "").strip(),
        "project_name": request.form.get("project_name", "").strip(),
        "project_address": request.form.get("project_address", "").strip(),
        "intro_text": request.form.get("intro_text", "").strip(),
        "scope_intro": request.form.get("scope_intro", "").strip(),
        "exclusions": request.form.get("exclusions", "").strip(),
        "clarifications": request.form.get("clarifications", "").strip(),
        "schedule_text": request.form.get("schedule_text", "").strip(),
        "payment_terms": request.form.get("payment_terms", "").strip(),
        "warranty_text": request.form.get("warranty_text", "").strip(),
        "acceptance_text": request.form.get("acceptance_text", "").strip(),
        "show_detailed_pricing": _bool_field("show_detailed_pricing"),
        "show_section_totals": _bool_field("show_section_totals"),
        "show_allowances": _bool_field("show_allowances"),
        "show_tax": _bool_field("show_tax"),
        "valid_until": request.form.get("valid_until", "").strip(),
    }


def _proposal_form_from_snapshot(estimate, version, template, proposal_number):
    snapshot = build_proposal_snapshot(estimate, version, template)
    return {
        "proposal_number": proposal_number,
        "proposal_template_id": str(template.id),
        "title": snapshot["title"],
        "status": "Draft",
        "client_name": snapshot["client_name"] or "",
        "client_company": snapshot.get("client_company") or "",
        "client_address": snapshot.get("client_address") or "",
        "client_email": snapshot.get("client_email") or "",
        "client_phone": snapshot.get("client_phone") or "",
        "project_name": snapshot["project_name"] or "",
        "project_address": snapshot.get("project_address") or "",
        "intro_text": snapshot.get("intro_text") or "",
        "scope_intro": snapshot.get("scope_intro") or "",
        "exclusions": snapshot.get("exclusions") or "",
        "clarifications": snapshot.get("clarifications") or "",
        "schedule_text": snapshot.get("schedule_text") or "",
        "payment_terms": snapshot.get("payment_terms") or "",
        "warranty_text": snapshot.get("warranty_text") or "",
        "acceptance_text": snapshot.get("acceptance_text") or "",
        "show_detailed_pricing": snapshot.get("show_detailed_pricing", True),
        "show_section_totals": snapshot.get("show_section_totals", True),
        "show_allowances": snapshot.get("show_allowances", True),
        "show_tax": snapshot.get("show_tax", True),
        "valid_until": snapshot["valid_until"].isoformat() if snapshot.get("valid_until") else "",
        "subtotal": snapshot["subtotal"],
        "overhead_amount": snapshot["overhead_amount"],
        "profit_amount": snapshot["profit_amount"],
        "tax_amount": snapshot["tax_amount"],
        "total": snapshot["total"],
        "estimate_number": snapshot["estimate_number"],
        "estimate_version_number": snapshot["estimate_version_number"],
        "estimate_version_label": snapshot.get("estimate_version_label") or "",
    }


def _proposal_form_from_model(proposal):
    return {
        "proposal_number": proposal.proposal_number,
        "proposal_template_id": str(proposal.proposal_template_id),
        "title": proposal.title,
        "status": proposal.status,
        "client_name": proposal.client_name or "",
        "client_company": proposal.client_company or "",
        "client_address": proposal.client_address or "",
        "client_email": proposal.client_email or "",
        "client_phone": proposal.client_phone or "",
        "project_name": proposal.project_name or "",
        "project_address": proposal.project_address or "",
        "intro_text": proposal.intro_text or "",
        "scope_intro": proposal.scope_intro or "",
        "exclusions": proposal.exclusions or "",
        "clarifications": proposal.clarifications or "",
        "schedule_text": proposal.schedule_text or "",
        "payment_terms": proposal.payment_terms or "",
        "warranty_text": proposal.warranty_text or "",
        "acceptance_text": proposal.acceptance_text or "",
        "show_detailed_pricing": proposal.show_detailed_pricing,
        "show_section_totals": proposal.show_section_totals,
        "show_allowances": proposal.show_allowances,
        "show_tax": proposal.show_tax,
        "valid_until": proposal.valid_until.isoformat() if proposal.valid_until else "",
        "subtotal": proposal.subtotal,
        "overhead_amount": proposal.overhead_amount,
        "profit_amount": proposal.profit_amount,
        "tax_amount": proposal.tax_amount,
        "total": proposal.total,
        "estimate_number": proposal.estimate_number,
        "estimate_version_number": proposal.estimate_version_number,
        "estimate_version_label": proposal.estimate_version_label or "",
    }


def _customer_issue_context(proposal):
    """Ben's approval of the customer estimate for issue (CaliSIGN internal approval, 3 Nov 2026)."""
    from flask_login import current_user

    from app.services import internal_approval as IA
    from app.services.financial_access import can_issue_customer_estimate

    org_id = get_current_organization_id()
    if proposal.estimate is not None:  # review SF2: a signed copy whose filing failed is filed now
        IA.file_missing_signed_copies(IA.customer_estimate_revisions(proposal.estimate))
    status = None
    try:
        status = IA.customer_issue_status(proposal)
    except Exception:  # noqa: BLE001 - the status line never breaks the proposal page
        current_app.logger.exception("Customer issue status not available for proposal %s", proposal.id)
    rows = []
    if proposal.estimate is not None:
        rows = [{"revision": r, "status": IA.status_of(r)}
                for r in reversed(IA.customer_estimate_revisions(proposal.estimate)) if r.proposal_id == proposal.id]
    from flask_login import current_user as _cu

    from app.services import proposal_review_flow as RF

    candidates = RF.reviewer_candidates(org_id, exclude_user_id=getattr(_cu, "id", None)) \
        if can_issue_customer_estimate(_cu, org_id) else []
    return {"review_candidates": candidates, "review_default": RF.default_reviewer(candidates),
            "customer_issue": status, "customer_issue_revisions": rows,
            "customer_issue_can_act": can_issue_customer_estimate(current_user, org_id),
            "customer_issue_freezable": proposal.status in IA.CUSTOMER_ESTIMATE_FREEZABLE}


def _safe_send_status(proposal):
    try:
        return send_status_for(proposal)
    except Exception:  # noqa: BLE001 - a status line must never break the proposal page
        return None


def send_status_for(proposal):
    from app.services.proposal_acceptance import send_status

    return send_status(proposal)


def _flow_context(proposal):
    """Send-to-client and acceptance state for the proposal page."""
    from app.services.proposal_acceptance import reminder_context

    link_url = None
    if session.get("proposal_link_for") == proposal.id:
        link_url = session.get("proposal_link_url")
    gaps = []
    acc = acceptance_for(proposal)
    if acc is not None and not acc.contract_id and proposal.estimate_version is not None and proposal.estimate is not None:
        from flask_login import current_user as _user

        from app.services.contract_readiness import contract_gaps

        try:
            gaps = contract_gaps(proposal.estimate.project, proposal.estimate_version, proposal,
                                 organization_id=proposal.organization_id, user=_user,
                                 block_code=acc.contract_block_code if acc.contract_block_code not in
                                 (None, "MISSING_COMMERCIAL_FACTS", "NOT_GENERATED", "CONTRACT_GENERATION_ERROR") else None)
        except Exception:  # noqa: BLE001 - guidance never breaks the proposal page
            gaps = []
    from app.services.contract_revision import info as _rev_info, revisions as _revisions

    _rows = _revisions(proposal.id, proposal.organization_id)
    _current = _rev_info(_rows[-1], proposal.organization_id)["current"] if _rows else None
    _meta = _rev_info(_current, proposal.organization_id) if _current is not None else None
    return {
        "contract_revision": _meta,
        "contract_gaps": gaps,
        "send_blockers": proposal_send_blockers(proposal),
        "client_link": current_link(proposal),
        "client_link_url": link_url,
        "send_status": _safe_send_status(proposal),
        "reminder": reminder_context(proposal),
        "acceptance": acceptance_for(proposal),
        "decline": decline_for(proposal),
        "acceptance_channels": OFFICE_ACCEPTANCE_CHANNELS,
        "signed_off": bool(proposal.estimate_version and proposal.estimate_version.signed_off_at),
        **_customer_issue_context(proposal),
    }


def _office_proposals():
    """Use the same company boundary for the register, documents and actions."""
    org_id = get_current_organization_id()
    return (
        Proposal.query.join(ProposalTemplate, Proposal.proposal_template_id == ProposalTemplate.id)
        .outerjoin(Estimate, Proposal.estimate_id == Estimate.id)
        .outerjoin(EstimateVersion, Proposal.estimate_version_id == EstimateVersion.id)
        .outerjoin(Project, Estimate.project_id == Project.id)
        .outerjoin(ProposalBrandSnapshot, ProposalBrandSnapshot.proposal_id == Proposal.id)
        .filter(
            Proposal.organization_id == org_id,
            ProposalTemplate.organization_id == org_id,
            db.or_(Proposal.estimate_id.is_(None),
                   db.and_(Estimate.organization_id == org_id, Project.organization_id == org_id)),
            db.or_(Proposal.estimate_version_id.is_(None), EstimateVersion.estimate_id == Proposal.estimate_id),
            db.or_(ProposalBrandSnapshot.id.is_(None), ProposalBrandSnapshot.organization_id == org_id),
        )
    )


def _get_scoped_proposal_or_404(id):
    return _office_proposals().filter(Proposal.id == id).first_or_404()


@proposals_bp.route("/proposals/")
@proposals_bp.route("/proposals")
def list_proposals():
    proposals = _office_proposals().order_by(Proposal.created_at.desc()).all()
    return render_template("proposals/list.html", proposals=proposals)


@proposals_bp.route(
    "/estimates/<int:estimate_id>/versions/<int:version_id>/proposals/new",
    methods=["GET", "POST"],
)
def create_proposal_route(estimate_id, version_id):
    estimate, version = get_estimate_and_version(estimate_id, version_id)
    if estimate is None or version is None:
        abort(404)

    templates = get_active_templates()
    default_template = get_default_template()

    if not templates:
        flash("Create an active proposal template before creating a proposal.", "error")
        return redirect(url_for("proposal_templates.create_template"))

    if request.method == "POST":
        form = _proposal_form_from_request()
        template_id = request.form.get("proposal_template_id", type=int)
        template = ProposalTemplate.query.filter_by(
            id=template_id,
            organization_id=get_current_organization_id(),
            is_active=True,
        ).first()

        try:
            if template is None:
                raise ProposalServiceError(
                    "Select an active proposal template."
                )
            if form["status"] in ISSUED_BY_FLOW_ONLY:
                raise ProposalServiceError(ISSUED_BY_FLOW_MESSAGE)
            proposal = create_proposal(
                estimate=estimate,
                version=version,
                template=template,
                title=form["title"],
                proposal_number=form["proposal_number"],
                status=form["status"] or "Draft",
                valid_until=_parse_date(form["valid_until"]),
                overrides={
                    "client_name": form["client_name"],
                    "client_company": form["client_company"] or None,
                    "client_address": form["client_address"] or None,
                    "client_email": form["client_email"] or None,
                    "client_phone": form["client_phone"] or None,
                    "project_name": form["project_name"],
                    "project_address": form["project_address"] or None,
                    "intro_text": form["intro_text"],
                    "scope_intro": form["scope_intro"],
                    "exclusions": form["exclusions"],
                    "clarifications": form["clarifications"],
                    "schedule_text": form["schedule_text"],
                    "payment_terms": form["payment_terms"] or None,
                    "warranty_text": form["warranty_text"] or None,
                    "acceptance_text": form["acceptance_text"] or None,
                    "show_detailed_pricing": form["show_detailed_pricing"],
                    "show_section_totals": form["show_section_totals"],
                    "show_allowances": form["show_allowances"],
                    "show_tax": form["show_tax"],
                    "title": form["title"],
                },
            )
        except (ProposalServiceError, ValueError) as exc:
            flash(str(exc), "error")
            form["subtotal"] = version.subtotal
            form["overhead_amount"] = version.overhead_amount
            form["profit_amount"] = version.profit_amount
            form["tax_amount"] = version.tax_amount
            form["total"] = version.total
            form["estimate_number"] = estimate.estimate_number
            form["estimate_version_number"] = version.version_number
            form["estimate_version_label"] = version.version_label or ""
            return render_template(
                "proposals/form.html",
                form=form,
                estimate=estimate,
                version=version,
                templates=templates,
                statuses=OFFICE_STATUSES,
                proposal=None,
            )

        flash("Proposal created.", "success")
        return redirect(url_for("proposals.view_proposal", id=proposal.id))

    template = default_template or templates[0]
    form = _proposal_form_from_snapshot(
        estimate,
        version,
        template,
        suggest_next_proposal_number(
            organization_id=estimate.project.organization_id
        ),
    )
    return render_template(
        "proposals/form.html",
        form=form,
        estimate=estimate,
        version=version,
        templates=templates,
        statuses=OFFICE_STATUSES,
        proposal=None,
    )


def _preview_section_rows(proposal):
    rows = []
    for section in proposal.sections:
        line_items = [
            item
            for item in section.line_items
            if item.is_customer_visible_line
            and (proposal.show_allowances or item.item_type != "Allowance")
        ]
        rows.append({"section": section, "line_items": line_items})
    return rows


@proposals_bp.route("/proposals/<int:id>")
def view_proposal(id):
    proposal = _get_scoped_proposal_or_404(id)
    editing_item_id = request.args.get("edit_item", type=int)
    item_edit_form = None
    immutable = is_proposal_immutable(proposal)

    if editing_item_id is not None and not immutable:
        item = (
            ProposalLineItem.query.join(ProposalSection)
            .filter(
                ProposalLineItem.id == editing_item_id,
                ProposalSection.proposal_id == proposal.id,
            )
            .first()
        )
        if item is not None:
            item_edit_form = {
                "description": item.description,
                "quantity": f"{item.quantity}",
                "unit": item.unit,
                "unit_cost": f"{item.unit_cost}",
                "markup_percent": f"{item.markup_percent:.2f}",
                "notes": item.notes or "",
            }
        else:
            editing_item_id = None
    else:
        editing_item_id = None

    return render_template(
        "proposals/detail.html",
        proposal=proposal,
        editing_item_id=editing_item_id,
        item_edit_form=item_edit_form,
        proposal_immutable=immutable,
        **_flow_context(proposal),
    )


@proposals_bp.route("/proposals/<int:id>/preview")
def preview_proposal(id):
    proposal = _get_scoped_proposal_or_404(id)
    try:
        brand = get_proposal_brand_render_context(proposal)
    except BrandProfileServiceError:
        abort(404)
    logo_url = None
    if brand.has_logo and brand_logo_filesystem_path(brand) is not None:
        logo_url = url_for("proposals.proposal_brand_logo", id=proposal.id)
    return render_template(
        "proposals/preview.html",
        proposal=proposal,
        template=proposal.proposal_template,
        brand=brand,
        logo_url=logo_url,
        section_rows=_preview_section_rows(proposal),
    )


@proposals_bp.route("/proposals/<int:id>/brand-logo")
def proposal_brand_logo(id):
    proposal = _get_scoped_proposal_or_404(id)
    try:
        brand = get_proposal_brand_render_context(proposal)
    except BrandProfileServiceError:
        abort(404)
    path = brand_logo_filesystem_path(brand)
    if path is None:
        abort(404)
    return send_file(
        path,
        mimetype=brand_logo_mimetype(brand),
        as_attachment=False,
        max_age=0,
    )


@proposals_bp.route("/proposals/<int:id>/pdf")
def download_proposal_pdf(id):
    proposal = _get_scoped_proposal_or_404(id)
    # Joel, 17 Oct 2026: only a proposal sent from CalibraytAI goes to a client; every other copy says so on each page.
    pdf_buffer = generate_proposal_pdf(proposal, office_copy=proposal.status not in ISSUED_BY_FLOW_ONLY)
    from io import BytesIO as _BytesIO

    from app.models.construction_drawing import ATTACH_PROPOSAL
    from app.services.construction_drawings import append_drawings, current_attachment

    attachment = current_attachment(ATTACH_PROPOSAL, proposal.id)
    if attachment is not None:
        pdf_buffer = _BytesIO(append_drawings(pdf_buffer.getvalue(), attachment))
    filename = sanitize_pdf_filename(proposal)
    return send_file(
        pdf_buffer,
        mimetype="application/pdf",
        as_attachment=True,
        download_name=filename,
    )


@proposals_bp.route(
    "/proposals/<int:id>/sections/<int:section_id>/items/<int:item_id>/edit",
    methods=["POST"],
)
def edit_proposal_line_item(id, section_id, item_id):
    proposal = _get_scoped_proposal_or_404(id)
    section = ProposalSection.query.filter_by(
        id=section_id,
        proposal_id=proposal.id,
    ).first_or_404()
    item = ProposalLineItem.query.filter_by(
        id=item_id,
        proposal_section_id=section.id,
    ).first_or_404()

    form = {
        "description": request.form.get("description", "").strip(),
        "quantity": request.form.get("quantity", "").strip(),
        "unit": request.form.get("unit", "").strip(),
        "unit_cost": request.form.get("unit_cost", "").strip(),
        "markup_percent": request.form.get("markup_percent", "").strip(),
        "notes": request.form.get("notes", "").strip(),
    }

    content_before = proposal_content_sha256(proposal)
    try:
        update_proposal_line_item(
            item,
            description=form["description"],
            quantity=form["quantity"],
            unit=form["unit"],
            unit_cost=form["unit_cost"],
            markup_percent=form["markup_percent"],
            notes=form["notes"],
        )
    except ProposalServiceError as exc:
        flash(str(exc), "error")
        return render_template(
            "proposals/detail.html",
            proposal=proposal,
            editing_item_id=item.id if not is_proposal_immutable(proposal) else None,
            item_edit_form=form if not is_proposal_immutable(proposal) else None,
            proposal_immutable=is_proposal_immutable(proposal),
            **_flow_context(proposal),
        )

    if withdraw_link_after_change(proposal, content_before=content_before):
        flash("Line item updated. The client link was withdrawn because the proposal changed. "
              "Send it to the client again.", "success")
    else:
        flash("Proposal line item updated.", "success")
    return redirect(url_for("proposals.view_proposal", id=proposal.id))


@proposals_bp.route("/proposals/<int:id>/edit", methods=["GET", "POST"])
def edit_proposal(id):
    proposal = _get_scoped_proposal_or_404(id)
    if is_proposal_immutable(proposal):
        flash(
            "This proposal is Accepted and is locked. It cannot be edited.",
            "error",
        )
        return redirect(url_for("proposals.view_proposal", id=proposal.id))

    templates = get_active_templates()
    if proposal.proposal_template not in templates:
        templates = list(templates) + [proposal.proposal_template]

    if request.method == "POST":
        form = _proposal_form_from_request()
        try:
            if form["status"] in ISSUED_BY_FLOW_ONLY and form["status"] != proposal.status:
                raise ProposalServiceError(ISSUED_BY_FLOW_MESSAGE)
            content_before = proposal_content_sha256(proposal)
            update_proposal(
                proposal,
                proposal_number=form["proposal_number"],
                proposal_template_id=request.form.get(
                    "proposal_template_id",
                    type=int,
                ),
                title=form["title"],
                status=form["status"],
                valid_until=_parse_date(form["valid_until"]),
                client_name=form["client_name"],
                client_company=form["client_company"],
                client_address=form["client_address"],
                client_email=form["client_email"],
                client_phone=form["client_phone"],
                project_name=form["project_name"],
                project_address=form["project_address"],
                intro_text=form["intro_text"],
                scope_intro=form["scope_intro"],
                exclusions=form["exclusions"],
                clarifications=form["clarifications"],
                schedule_text=form["schedule_text"],
                payment_terms=form["payment_terms"],
                warranty_text=form["warranty_text"],
                acceptance_text=form["acceptance_text"],
                show_detailed_pricing=form["show_detailed_pricing"],
                show_section_totals=form["show_section_totals"],
                show_allowances=form["show_allowances"],
                show_tax=form["show_tax"],
            )
        except (ProposalServiceError, ValueError) as exc:
            db.session.rollback()
            flash(str(exc), "error")
            form.update(
                {
                    "subtotal": proposal.subtotal,
                    "overhead_amount": proposal.overhead_amount,
                    "profit_amount": proposal.profit_amount,
                    "tax_amount": proposal.tax_amount,
                    "total": proposal.total,
                    "estimate_number": proposal.estimate_number,
                    "estimate_version_number": proposal.estimate_version_number,
                    "estimate_version_label": proposal.estimate_version_label or "",
                }
            )
            return render_template(
                "proposals/form.html",
                form=form,
                estimate=proposal.estimate,
                version=proposal.estimate_version,
                templates=templates,
                statuses=OFFICE_STATUSES,
                proposal=proposal,
            )

        if withdraw_link_after_change(proposal, content_before=content_before):
            flash("Proposal updated. The client link was withdrawn because the proposal changed. "
                  "Send it to the client again.", "success")
        else:
            flash("Proposal updated.", "success")
        return redirect(url_for("proposals.view_proposal", id=proposal.id))

    form = _proposal_form_from_model(proposal)
    return render_template(
        "proposals/form.html",
        form=form,
        estimate=proposal.estimate,
        version=proposal.estimate_version,
        templates=templates,
        statuses=OFFICE_STATUSES,
        proposal=proposal,
    )


@proposals_bp.route("/proposals/<int:id>/status", methods=["POST"])
def update_status(id):
    proposal = _get_scoped_proposal_or_404(id)
    status = request.form.get("status", "").strip()
    try:
        if status in ISSUED_BY_FLOW_ONLY and status != proposal.status and not is_proposal_immutable(proposal):
            raise ProposalServiceError(ISSUED_BY_FLOW_MESSAGE)
        update_proposal_status(proposal, status)
    except ProposalServiceError as exc:
        flash(str(exc), "error")
    else:
        flash(f'Proposal status set to "{proposal.status}".', "success")
    return redirect(url_for("proposals.view_proposal", id=proposal.id))


@proposals_bp.route("/estimates/<int:estimate_id>/versions/<int:version_id>/sign-off", methods=["POST"])
def sign_off_estimate_route(estimate_id, version_id):
    from flask_login import current_user

    estimate, version = get_estimate_and_version(estimate_id, version_id)
    if estimate is None or version is None:
        abort(404)
    try:
        proposal = sign_off_estimate(version, user=current_user)
    except ProposalServiceError as exc:
        flash(str(exc), "error")
        return redirect(url_for("estimates.view_version", id=estimate.id, version_id=version.id))
    flash("Estimate signed off and locked. Its proposal is ready: review it, then send it to the client.", "success")
    return redirect(url_for("proposals.view_proposal", id=proposal.id))


@proposals_bp.route("/estimates/<int:estimate_id>/versions/<int:version_id>/email-for-approval", methods=["POST"])
def email_estimate_for_approval_route(estimate_id, version_id):
    """One tap (Joel, 22 Dec 2026): email the estimate, with its project P&L attached, to the owner for approval."""
    from flask_login import current_user

    from app.services import estimate_review_flow as ERF

    estimate, version = get_estimate_and_version(estimate_id, version_id)
    if estimate is None or version is None:
        abort(404)
    back = url_for("estimates.view_version", id=estimate.id, version_id=version.id)
    try:
        row, reviewer = ERF.send_for_approval(version, user=current_user._get_current_object(),
                                              reviewer_email=request.form.get("reviewer_email", ""))
    except ERF.EstimateReviewError as exc:
        db.session.rollback()
        flash(str(exc), "error")
        return redirect(back)
    except Exception as exc:  # noqa: BLE001 - a signing-engine refusal is shown, nothing half-done is kept
        db.session.rollback()
        flash(_signing_words(exc), "error")
        return redirect(back)
    flash(f"Emailed to {reviewer.name} ({reviewer.email}) for approval with the project P&L attached. When they "
          "approve it, the pricing locks and the proposal is built.", "success")
    return redirect(back)


@proposals_bp.route("/proposals/<int:id>/reminder", methods=["POST"])
def send_reminder(id):
    from app.models.transactional_message import STATUS_ACCEPTED, STATUS_LOCAL_CAPTURED
    from app.services.proposal_acceptance import (
        _send_mail, active_proposal_redirect_path, reminder_context,
    )

    proposal = _get_scoped_proposal_or_404(id)
    _require_customer_estimate_access()
    if proposal.organization_id != get_current_organization_id():
        abort(404)
    back = url_for("proposals.view_proposal", id=id)
    subject = request.form.get("subject", "")
    body = request.form.get("message", "").strip()
    if (not subject.strip() or len(subject) > 180 or not subject.isprintable()
            or not body or len(body) > 5000 or chr(0) in body):
        flash("Enter a single-line subject and a message of up to 5,000 characters.", "error")
        return redirect(back)
    # Serialize the version check with the delivery record committed by _send_mail.
    # A concurrent press must see the first attempt, even from a different session.
    from app.services.company_claim import claim_company

    claim_company(get_current_organization_id())
    state = reminder_context(proposal)
    if not state or state["version"] != request.form.get("reminder_version"):
        db.session.rollback()
        flash("The invitation or reminder history changed. Review the proposal before following up.", "error")
        return redirect(back)
    link = state["link"]
    row = _send_mail(proposal, link, active_proposal_redirect_path(link), reminder={
        "reminder_subject": subject.strip(), "reminder_body": body,
    })
    if row is None:
        db.session.rollback()
    if row and row.status == STATUS_ACCEPTED:
        flash("Reminder sent to " + link.sent_to_email + ".", "success")
    elif row and row.status == STATUS_LOCAL_CAPTURED:
        flash("Reminder captured for testing. No email was sent.", "info")
    else:
        flash("Reminder delivery was not confirmed. Check delivery history before retrying.", "error")
    return redirect(back)


@proposals_bp.route("/proposals/<int:id>/send-to-client", methods=["POST"])
def send_to_client(id):
    from flask_login import current_user

    proposal = _get_scoped_proposal_or_404(id)
    chosen = _chosen_recipient(proposal)
    if chosen is False:
        return redirect(url_for("proposals.view_proposal", id=proposal.id))
    try:
        days = int(request.form.get("valid_days") or 30)
    except ValueError:
        days = 30
    try:
        sent = send_proposal_to_client(
            proposal,
            user=current_user,
            client_name=(chosen[0] if chosen else request.form.get("client_name", "")),
            client_email=(chosen[1] if chosen else request.form.get("client_email", "")),
            days=days,
        )
    except ProposalServiceError as exc:
        flash(str(exc), "error")
        return redirect(url_for("proposals.view_proposal", id=proposal.id))
    from app.services.signing_mail import public_signing_url

    session["proposal_link_for"] = proposal.id
    session["proposal_link_url"] = public_signing_url(sent.path)
    from app.services.proposal_acceptance import send_status

    status = send_status(proposal)
    if status and status["tone"] == "ok":
        flash(f"Proposal sent to {sent.link.sent_to_name} ({sent.link.sent_to_email}). Proposal Emailed to Client."
              + (f" Copy to {', '.join(status['copies'])}." if status["copies"] else ""), "success")
    elif status:
        flash(status["headline"] + ". " + status["detail"], "error")
    if sent.validity_note:
        flash(sent.validity_note, "success")
    if sent.authorization is not None and sent.authorization.get("authorized"):
        # Only the good news is shown. A "not authorized" warning next to "Emailed to Client" contradicted itself (Joel, 21 Dec 2026).
        flash(f"Customer issue: {sent.authorization['label']}.", "success")
    return redirect(url_for("proposals.view_proposal", id=proposal.id) + "#client-acceptance")


def _chosen_recipient(proposal):
    """The saved contact the office picked as the recipient (V2-016): (name, email), None when none was picked, or False
    after flashing a plain refusal when the pick is not this customer's contact."""
    from app.services.recipients import RecipientError, resolve_contact

    project = proposal.estimate.project if getattr(proposal, "estimate", None) else None
    try:
        return resolve_contact(proposal.organization_id, getattr(project, "client_id", None), request.form.get("recipient_contact_id"))
    except RecipientError as exc:
        flash(str(exc), "error")
        return False


@proposals_bp.route("/proposals/<int:id>/send-for-signature", methods=["POST"])
def send_for_signature(id):
    """Send Ben's approved customer estimate to the client to sign on CaliSIGN (22 Dec 2026). The client's signature IS
    the acceptance: it files the signed copy, accepts the proposal, generates the contract, alerts the office and emails
    the client the executed PDF."""
    from flask_login import current_user

    from app.services import quotation_signing

    proposal = _get_scoped_proposal_or_404(id)
    chosen = _chosen_recipient(proposal)
    if chosen is False:
        return redirect(url_for("proposals.view_proposal", id=proposal.id))
    try:
        req = quotation_signing.send_for_signature(
            proposal, user=current_user, invited_name=(chosen[0] if chosen else request.form.get("client_name", "")),
            invited_email=(chosen[1] if chosen else request.form.get("client_email", "")))
    except (quotation_signing.QuotationError, ProposalServiceError) as exc:
        flash(str(exc), "error")
        return redirect(url_for("proposals.view_proposal", id=proposal.id))
    recipient_name = chosen[0] if chosen else request.form.get('client_name', '').strip()
    flash(f"Sent to {recipient_name or 'the client'} to sign on CaliSIGN "
          f"({req.request_number}). When they sign, the proposal is accepted, the contract is prepared, "
          "and they are emailed their signed copy.", "success")
    return redirect(url_for("proposals.view_proposal", id=proposal.id) + "#client-acceptance")


# ------------------------------------------------------------------ Ben's approval for customer issue (3 Nov 2026)
def _require_customer_estimate_access():
    from flask_login import current_user

    from app.services.financial_access import can_issue_customer_estimate

    if not can_issue_customer_estimate(current_user, get_current_organization_id()):
        abort(403)


def _customer_estimate_revision_or_404(proposal, revision_id):
    from app.models.internal_summary import DOCUMENT_TYPE_CUSTOMER_ESTIMATE, InternalSummaryRevision

    revision = InternalSummaryRevision.query.filter_by(
        id=revision_id, organization_id=get_current_organization_id(), proposal_id=proposal.id,
        document_type=DOCUMENT_TYPE_CUSTOMER_ESTIMATE).first()
    if revision is None:
        abort(404)
    return revision


@proposals_bp.route("/proposals/<int:id>/customer-issue/freeze", methods=["POST"])
def freeze_customer_estimate_route(id):
    """Freeze the exact customer estimate PDF as the estimate's next REV, for Ben's approval."""
    from flask_login import current_user

    from app.services import internal_approval as IA

    _require_customer_estimate_access()
    proposal = _get_scoped_proposal_or_404(id)
    try:
        revision = IA.freeze_customer_estimate(proposal, user=current_user._get_current_object())
        flash(f"{revision.display_name} frozen. Send it for approval before it is issued to the customer.",
              "success")
    except IA.InternalApprovalError as exc:
        db.session.rollback()
        flash(str(exc), "error")
    return redirect(url_for("proposals.view_proposal", id=proposal.id) + "#customer-issue-approval")


@proposals_bp.route("/proposals/<int:id>/send-for-review", methods=["POST"])
def send_proposal_for_review(id):
    """One tap: freeze the customer estimate if needed and send it to the company's reviewer for approval."""
    from flask_login import current_user

    from app.services import proposal_review_flow as RF

    _require_customer_estimate_access()
    proposal = _get_scoped_proposal_or_404(id)
    try:
        issue, reviewer = RF.send_for_review(proposal, user=current_user._get_current_object(),
                                             reviewer_email=request.form.get("reviewer_email", ""))
        flash(f"Sent to {reviewer.name} ({reviewer.email}) for review ({issue.request.request_number}). "
              "When they approve it, Send to Client turns on.", "success")
    except (RF.ReviewFlowError, __import__("app.services.internal_approval", fromlist=["x"]).InternalApprovalError) as exc:
        db.session.rollback()
        flash(str(exc), "error")
    except Exception as exc:  # noqa: BLE001 - a signing-engine refusal is shown, nothing half-done is kept
        db.session.rollback()
        flash(_signing_words(exc), "error")
    return redirect(url_for("proposals.view_proposal", id=proposal.id))


@proposals_bp.route("/proposals/<int:id>/customer-issue/<int:revision_id>/send", methods=["POST"])
def send_customer_estimate_for_approval(id, revision_id):
    """Send customer estimate REVn to the approver by the normal CaliSIGN one-time email link."""
    from flask_login import current_user

    from app.services import internal_approval as IA

    _require_customer_estimate_access()
    proposal = _get_scoped_proposal_or_404(id)
    revision = _customer_estimate_revision_or_404(proposal, revision_id)
    try:
        issue = IA.send_for_internal_approval(revision, user=current_user._get_current_object(),
                                              approver_name=request.form.get("approver_name", ""),
                                              approver_email=request.form.get("approver_email", ""))
        flash(f"{revision.display_name} sent to {issue.request.participants[0].invited_email} for "
              f"approval ({issue.request.request_number}).", "success")
    except IA.InternalApprovalError as exc:
        db.session.rollback()
        flash(str(exc), "error")
    except Exception as exc:  # noqa: BLE001 - a signing-engine refusal is shown, nothing half-done is kept
        db.session.rollback()
        flash(_signing_words(exc), "error")
    return redirect(url_for("proposals.view_proposal", id=proposal.id) + "#customer-issue-approval")


@proposals_bp.route("/proposals/<int:id>/customer-issue/<int:revision_id>.pdf")
def customer_estimate_revision_pdf(id, revision_id):
    """Customer estimate REVn's exact frozen PDF (the signed copy once approved), for the office."""
    from flask import Response

    from app.services import internal_approval as IA
    from app.services.signing import retrieve_executed_artifact_bytes, retrieve_frozen_artifact_bytes

    _require_customer_estimate_access()
    proposal = _get_scoped_proposal_or_404(id)
    revision = _customer_estimate_revision_or_404(proposal, revision_id)
    state = IA.status_of(revision)
    if state["state"] == "approved":
        data = retrieve_executed_artifact_bytes(state["request"].id, revision.organization_id)
    else:
        artifact = IA.frozen_artifact(revision)
        if artifact is None:
            abort(404)
        data = retrieve_frozen_artifact_bytes(artifact)
    return Response(data, mimetype="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="Customer_Estimate_{revision.label}.pdf"',
                             "Cache-Control": "no-store"})


@proposals_bp.route("/proposals/<int:id>/record-acceptance", methods=["POST"])
def record_acceptance(id):
    from flask_login import current_user

    proposal = _get_scoped_proposal_or_404(id)
    try:
        acceptance = record_office_acceptance(
            proposal,
            user=current_user,
            channel=request.form.get("channel", ""),
            client_name=request.form.get("client_name", ""),
            note=request.form.get("note", ""),
        )
    except ProposalServiceError as exc:
        flash(str(exc), "error")
    else:
        if getattr(acceptance, "contract_id", None):
            flash("Acceptance recorded. The contract was generated and is ready to send.", "success")
        else:
            flash("Acceptance recorded. The contract could not be made yet: open the Contract page to see what is missing.", "success")
    return redirect(url_for("proposals.view_proposal", id=proposal.id) + "#client-acceptance")


def _signing_words(exc) -> str:
    """The signing engine's refusal in plain words, never a code (the same copy the CaliSIGN routes flash)."""
    from app.routes.signing import _OFFICE_ERROR_COPY

    return _OFFICE_ERROR_COPY.get(getattr(exc, "code", None)) or "That signing action could not be completed."
