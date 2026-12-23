"""Trade Profiles (V2 P1, register V2-003/V2-004): what a trade turns on, configured as data, never as code branches.

A TradeProfile is platform-owned reference data (stable key, name, configuration). A company enables one or more profiles
(OrganizationTradeProfile); exactly one is primary. Enabling a trade only changes what is shown and defaulted. It never
grants authorization.
"""
from datetime import datetime

from app import db


class TradeProfile(db.Model):
    __tablename__ = "trade_profiles"
    __table_args__ = (db.UniqueConstraint("key", name="uq_trade_profiles_key"),)

    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(40), nullable=False)
    name = db.Column(db.String(120), nullable=False)
    description = db.Column(db.String(500), nullable=True)
    # JSON text: {"calculators": [...], "catalogues": [...], "templates": [...], "dashboards": [...], "sections": [...]}
    config_json = db.Column(db.Text, nullable=False, default="{}")
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)


class OrganizationTradeProfile(db.Model):
    __tablename__ = "organization_trade_profiles"
    __table_args__ = (
        db.UniqueConstraint("organization_id", "trade_profile_id", "active_from",
                            name="uq_org_trade_profiles_org_trade_from"),
        db.Index("ix_org_trade_profiles_org", "organization_id"),
    )

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(db.String(50), db.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False)
    trade_profile_id = db.Column(db.Integer, db.ForeignKey("trade_profiles.id", ondelete="RESTRICT"), nullable=False)
    is_primary = db.Column(db.Boolean, nullable=False, default=False)
    active_from = db.Column(db.Date, nullable=False)
    active_to = db.Column(db.Date, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    created_by_user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True)

    trade_profile = db.relationship("TradeProfile")
