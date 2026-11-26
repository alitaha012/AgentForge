"""Audit trail: a permanent record of who changed what, when, and how it
turned out. See repository.record() and middleware.install()."""
from .repository import record  # noqa: F401
