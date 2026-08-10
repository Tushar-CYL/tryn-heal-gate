"""
Vault connectivity + auth tests.
Verifies the dev-mode token works and engines/policies are configured.
"""

import os
import pytest
import hvac

VAULT_URL = os.environ.get("VAULT_ADDR", "http://127.0.0.1:8200")
VAULT_TOKEN = os.environ.get("VAULT_DEV_ROOT_TOKEN_ID", "tryn-dev-root-token")


@pytest.fixture
def client():
    # Vault's dev-mode server is single-threaded; under concurrent test load
    # individual requests can take >5s. 15s gives the run room without
    # masking real failures.
    return hvac.Client(url=VAULT_URL, token=VAULT_TOKEN, timeout=30)


def test_vault_reachable(client):
    assert client.is_authenticated(), "Vault token did not authenticate"


def test_vault_health(client):
    health = client.sys.read_health_status(method="GET")
    assert health.get("initialized") is True
    # In dev mode, Vault is unsealed
    assert health.get("sealed") is False


def test_kv_v2_engine_enabled(client):
    """The 'secret/' mount should be KV v2 after init-vault.sh ran."""
    mounts = client.sys.list_mounted_secrets_engines()["data"]
    assert "secret/" in mounts, f"secret/ mount not found. Mounts: {list(mounts)}"
    assert mounts["secret/"]["type"] == "kv", f"secret/ is type {mounts['secret/']['type']}, expected kv"


def test_approle_auth_enabled(client):
    mounts = client.sys.list_auth_methods()["data"]
    # Auth methods are keyed by type/<name>
    has_approle = any(
        path.endswith("/") and cfg.get("type") == "approle"
        for path, cfg in mounts.items()
    )
    assert has_approle, f"AppRole auth not enabled. Auth methods: {list(mounts)}"


def test_tryn_gate_policy_written(client):
    """The init-vault.sh script should have written a tryn-gate policy."""
    # hvac 2.x: list_policies() returns just ['root', 'default'] (built-ins).
    # Custom policies are visible via list_policies_as_list() / named lookups.
    # Read the policy directly to confirm it exists.
    try:
        rules = client.sys.read_policy(name="tryn-gate")
    except hvac.exceptions.InvalidPath:
        pytest.fail("tryn-gate policy not found (run scripts/init-vault.sh)")
    assert rules is not None, "tryn-gate policy returned empty"
    assert "tryn-gate" in rules["data"]["name"], f"unexpected name: {rules}"


def test_tryn_gate_approle_role_exists(client):
    """The init-vault.sh script should have created a tryn-gate AppRole."""
    try:
        role = client.auth.approle.read_role(role_name="tryn-gate")
        assert role["data"]["token_policies"] == ["tryn-gate"], \
            f"unexpected policies: {role['data']['token_policies']}"
    except hvac.exceptions.InvalidPath:
        pytest.fail("tryn-gate AppRole role not found (run scripts/init-vault.sh)")
