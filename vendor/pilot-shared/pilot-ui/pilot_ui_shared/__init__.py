"""Authoritative shared PILOT UI assets. Host apps mount ``assets/`` — do not fork CSS/JS elsewhere."""

from __future__ import annotations

from importlib import resources


def asset_bytes(name: str) -> bytes:
    return resources.files(__package__).joinpath("assets", name).read_bytes()


def asset_text(name: str) -> str:
    return asset_bytes(name).decode("utf-8")