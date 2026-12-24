"""V2 M1: time-based one-time-password (TOTP) credentials and single-use recovery codes for administrators."""
from datetime import datetime

from app import db


class UserTotpCredential(db.Model):
    __tablename__ = "user_totp_credentials"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, unique=True)
    secret_sealed = db.Column(db.Text, nullable=False)  # sealed with app.services.secret_box; never stored in the clear
    confirmed_at = db.Column(db.DateTime, nullable=True)  # NULL until the user proves they hold the authenticator
    last_used_step = db.Column(db.Integer, nullable=True)  # the 30-second step of the last accepted code (no replay)
    failed_count = db.Column(db.Integer, nullable=False, default=0)
    locked_until = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)


class UserRecoveryCode(db.Model):
    __tablename__ = "user_recovery_codes"
    __table_args__ = (db.Index("ix_user_recovery_codes_user", "user_id"),)

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    code_hash = db.Column(db.String(255), nullable=False)  # hashed; the plain code is shown once at enrolment
    used_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
