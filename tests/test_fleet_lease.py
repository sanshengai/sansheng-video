"""Unit and anti-example tests for daemonless SQLite WAL lease ledger (fleet_lease.py)."""
from __future__ import annotations

import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import fleet_lease as fl


def _sample_fleet(*, enforce_principal_mutex: bool = False) -> dict:
    return {
        "schema": "sansheng-video/fleet/v1",
        "ledger": "~/.sansheng/fleet/fleet.db",
        "policies": {
            "enforce_principal_mutex": enforce_principal_mutex,
            "default_ttl_s": 90,
            "heartbeat_interval_s": 20,
        },
        "instances": [
            {
                "id": "flow/acct-a",
                "kind": "video_account",
                "resource_class": "video:flow-omni",
                "backend": "flow",
                "families": ["flow-omni"],
                "principal_ref": "identity-a",
                "egress_ref": "egress/e1",
                "binds": ["egress/e1"],
                "billing": "subscription",
                "mode": "active",
            },
            {
                "id": "egress/e1",
                "kind": "rate_gate",
                "capacity": 1,
                "min_gap_s": 95,
            },
            {
                "id": "muse/lane-1",
                "kind": "browser_lane",
                "resource_class": "video:muse",
                "backend": "muse",
                "families": ["muse"],
                "billing": "subscription",
                "mode": "active",
            },
            {
                "id": "muse/lane-2",
                "kind": "browser_lane",
                "resource_class": "video:muse",
                "backend": "muse",
                "families": ["muse"],
                "billing": "subscription",
                "mode": "active",
            },
            {
                "id": "muse/lane-3",
                "kind": "browser_lane",
                "resource_class": "video:muse",
                "backend": "muse",
                "families": ["muse"],
                "billing": "subscription",
                "mode": "active",
            },
            {
                "id": "muse/lane-4",
                "kind": "browser_lane",
                "resource_class": "video:muse",
                "backend": "muse",
                "families": ["muse"],
                "billing": "subscription",
                "mode": "active",
            },
            {
                "id": "gpu/worker-1",
                "kind": "gpu_account",
                "resource_class": "gpu:shared",
                "backend": "openweights",
                "families": ["openweights-h3"],
                "serves": ["video", "audio"],
                "principal_ref": "identity-a",
                "billing": "subscription",
                "mode": "active",
            },
            {
                "id": "gpu/grab-gate",
                "kind": "rate_gate",
                "capacity": 1,
                "min_gap_s": 30,
            },
            {
                "id": "api/metered-1",
                "kind": "video_account",
                "resource_class": "video:metered",
                "backend": "metered-api",
                "families": ["metered"],
                "billing": "metered",
                "mode": "active",
                "authorization": None,
            },
        ],
    }


def test_atomic_contention_fencing_and_empty_request(tmp_path):
    ledger = fl.LeaseLedger(tmp_path / "fleet.db")
    ledger.sync_fleet(_sample_fleet(), now=1000.0)

    # Empty request must fail cleanly
    empty = ledger.acquire([], holder_id="win-a", project="p1", now=1000.0)
    assert empty["ok"] is False
    assert empty["status"] == "DENIED"

    # Window A acquires flow/acct-a -> also atomically locks bound egress/e1
    a1 = ledger.acquire(["flow/acct-a"], holder_id="win-a", project="p1", unit_id="ep101", ttl_s=60.0, now=1000.0)
    assert a1["ok"] is True
    assert set(a1["resources"]) == {"flow/acct-a", "egress/e1"}
    tok1 = a1["tokens"]["flow/acct-a"]
    assert ledger.verify_token("flow/acct-a", tok1) is True

    # Window B tries to acquire flow/acct-a OR egress/e1 -> WAIT with clear blocker
    b1 = ledger.acquire(["flow/acct-a"], holder_id="win-b", project="p2", now=1010.0)
    assert b1["ok"] is False
    assert b1["status"] == "WAIT"
    assert any(b["code"] == "leased" and b["holder_id"] == "win-a" for b in b1["blockers"])

    # Window B cannot release Window A's lease
    bad_rel = ledger.release("win-b", ["flow/acct-a"], now=1015.0)
    assert bad_rel["released"] == []
    assert bad_rel["rejected"]

    # After TTL expires, local lease is reaped and Window B gets strictly higher fencing token
    b2 = ledger.acquire(["flow/acct-a"], holder_id="win-b", project="p2", ttl_s=60.0, now=1070.0)
    assert b2["ok"] is True
    tok2 = b2["tokens"]["flow/acct-a"]
    assert tok2 > tok1
    assert ledger.verify_token("flow/acct-a", tok1) is False
    assert ledger.verify_token("flow/acct-a", tok2) is True


