"""Office training chat. Only conversation state is writable."""
from datetime import datetime
from uuid import uuid4

from flask import Blueprint, abort, g, jsonify, render_template, request
from flask_login import current_user
from sqlalchemy.exc import IntegrityError

from app import db
from app.models.pilot import PilotMessage, PilotSession
from app.models.user import UserMembership, UserMembershipAccessDomainGrant

pilot_bp = Blueprint("pilot_ui", __name__, url_prefix="/pilot")


@pilot_bp.app_context_processor
def pilot_context():
    return {"pilot_available": True}


@pilot_bp.after_request
def private(response):
    response.headers["Cache-Control"] = "private, no-store"
    return response


def owner():
    if not current_user.is_authenticated or not g.get("organization_id") or g.get("field_only"):
        abort(403)
    from app.services.supplier_hub import principal_class
    if principal_class(current_user) != "CONTRACTOR":
        abort(403)
    member = UserMembership.query.filter_by(user_id=current_user.id, organization_id=g.organization_id,
                                            is_active=True).one_or_none()
    if not member:
        abort(403)
    grants = UserMembershipAccessDomainGrant.query.filter_by(user_membership_id=member.id).all()
    scope = "training:%s:%s" % (member.id, ",".join(sorted(str(row.id) for row in grants)))
    return dict(user_id=str(current_user.id), organization_id=g.organization_id, scope_id=scope)


def owned():
    return PilotSession.query.filter_by(**owner(), deleted_at=None)


@pilot_bp.get("/")
def home():
    owner()
    return render_template("pilot/index.html")


@pilot_bp.get("/sessions")
def history():
    return jsonify([dict(id=row.id, title=row.title) for row in
                    owned().order_by(PilotSession.updated_at.desc()).limit(50)])


@pilot_bp.get("/sessions/<sid>")
def resume(sid):
    row = owned().filter_by(id=sid).first_or_404()
    messages = PilotMessage.query.filter_by(session_id=row.id).order_by(PilotMessage.seq).all()
    return jsonify([dict(role=m.role, text=m.content) for m in messages])


@pilot_bp.post("/messages")
def ask():
    from app.services.pilot_reads import answer
    if request.content_length is None or request.content_length > 16384:
        abort(413)
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or set(data) - {"question", "session"}:
        abort(400)
    question, sid = data.get("question"), data.get("session")
    if not isinstance(question, str) or not 1 <= len(question.strip()) <= 300 or "\x00" in question:
        abort(400)
    question = question.strip()
    if sid is None:
        row = PilotSession(id=uuid4().hex, title=question[:100], **owner())
        seq = 0
    else:
        if not isinstance(sid, str) or len(sid) != 32:
            abort(400)
        row = owned().filter_by(id=sid).first_or_404()
        seq = PilotMessage.query.filter_by(session_id=row.id).count()
        if seq >= 100:
            return jsonify(error="Start a new conversation after 50 questions."), 409
    reply = answer(question)
    try:
        row.updated_at = datetime.utcnow()
        db.session.add(row)
        db.session.flush()
        for offset, (role, content) in enumerate([("user", question), ("assistant", reply["text"])]):
            db.session.add(PilotMessage(id=uuid4().hex, session_id=row.id, seq=seq + offset + 1,
                                        role=role, content=content))
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return jsonify(error="This conversation changed. Reopen it from History."), 409
    return jsonify(session=row.id, text=reply["text"], links=reply.get("links", []))
