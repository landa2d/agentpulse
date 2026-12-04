"""llm-proxy: a key revoked or rotated in agent_registry stops working at the next cache
refresh, without restarting the proxy (bug found 2026-12-02: the cache was merged with
.update(), so revoked hashes stayed valid until a restart)."""
import os
import sys
from pathlib import Path
from unittest.mock import MagicMock

import bcrypt
import pytest

_test_log_dir = Path(__file__).parent / "_proxy_test_logs"
_test_log_dir.mkdir(exist_ok=True)
os.environ.setdefault("OPENCLAW_DATA_DIR", str(_test_log_dir.parent))
os.environ.setdefault("LLM_PROXY_ADMIN_KEY", "test-admin-key")
_proxy_dir = Path(__file__).parent.parent / "docker" / "llm-proxy"
if str(_proxy_dir) not in sys.path:
    sys.path.insert(0, str(_proxy_dir))

import proxy  # noqa: E402

OLD, NEW = "ap_lab-data-provider_old", "ap_lab-data-provider_new"


def _row(key):
    # cost 4 keeps the test fast; the proxy only calls checkpw
    return {"agent_name": "lab_data-provider", "is_active": True,
            "api_key_hash": bcrypt.hashpw(key.encode(), bcrypt.gensalt(4)).decode()}


@pytest.fixture
def registry(monkeypatch):
    """A fake agent_registry whose active rows the test can change between refreshes."""
    rows = []
    sb = MagicMock()
    sb.table.return_value.select.return_value.eq.return_value.execute.side_effect = (
        lambda: MagicMock(data=list(rows)))
    monkeypatch.setattr(proxy, "supabase", sb)
    monkeypatch.setattr(proxy, "_sb_update", lambda *a, **k: None)
    proxy.agent_cache.clear()
    proxy.agent_cache_ts = 0.0
    return rows


def _expire_cache():
    proxy.agent_cache_ts = 0.0


def test_rotated_key_stops_authenticating_after_refresh(registry):
    registry.append(_row(OLD))
    assert proxy.authenticate_agent(OLD) is not None

    registry[:] = [_row(NEW)]          # rotation: only the new hash is in the table
    _expire_cache()
    assert proxy.authenticate_agent(NEW) is not None
    assert proxy.authenticate_agent(OLD) is None


def test_deactivated_agent_stops_authenticating_after_refresh(registry):
    registry.append(_row(OLD))
    assert proxy.authenticate_agent(OLD) is not None

    registry.clear()                   # is_active = false → filtered out by the query
    _expire_cache()
    assert proxy.authenticate_agent(OLD) is None


def test_failed_refresh_keeps_the_last_good_cache(registry):
    registry.append(_row(OLD))
    assert proxy.authenticate_agent(OLD) is not None

    proxy.supabase.table.return_value.select.return_value.eq.return_value.execute.side_effect = (
        RuntimeError("supabase down"))
    _expire_cache()
    assert proxy.authenticate_agent(OLD) is not None   # a DB blip must not lock agents out