def test_principal_mutex_default_off_vs_enabled(tmp_path):
    # Default: Flow web account and GPU worker sharing principal_ref='identity-a' can run concurrently
    ledger = fl.LeaseLedger(tmp_path / "fleet_free.db")
    ledger.sync_fleet(_sample_fleet(enforce_principal_mutex=False), now=1000.0)
    r1 = ledger.acquire(["flow/acct-a"], holder_id="win-flow", project="p1", now=1000.0)
    r2 = ledger.acquire(["gpu/worker-1"], holder_id="win-gpu", project="p2", now=1001.0)
    assert r1["ok"] is True
    assert r2["ok"] is True

    # When enforce_principal_mutex=True, same principal_ref conflicts cleanly
    ledger_strict = fl.LeaseLedger(tmp_path / "fleet_strict.db")
    ledger_strict.sync_fleet(_sample_fleet(enforce_principal_mutex=True), now=1000.0)
    s1 = ledger_strict.acquire(["flow/acct-a"], holder_id="win-flow", project="p1", now=1000.0)
    s2 = ledger_strict.acquire(["gpu/worker-1"], holder_id="win-gpu", project="p2", now=1001.0)
    assert s1["ok"] is True
    assert s2["ok"] is False
    assert s2["status"] == "WAIT"
    assert any(b["resource_id"] == "principal:identity-a" for b in s2["blockers"])


def test_remote_liveness_fails_safe_and_never_reaps_early(tmp_path):
    ledger = fl.LeaseLedger(tmp_path / "fleet.db")
    ledger.sync_fleet(_sample_fleet(), now=1000.0)

    r = ledger.acquire(
        ["gpu/worker-1"],
        holder_id="win-remote",
        project="p1",
        liveness_kind="remote",
        liveness_ref={"session": "colab-sess-01"},
        ttl_s=60.0,
        hard_deadline_s=3600.0,
        now=1000.0,
    )
    assert r["ok"] is True

    # Heartbeat TTL passed (1100 > 1060), probe unreachable/unknown -> MUST NOT reap before hard_deadline
    reap_mid = ledger.reap(remote_probe_results={"gpu/worker-1": "unknown"}, now=1100.0)
    assert reap_mid["reaped"] == []
    assert any(x["resource_id"] == "gpu/worker-1" and x["status"] == "stale-unknown" for x in reap_mid["stale_unknown"])

    # Second window MUST still be blocked while remote lease is stale-unknown
    b = ledger.acquire(["gpu/worker-1"], holder_id="win-b", project="p2", now=1105.0)
    assert b["ok"] is False
    assert b["status"] == "WAIT"

    # Once remote probe confirms 'done', reap succeeds immediately
    reap_done = ledger.reap(remote_probe_results={"gpu/worker-1": "done"}, now=1110.0)
    assert len(reap_done["reaped"]) == 1
    assert reap_done["reaped"][0]["reason"] == "remote_probe_done"


def test_work_conserving_single_window_fanout_and_two_window_cooperative_yield(tmp_path):
    ledger = fl.LeaseLedger(tmp_path / "fleet.db")
    ledger.sync_fleet(_sample_fleet(), now=1000.0)

    # Single active project claims ALL 4 healthy Muse lanes (work-conserving)
    c1 = ledger.claim("video:muse", holder_id="win-a", project="proj-a", want_min=1, want_max="all", now=1000.0)
    assert c1["ok"] is True
    assert len(c1["granted"]) == 4

    # Project B arrives and registers waiter on video:muse
    c2 = ledger.claim("video:muse", holder_id="win-b", project="proj-b", want_min=1, want_max="all", now=1010.0)
    assert c2["ok"] is False
    assert c2["status"] == "WAIT"
    assert c2["target_share"] == 2

    # When Project A renews, ledger cooperatively signals yield_requested=2 (4 held - 2 fair share)
    ren = ledger.renew("win-a", now=1015.0)
    assert ren["ok"] is True
    assert ren["yield_requested"] == 2
    yield_ids = ren["yield_candidates"]["video:muse"]
    assert len(yield_ids) == 2

    # Project A finishes current shot on those 2 lanes and releases them -> Project B immediately claims 2
    ledger.release("win-a", yield_ids, now=1020.0)
    c2_retry = ledger.claim("video:muse", holder_id="win-b", project="proj-b", want_min=1, want_max="all", now=1021.0)
    assert c2_retry["ok"] is True
    assert len(c2_retry["granted"]) == 2


