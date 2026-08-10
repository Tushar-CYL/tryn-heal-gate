"""
Keycloak TOTP enforcement — Phase 8 hardening test.

Asserts that:
  - ``otpPolicyType`` is ``"totp"`` in realm-export.json
  - ``otpPolicyAlgorithm`` is set (HmacSHA1 / SHA256 / SHA512)
  - The admin user has ``"CONFIGURE_TOTP"`` in ``requiredActions``

This is a static-config test (no Keycloak server needed). It guards
against accidental edits that would weaken the TOTP posture.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
REALM_FILE = REPO_ROOT / "infra" / "configs" / "keycloak" / "realm-export.json"


@pytest.fixture
def realm():
    assert REALM_FILE.exists(), f"missing {REALM_FILE}"
    return json.loads(REALM_FILE.read_text(encoding="utf-8"))


def test_otp_policy_type_is_totp(realm):
    assert realm.get("otpPolicyType") == "totp", (
        f"otpPolicyType must be 'totp' to enforce TOTP, "
        f"got {realm.get('otpPolicyType')!r}"
    )


def test_otp_policy_algorithm_set(realm):
    assert realm.get("otpPolicyAlgorithm") in {"HmacSHA1", "HmacSHA256", "HmacSHA512"}, (
        f"otpPolicyAlgorithm must be a supported hash, "
        f"got {realm.get('otpPolicyAlgorithm')!r}"
    )


def test_otp_policy_digits_default_6(realm):
    assert realm.get("otpPolicyDigits") == 6, (
        f"otpPolicyDigits should be 6 (industry standard), "
        f"got {realm.get('otpPolicyDigits')!r}"
    )


def test_otp_policy_period_default_30(realm):
    assert realm.get("otpPolicyPeriod") == 30, (
        f"otpPolicyPeriod should be 30 seconds (RFC 6238), "
        f"got {realm.get('otpPolicyPeriod')!r}"
    )


def test_admin_user_has_configure_totp_required_action(realm):
    """The seed admin@tryn.local user must be forced to set up TOTP."""
    users = realm.get("users", [])
    admin = next((u for u in users if u.get("username") == "admin@tryn.local"), None)
    assert admin is not None, "admin@tryn.local user not found in realm-export.json"
    actions = admin.get("requiredActions", [])
    assert "CONFIGURE_TOTP" in actions, (
        f"admin user must have CONFIGURE_TOTP in requiredActions, "
        f"got {actions!r}"
    )


def test_admin_user_has_tryn_admin_role(realm):
    """The admin user must hold the tryn-admin realm role (so TOTP
    enforcement covers the role that needs the most protection)."""
    users = realm.get("users", [])
    admin = next((u for u in users if u.get("username") == "admin@tryn.local"), None)
    assert admin is not None
    assert "tryn-admin" in admin.get("realmRoles", []), (
        f"admin user must have tryn-admin role, "
        f"got realmRoles={admin.get('realmRoles')!r}"
    )


def test_ssl_required_is_external(realm):
    """Phase 8 — every Keycloak endpoint must require at least
    'external' SSL (HTTPS for non-localhost requests)."""
    assert realm.get("sslRequired") in {"external", "all"}, (
        f"sslRequired must be 'external' or 'all', got {realm.get('sslRequired')!r}"
    )


def test_brute_force_protection_enabled(realm):
    assert realm.get("bruteForceProtected") is True, (
        "bruteForceProtected must be True to rate-limit login attempts"
    )
