"""Switches for features that are planned but not available. All are off, and nothing on the website depends on them.

A flag may be turned on only when its `needs` are in place and tested. There is no payment code in this repository.
"""
from __future__ import annotations

import os

FLAGS = {
    "accounts": "an identity provider and a database with per-tenant access rules",
    "private_review": "private storage, private runners and private reports; never a public repository",
    "workspaces": "accounts", "laboratories": "accounts and workspaces", "departments": "accounts and workspaces",
    "journals": "private_review and roles", "editorial_teams": "private_review and roles", "institution_admin": "accounts and audit logging",
    "usage_quotas": "accounts", "storage_limits": "accounts", "priority_processing": "a job queue with priorities", "collaboration": "workspaces",
    "report_branding": "accounts", "api_access": "accounts, keys and rate limits", "billing": "a payment provider in test mode, reviewed terms and approval by the owner",
}
FREE_LIMITS = {"upload_mb": 100, "authors_code_minutes": 5, "ai_minutes": 5, "estimates_from_pdf": 20, "running_audits": 5}  # always free
ROLES = {
    "researcher": {"submit", "view_own", "respond"},
    "reviewer": {"view_assigned", "decide_claim", "comment"},
    "editor": {"view_journal", "assign_reviewer", "comment"},
    "principal_investigator": {"submit", "view_own", "respond", "manage_lab"},
    "institution_admin": {"manage_members", "view_usage", "export", "delete"},
    "platform_admin": {"publish", "withdraw", "manage_flags"},
}


def enabled(flag: str) -> bool:
    if flag not in FLAGS:
        raise KeyError(flag)
    if flag in ("private_review", "billing"):
        return False  # cannot be switched on by configuration: the code behind them does not exist
    return os.environ.get(f"REPLICAUDIT_FEATURE_{flag.upper()}") == "1"


def allowed(role: str, action: str) -> bool:
    return action in ROLES.get(role, set())