def test_metered_billing_denied_without_authorization_and_allowed_with_budget(tmp_path):
    ledger = fl.LeaseLedger(tmp_path / "fleet.db")
    ledger.sync_fleet(_sample_fleet(), now=1000.0)

    denied = ledger.acquire(["api/metered-1"], holder_id="win-a", project="p1", now=1000.0)
    assert denied["ok"] is False
    assert denied["status"] == "DENIED"
    assert any("metered" in b["code"] for b in denied["blockers"])

    allowed = ledger.acquire(
        ["api/metered-1"],
        holder_id="win-a",
        project="p1",
        authorize_budget_usd=5.0,
        now=1000.0,
    )
    assert allowed["ok"] is True


def test_rate_gate_and_submit_intent_idempotency(tmp_path):
    ledger = fl.LeaseLedger(tmp_path / "fleet.db")
    ledger.sync_fleet(_sample_fleet(), now=1000.0)

    # Global rate gate enforces min_gap_s=30s
    g1 = ledger.gate_take("gpu/grab-gate", now=1000.0)
    assert g1["ok"] is True
    g2 = ledger.gate_take("gpu/grab-gate", now=1010.0)
    assert g2["ok"] is False
    assert g2["wait_s"] == pytest.approx(20.0, abs=0.2)
    g3 = ledger.gate_take("gpu/grab-gate", now=1031.0)
    assert g3["ok"] is True

    # SUBMIT_INTENT prevents duplicate in-flight submission of same (unit_id, request_hash)
    acq = ledger.acquire(["flow/acct-a"], holder_id="win-a", project="p1", now=1040.0)
    tok = acq["tokens"]["flow/acct-a"]
    i1 = ledger.submit_intent(
        unit_id="ep101",
        shot_id="S01",
        request_hash="sha256:abc123",
        attempt_id="a01",
        resource_id="flow/acct-a",
        token=tok,
        now=1041.0,
    )
    assert i1["ok"] is True
    i_dup = ledger.submit_intent(
        unit_id="ep101",
        shot_id="S01",
        request_hash="sha256:abc123",
        attempt_id="a02",
        resource_id="flow/acct-a",
        token=tok,
        now=1042.0,
    )
    assert i_dup["ok"] is False
    assert i_dup["code"] == "duplicate_inflight_effect"

    # Once marked ABSENT or FAILED, retry with new attempt_id succeeds
    ledger.update_effect(i1["effect_id"], "ABSENT", now=1050.0)
    i_retry = ledger.submit_intent(
        unit_id="ep101",
        shot_id="S01",
        request_hash="sha256:abc123",
        attempt_id="a02",
        resource_id="flow/acct-a",
        token=tok,
        now=1051.0,
    )
    assert i_retry["ok"] is True


def test_cli_sync_status_and_run_roundtrip(tmp_path):
    db = tmp_path / "fleet.db"
    fleet_path = tmp_path / "fleet.json"
    fleet_path.write_text(json.dumps(_sample_fleet()), encoding="utf-8")

    assert fl.main(["--db", str(db), "sync-fleet", str(fleet_path)]) == 0
    assert fl.main(["--db", str(db), "status"]) == 0
    rc = fl.main([
        "--db", str(db),
        "run",
        "--resource", "muse/lane-1",
        "--holder", "cli-test",
        "--project", "p1",
        "--",
        sys.executable, "-c", "import sys; sys.exit(0)",
    ])
    assert rc == 0
    # After run exits, lease must be cleanly released
    ledger = fl.LeaseLedger(db)
    assert ledger.status()["leases_count"] == 0
