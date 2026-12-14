#!/usr/bin/env python3
"""Daemonless SQLite WAL resource-lease ledger, rate gate, and fair allocator.

Zero third-party dependencies (Python >= 3.10 stdlib only). Designed for multi-window,
multi-agent video/media production where heterogeneous resources (accounts, browser lanes,
shared cloud GPUs, egress gates, and production units) must never collide, double-bill,
or require a persistent background daemon.

Key invariants:
- Single SQLite WAL database on local SSD (never SMB/cloud-synced folders) using explicit
  `BEGIN IMMEDIATE` transactions for atomic multi-resource claims.
- Monotonically increasing fencing token (`generation`) per resource to block zombie workers.
- Two liveness models: `local` (PID alive + heartbeat TTL) and `remote` (fail-safe probe +
  hard deadline; unreachable remote probes are treated as still active, never prematurely reaped).
- `billing == "metered"` instances are denied unless explicit unexpired budget authorization exists.
- `SUBMIT_INTENT` write-ahead log ensures at most one in-flight external submission per
  `(unit_id, request_hash)` so crash recovery reconciles before retrying.
- Work-conserving weighted fair-share allocator: a single active project automatically claims
  all healthy idle instances; concurrent projects trigger cooperative yield at safe boundaries.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from typing import Any, Iterator
import uuid

DEFAULT_DB_PATH = Path.home() / ".sansheng" / "fleet" / "fleet.db"
SCHEMA_VERSION = 1

_DDL = """
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;
PRAGMA busy_timeout=15000;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS resources (
    resource_id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    resource_class TEXT NOT NULL DEFAULT '',
    backend TEXT NOT NULL DEFAULT '',
    families_json TEXT NOT NULL DEFAULT '[]',
    serves_json TEXT NOT NULL DEFAULT '[]',
    principal_ref TEXT,
    egress_ref TEXT,
    binds_json TEXT NOT NULL DEFAULT '[]',
    capacity INTEGER NOT NULL DEFAULT 1,
    min_gap_s REAL NOT NULL DEFAULT 0.0,
    billing TEXT NOT NULL DEFAULT 'subscription',
    mode TEXT NOT NULL DEFAULT 'active',
    limits_json TEXT NOT NULL DEFAULT '{}',
    authorization_json TEXT,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS health (
    resource_id TEXT PRIMARY KEY,
    status TEXT NOT NULL DEFAULT 'ready',
    cooldown_until REAL,
    reason TEXT NOT NULL DEFAULT '',
    balance REAL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS holders (
    holder_id TEXT PRIMARY KEY,
    agent TEXT NOT NULL DEFAULT '',
    window_label TEXT NOT NULL DEFAULT '',
    project TEXT NOT NULL DEFAULT '',
    host TEXT NOT NULL DEFAULT '',
    pid INTEGER NOT NULL DEFAULT 0,
    started_at REAL NOT NULL,
    heartbeat_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS tokens (
    resource_id TEXT PRIMARY KEY,
    last_token INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS leases (
    resource_id TEXT PRIMARY KEY,
    holder_id TEXT NOT NULL,
    project TEXT NOT NULL DEFAULT '',
    unit_id TEXT NOT NULL DEFAULT '',
    purpose TEXT NOT NULL DEFAULT '',
    token INTEGER NOT NULL,
    acquired_at REAL NOT NULL,
    expires_at REAL NOT NULL,
    liveness_kind TEXT NOT NULL CHECK(liveness_kind IN ('local', 'remote')),
    liveness_ref_json TEXT NOT NULL DEFAULT '{}',
    hard_deadline REAL
);

CREATE TABLE IF NOT EXISTS gates (
    gate_id TEXT PRIMARY KEY,
    min_gap_s REAL NOT NULL DEFAULT 0.0,
    last_used_at REAL NOT NULL DEFAULT 0.0
);

CREATE TABLE IF NOT EXISTS waiters (
    claim_id TEXT PRIMARY KEY,
    holder_id TEXT NOT NULL,
    project TEXT NOT NULL,
    resource_class TEXT NOT NULL,
    want_min INTEGER NOT NULL DEFAULT 1,
    want_max INTEGER,
    priority REAL NOT NULL DEFAULT 1.0,
    enqueued_at REAL NOT NULL,
    last_seen REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS reservations (
    resource_id TEXT PRIMARY KEY,
    project TEXT NOT NULL,
    until_ts REAL,
    note TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS effects (
    effect_id TEXT PRIMARY KEY,
    unit_id TEXT NOT NULL,
    shot_id TEXT NOT NULL,
    request_hash TEXT NOT NULL,
    attempt_id TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    token INTEGER NOT NULL,
    state TEXT NOT NULL CHECK(state IN (
        'SUBMIT_INTENT', 'SUBMITTED', 'VERIFIED', 'ABSENT', 'UNKNOWN', 'FAILED'
    )),
    external_ref_json TEXT NOT NULL DEFAULT '{}',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_effects_inflight
    ON effects(unit_id, request_hash)
    WHERE state IN ('SUBMIT_INTENT', 'SUBMITTED', 'UNKNOWN');

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    resource_id TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL,
    payload_json TEXT NOT NULL DEFAULT '{}'
);
"""


def _now() -> float:
    return time.time()


def _iso_to_ts(val: str | float | int | None) -> float | None:
    if val is None or val == "":
        return None
    if isinstance(val, (int, float)):
        return float(val)
    raw = str(val).strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    dt = datetime.fromisoformat(raw)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def _is_metered_authorized(
    auth_obj: dict[str, Any] | None,
    *,
    now: float,
    override_budget_usd: float | None = None,
) -> tuple[bool, str]:
    if override_budget_usd is not None and float(override_budget_usd) > 0:
        return True, "cli_override"
    if not isinstance(auth_obj, dict):
        return False, "metered_billing_unauthorized"
    budget = auth_obj.get("budget_usd")
    if budget is None or float(budget) <= 0:
        return False, "metered_budget_missing_or_zero"
    exp = _iso_to_ts(auth_obj.get("expires_at"))
    if exp is not None and now >= exp:
        return False, "metered_authorization_expired"
    return True, "fleet_authorized"


class LeaseLedger:
    """SQLite WAL atomic lease ledger & fair-share allocator."""

    def __init__(self, db_path: str | Path = DEFAULT_DB_PATH) -> None:
        self.db_path = Path(db_path).expanduser().resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(
            str(self.db_path),
            timeout=15.0,
            isolation_level=None,
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA busy_timeout=15000")
        return conn

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            yield conn
            conn.execute("COMMIT")
        except Exception:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        conn = self._connect()
        try:
            conn.executescript(_DDL)
            conn.execute(
                "INSERT OR IGNORE INTO meta(key, value) VALUES ('schema_version', ?)",
                (str(SCHEMA_VERSION),),
            )
            conn.execute(
                "INSERT OR IGNORE INTO meta(key, value) VALUES ('enforce_principal_mutex', '0')"
            )
        finally:
            conn.close()

    def _log(self, conn: sqlite3.Connection, resource_id: str, kind: str, payload: dict[str, Any], now: float) -> None:
        conn.execute(
            "INSERT INTO events(ts, resource_id, kind, payload_json) VALUES (?, ?, ?, ?)",
            (now, resource_id, kind, json.dumps(payload, ensure_ascii=False)),
        )

    def _next_token(self, conn: sqlite3.Connection, resource_id: str) -> int:
        row = conn.execute(
            "SELECT last_token FROM tokens WHERE resource_id = ?", (resource_id,)
        ).fetchone()
        nxt = (int(row["last_token"]) if row else 0) + 1
        conn.execute(
            "INSERT INTO tokens(resource_id, last_token) VALUES (?, ?) "
            "ON CONFLICT(resource_id) DO UPDATE SET last_token = excluded.last_token",
            (resource_id, nxt),
        )
        return nxt

    def _get_policy_bool(self, conn: sqlite3.Connection, key: str, default: bool = False) -> bool:
        row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        if not row:
            return default
        return str(row["value"]).strip().lower() in ("1", "true", "yes")

    # ── Fleet synchronization ────────────────────────────────────────────

    def sync_fleet(self, fleet_cfg: dict[str, Any], *, now: float | None = None) -> dict[str, Any]:
        ts = _now() if now is None else float(now)
        if fleet_cfg.get("schema") != "sansheng-video/fleet/v1":
            raise ValueError(f"Unsupported fleet schema: {fleet_cfg.get('schema')!r}")
        policies = fleet_cfg.get("policies") or {}
        enforce_pm = bool(policies.get("enforce_principal_mutex", False))
        instances = fleet_cfg.get("instances") or []
        synced = 0
        with self._tx() as conn:
            conn.execute(
                "INSERT INTO meta(key, value) VALUES ('enforce_principal_mutex', ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                ("1" if enforce_pm else "0",),
            )
            conn.execute(
                "INSERT INTO meta(key, value) VALUES ('policies_json', ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (json.dumps(policies, ensure_ascii=False),),
            )
            for inst in instances:
                rid = str(inst["id"]).strip()
                kind = str(inst["kind"]).strip()
                min_gap = float(inst.get("min_gap_s") or 0.0)
                conn.execute(
                    """
                    INSERT INTO resources(
                        resource_id, kind, resource_class, backend, families_json, serves_json,
                        principal_ref, egress_ref, binds_json, capacity, min_gap_s, billing,
                        mode, limits_json, authorization_json, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(resource_id) DO UPDATE SET
                        kind=excluded.kind,
                        resource_class=excluded.resource_class,
                        backend=excluded.backend,
                        families_json=excluded.families_json,
                        serves_json=excluded.serves_json,
                        principal_ref=excluded.principal_ref,
                        egress_ref=excluded.egress_ref,
                        binds_json=excluded.binds_json,
                        capacity=excluded.capacity,
                        min_gap_s=excluded.min_gap_s,
                        billing=excluded.billing,
                        mode=excluded.mode,
                        limits_json=excluded.limits_json,
                        authorization_json=excluded.authorization_json,
                        updated_at=excluded.updated_at
                    """,
                    (
                        rid,
                        kind,
                        str(inst.get("resource_class") or ""),
                        str(inst.get("backend") or ""),
                        json.dumps(inst.get("families") or [], ensure_ascii=False),
                        json.dumps(inst.get("serves") or [], ensure_ascii=False),
                        inst.get("principal_ref"),
                        inst.get("egress_ref"),
                        json.dumps(inst.get("binds") or [], ensure_ascii=False),
                        int(inst.get("capacity") or 1),
                        min_gap,
                        str(inst.get("billing") or "subscription"),
                        str(inst.get("mode") or "active"),
                        json.dumps(inst.get("limits") or {}, ensure_ascii=False),
                        json.dumps(inst["authorization"], ensure_ascii=False)
                        if inst.get("authorization") is not None
                        else None,
                        ts,
                    ),
                )
                conn.execute(
                    "INSERT OR IGNORE INTO health(resource_id, status, reason, updated_at) "
                    "VALUES (?, 'ready', '', ?)",
                    (rid, ts),
                )
                if kind == "rate_gate" or min_gap > 0:
                    conn.execute(
                        "INSERT INTO gates(gate_id, min_gap_s, last_used_at) VALUES (?, ?, 0.0) "
                        "ON CONFLICT(gate_id) DO UPDATE SET min_gap_s = excluded.min_gap_s",
                        (rid, min_gap),
                    )
                synced += 1
            self._log(conn, "*", "fleet_synced", {"count": synced, "enforce_principal_mutex": enforce_pm}, ts)
        return {"ok": True, "synced_instances": synced, "enforce_principal_mutex": enforce_pm}

    # ── Health & reservations ────────────────────────────────────────────

    def set_health(
        self,
        resource_id: str,
        status: str,
        *,
        cooldown_until: float | str | None = None,
        reason: str = "",
        balance: float | None = None,
        now: float | None = None,
    ) -> dict[str, Any]:
        allowed = {"ready", "cooling", "exhausted", "quarantined", "logged_out", "disabled"}
        if status not in allowed:
            raise ValueError(f"Invalid health status {status!r}; expected one of {sorted(allowed)}")
        ts = _now() if now is None else float(now)
        cd = _iso_to_ts(cooldown_until)
        with self._tx() as conn:
            conn.execute(
                """
                INSERT INTO health(resource_id, status, cooldown_until, reason, balance, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(resource_id) DO UPDATE SET
                    status=excluded.status,
                    cooldown_until=excluded.cooldown_until,
                    reason=excluded.reason,
                    balance=COALESCE(excluded.balance, health.balance),
                    updated_at=excluded.updated_at
                """,
                (resource_id, status, cd, reason, balance, ts),
            )
            self._log(
                conn,
                resource_id,
                "health_updated",
                {"status": status, "cooldown_until": cd, "reason": reason, "balance": balance},
                ts,
            )
        return {"ok": True, "resource_id": resource_id, "status": status, "cooldown_until": cd}

    def reserve(
        self,
        resource_id: str,
        project: str,
        *,
        until: float | str | None = None,
        note: str = "",
        now: float | None = None,
    ) -> dict[str, Any]:
        ts = _now() if now is None else float(now)
        until_ts = _iso_to_ts(until)
        with self._tx() as conn:
            conn.execute(
                """
                INSERT INTO reservations(resource_id, project, until_ts, note, created_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(resource_id) DO UPDATE SET
                    project=excluded.project,
                    until_ts=excluded.until_ts,
                    note=excluded.note,
                    created_at=excluded.created_at
                """,
                (resource_id, project, until_ts, note, ts),
            )
            self._log(conn, resource_id, "reserved", {"project": project, "until_ts": until_ts, "note": note}, ts)
        return {"ok": True, "resource_id": resource_id, "project": project, "until_ts": until_ts}

    def unreserve(self, resource_id: str, *, now: float | None = None) -> dict[str, Any]:
        ts = _now() if now is None else float(now)
        with self._tx() as conn:
            cur = conn.execute("DELETE FROM reservations WHERE resource_id = ?", (resource_id,))
            self._log(conn, resource_id, "unreserved", {"removed": cur.rowcount}, ts)
        return {"ok": True, "removed": cur.rowcount}

    # ── Lazy crash reaping (fail-safe for remote leases) ─────────────────

    def _reap_locked(
        self,
        conn: sqlite3.Connection,
        *,
        now: float,
        dry_run: bool = False,
        remote_probe_results: dict[str, str] | None = None,
        local_pid_check: bool = True,
    ) -> dict[str, Any]:
        probes = remote_probe_results or {}
        reaped: list[dict[str, Any]] = []
        stale_unknown: list[dict[str, Any]] = []
        local_host = socket.gethostname()

        # Clear expired cooldowns and reservations
        if not dry_run:
            conn.execute(
                "UPDATE health SET status = 'ready', cooldown_until = NULL, reason = '' "
                "WHERE status = 'cooling' AND cooldown_until IS NOT NULL AND cooldown_until <= ?",
                (now,),
            )
            conn.execute(
                "DELETE FROM reservations WHERE until_ts IS NOT NULL AND until_ts <= ?",
                (now,),
            )
            conn.execute("DELETE FROM waiters WHERE last_seen < ?", (now - 300.0,))

        rows = conn.execute(
            """
            SELECT l.*, h.pid, h.host, h.heartbeat_at
            FROM leases l
            LEFT JOIN holders h ON h.holder_id = l.holder_id
            """
        ).fetchall()

        for row in rows:
            rid = row["resource_id"]
            kind = row["liveness_kind"]
            reason = None
            if kind == "local":
                pid = int(row["pid"] or 0)
                host = str(row["host"] or "")
                if local_pid_check and pid > 0 and host == local_host and not _pid_alive(pid):
                    reason = f"local_pid_dead({pid})"
                elif now > float(row["expires_at"]):
                    reason = "local_ttl_expired"
            else:
                verdict = probes.get(rid)
                hard_dl = row["hard_deadline"]
                if verdict in ("done", "absent", "exited"):
                    reason = f"remote_probe_{verdict}"
                elif hard_dl is not None and now >= float(hard_dl):
                    reason = "remote_hard_deadline_exceeded"
                elif verdict == "unknown" or now > float(row["expires_at"]):
                    # Fail-safe: unreachable/unknown remote lease is NEVER reaped before hard_deadline
                    stale_unknown.append({
                        "resource_id": rid,
                        "holder_id": row["holder_id"],
                        "token": row["token"],
                        "hard_deadline": hard_dl,
                        "status": "stale-unknown",
                    })
                    continue

            if reason:
                entry = {
                    "resource_id": rid,
                    "holder_id": row["holder_id"],
                    "token": row["token"],
                    "liveness_kind": kind,
                    "reason": reason,
                }
                reaped.append(entry)
                if not dry_run:
                    conn.execute("DELETE FROM leases WHERE resource_id = ?", (rid,))
                    self._log(conn, rid, "lease_reaped", entry, now)

        return {"reaped": reaped, "stale_unknown": stale_unknown, "dry_run": dry_run}

    def reap(
        self,
        *,
        dry_run: bool = False,
        remote_probe_results: dict[str, str] | None = None,
        now: float | None = None,
        local_pid_check: bool = True,
    ) -> dict[str, Any]:
        ts = _now() if now is None else float(now)
        with self._tx() as conn:
            return self._reap_locked(
                conn,
                now=ts,
                dry_run=dry_run,
                remote_probe_results=remote_probe_results,
                local_pid_check=local_pid_check,
            )

    # ── Atomic multi-resource acquire ────────────────────────────────────

    def _expand_claim_set(self, conn: sqlite3.Connection, resource_ids: list[str]) -> list[str]:
        enforce_pm = self._get_policy_bool(conn, "enforce_principal_mutex", False)
        expanded: list[str] = []
        seen: set[str] = set()

        def _add(x: str) -> None:
            if x and x not in seen:
                seen.add(x)
                expanded.append(x)

        for rid in resource_ids:
            _add(rid)
            row = conn.execute(
                "SELECT egress_ref, binds_json, principal_ref FROM resources WHERE resource_id = ?",
                (rid,),
            ).fetchone()
            if not row:
                continue
            for b in json.loads(row["binds_json"] or "[]"):
                _add(str(b))
            if row["egress_ref"]:
                _add(str(row["egress_ref"]))
            if enforce_pm and row["principal_ref"]:
                _add(f"principal:{row['principal_ref']}")
        return expanded

    def _check_resource_eligible(
        self,
        conn: sqlite3.Connection,
        rid: str,
        *,
        holder_id: str,
        project: str,
        now: float,
        authorize_budget_usd: float | None = None,
    ) -> tuple[bool, dict[str, Any] | None]:
        res = conn.execute("SELECT * FROM resources WHERE resource_id = ?", (rid,)).fetchone()
        if res is None and not rid.startswith(("principal:", "egress:", "egress/")):
            return False, {
                "resource_id": rid,
                "code": "unregistered_resource",
                "reason": "Resource must be registered via sync_fleet before acquiring lease (blocks unregistered metered billing bypass)",
            }
        if res is not None:
            if res["mode"] == "disabled":
                return False, {"resource_id": rid, "code": "disabled", "reason": "Resource mode is disabled"}
            if res["billing"] == "metered":
                auth = json.loads(res["authorization_json"]) if res["authorization_json"] else None
                ok_auth, auth_reason = _is_metered_authorized(
                    auth, now=now, override_budget_usd=authorize_budget_usd
                )
                if not ok_auth:
                    return False, {"resource_id": rid, "code": auth_reason, "reason": "Metered billing requires explicit unexpired budget authorization"}

        hl = conn.execute("SELECT * FROM health WHERE resource_id = ?", (rid,)).fetchone()
        if hl is not None and hl["status"] != "ready":
            return False, {
                "resource_id": rid,
                "code": f"health_{hl['status']}",
                "cooldown_until": hl["cooldown_until"],
                "reason": hl["reason"] or f"Resource health is {hl['status']}",
            }

        rsv = conn.execute("SELECT * FROM reservations WHERE resource_id = ?", (rid,)).fetchone()
        if rsv is not None and rsv["project"] != project:
            return False, {
                "resource_id": rid,
                "code": "reserved",
                "reserved_for": rsv["project"],
                "until_ts": rsv["until_ts"],
                "reason": f"Reserved for project '{rsv['project']}'",
            }

        lease = conn.execute("SELECT * FROM leases WHERE resource_id = ?", (rid,)).fetchone()
        if lease is not None and lease["holder_id"] != holder_id:
            return False, {
                "resource_id": rid,
                "code": "leased",
                "holder_id": lease["holder_id"],
                "project": lease["project"],
                "unit_id": lease["unit_id"],
                "token": lease["token"],
                "expires_at": lease["expires_at"],
                "reason": f"Held by '{lease['holder_id']}' (project={lease['project']}, token={lease['token']})",
            }
        return True, None

    def acquire(
        self,
        resource_ids: list[str],
        *,
        holder_id: str,
        project: str = "",
        unit_id: str = "",
        purpose: str = "production",
        agent: str = "",
        window_label: str = "",
        pid: int | None = None,
        liveness_kind: str = "local",
        liveness_ref: dict[str, Any] | None = None,
        ttl_s: float = 90.0,
        hard_deadline_s: float | None = None,
        authorize_budget_usd: float | None = None,
        now: float | None = None,
    ) -> dict[str, Any]:
        if not resource_ids:
            return {"ok": False, "status": "DENIED", "blockers": [{"code": "empty_request", "reason": "No resources specified"}]}
        ts = _now() if now is None else float(now)
        eff_pid = os.getpid() if pid is None else int(pid)
        host = socket.gethostname()
        hard_dl = (ts + float(hard_deadline_s)) if hard_deadline_s is not None else None

        with self._tx() as conn:
            self._reap_locked(conn, now=ts)
            expanded = self._expand_claim_set(conn, resource_ids)
            blockers: list[dict[str, Any]] = []
            for rid in expanded:
                ok, blk = self._check_resource_eligible(
                    conn,
                    rid,
                    holder_id=holder_id,
                    project=project,
                    now=ts,
                    authorize_budget_usd=authorize_budget_usd,
                )
                if not ok and blk:
                    blockers.append(blk)
            if blockers:
                hard_codes = {
                    "disabled", "unregistered_resource",
                    "metered_billing_unauthorized", "metered_budget_missing_or_zero", "metered_authorization_expired",
                }
                status = "DENIED" if any(b["code"] in hard_codes for b in blockers) else "WAIT"
                return {"ok": False, "status": status, "requested": expanded, "blockers": blockers}

            conn.execute(
                """
                INSERT INTO holders(holder_id, agent, window_label, project, host, pid, started_at, heartbeat_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(holder_id) DO UPDATE SET
                    agent=CASE WHEN excluded.agent != '' THEN excluded.agent ELSE holders.agent END,
                    window_label=CASE WHEN excluded.window_label != '' THEN excluded.window_label ELSE holders.window_label END,
                    project=CASE WHEN excluded.project != '' THEN excluded.project ELSE holders.project END,
                    host=excluded.host,
                    pid=excluded.pid,
                    heartbeat_at=excluded.heartbeat_at
                """,
                (holder_id, agent, window_label, project, host, eff_pid, ts, ts),
            )

            tokens: dict[str, int] = {}
            for rid in expanded:
                existing = conn.execute(
                    "SELECT token FROM leases WHERE resource_id = ? AND holder_id = ?",
                    (rid, holder_id),
                ).fetchone()
                tok = int(existing["token"]) if existing else self._next_token(conn, rid)
                tokens[rid] = tok
                conn.execute(
                    """
                    INSERT INTO leases(
                        resource_id, holder_id, project, unit_id, purpose, token,
                        acquired_at, expires_at, liveness_kind, liveness_ref_json, hard_deadline
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(resource_id) DO UPDATE SET
                        unit_id=excluded.unit_id,
                        purpose=excluded.purpose,
                        expires_at=excluded.expires_at,
                        liveness_kind=excluded.liveness_kind,
                        liveness_ref_json=excluded.liveness_ref_json,
                        hard_deadline=COALESCE(excluded.hard_deadline, leases.hard_deadline)
                    """,
                    (
                        rid,
                        holder_id,
                        project,
                        unit_id,
                        purpose,
                        tok,
                        ts,
                        ts + float(ttl_s),
                        liveness_kind,
                        json.dumps(liveness_ref or {}, ensure_ascii=False),
                        hard_dl,
                    ),
                )
                self._log(
                    conn,
                    rid,
                    "lease_acquired",
                    {"holder_id": holder_id, "project": project, "unit_id": unit_id, "token": tok, "purpose": purpose},
                    ts,
                )
            return {
                "ok": True,
                "status": "ACQUIRED",
                "holder_id": holder_id,
                "resources": expanded,
                "tokens": tokens,
                "expires_at": ts + float(ttl_s),
            }

    # ── Work-conserving weighted fair-share allocator ────────────────────

    def _compute_fair_targets(
        self,
        conn: sqlite3.Connection,
        resource_class: str,
        *,
        now: float,
    ) -> tuple[list[str], dict[str, int]]:
        """Return (healthy_eligible_ids, {project: target_share})."""
        all_rows = conn.execute(
            "SELECT resource_id, mode, billing, authorization_json FROM resources WHERE resource_class = ? ORDER BY resource_id",
            (resource_class,),
        ).fetchall()
        healthy: list[str] = []
        for r in all_rows:
            rid = r["resource_id"]
            if r["mode"] != "active":
                continue
            if r["billing"] == "metered":
                auth = json.loads(r["authorization_json"]) if r["authorization_json"] else None
                if not _is_metered_authorized(auth, now=now)[0]:
                    continue
            hl = conn.execute("SELECT status FROM health WHERE resource_id = ?", (rid,)).fetchone()
            if hl and hl["status"] != "ready":
                continue
            healthy.append(rid)

        # Active projects: distinct projects currently holding OR waiting on this resource_class
        proj_weights: dict[str, float] = {}
        proj_order: list[str] = []

        w_rows = conn.execute(
            "SELECT project, MAX(priority) AS prio, MIN(enqueued_at) AS first_ts "
            "FROM waiters WHERE resource_class = ? GROUP BY project ORDER BY first_ts ASC",
            (resource_class,),
        ).fetchall()
        for wr in w_rows:
            p = wr["project"]
            proj_weights[p] = max(0.1, float(wr["prio"] or 1.0))
            proj_order.append(p)

        h_rows = conn.execute(
            """
            SELECT l.project, MIN(l.acquired_at) AS first_ts
            FROM leases l
            JOIN resources r ON r.resource_id = l.resource_id
            WHERE r.resource_class = ?
            GROUP BY l.project
            ORDER BY first_ts ASC
            """,
            (resource_class,),
        ).fetchall()
        for hr in h_rows:
            p = hr["project"]
            if p not in proj_weights:
                proj_weights[p] = 1.0
                proj_order.append(p)

        H = len(healthy)
        targets: dict[str, int] = {}
        if not proj_order or H == 0:
            return healthy, targets
        if len(proj_order) == 1:
            # Single active project takes ALL healthy instances (work-conserving)
            targets[proj_order[0]] = H
            return healthy, targets

        total_w = sum(proj_weights[p] for p in proj_order)
        if H >= len(proj_order):
            assigned = 0
            for p in proj_order:
                share = max(1, int(math.floor(H * proj_weights[p] / total_w)))
                targets[p] = share
                assigned += share
            rem = H - assigned
            idx = 0
            while rem > 0:
                targets[proj_order[idx % len(proj_order)]] += 1
                rem -= 1
                idx += 1
        else:
            # Fewer instances than projects: top-priority/earliest projects get 1 slot each
            ranked = sorted(proj_order, key=lambda p: (-proj_weights[p], proj_order.index(p)))
            for i, p in enumerate(ranked):
                targets[p] = 1 if i < H else 0
        return healthy, targets

    def claim(
        self,
        resource_class: str,
        *,
        holder_id: str,
        project: str,
        want_min: int = 1,
        want_max: int | str | None = "all",
        priority: float = 1.0,
        unit_id: str = "",
        purpose: str = "production",
        liveness_kind: str = "local",
        liveness_ref: dict[str, Any] | None = None,
        ttl_s: float = 90.0,
        hard_deadline_s: float | None = None,
        preferred_ids: list[str] | None = None,
        now: float | None = None,
    ) -> dict[str, Any]:
        ts = _now() if now is None else float(now)
        claim_id = f"{holder_id}:{resource_class}"
        max_cap = None if (want_max is None or str(want_max).lower() == "all") else int(want_max)

        with self._tx() as conn:
            self._reap_locked(conn, now=ts)
            conn.execute(
                """
                INSERT INTO waiters(claim_id, holder_id, project, resource_class, want_min, want_max, priority, enqueued_at, last_seen)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(claim_id) DO UPDATE SET
                    want_min=excluded.want_min,
                    want_max=excluded.want_max,
                    priority=excluded.priority,
                    last_seen=excluded.last_seen
                """,
                (claim_id, holder_id, project, resource_class, int(want_min), max_cap, float(priority), ts, ts),
            )

            healthy, targets = self._compute_fair_targets(conn, resource_class, now=ts)
            my_target = targets.get(project, 0)
            if max_cap is not None:
                my_target = min(my_target, max_cap)

            # Count already held by this project in this class
            already_held = [
                r["resource_id"]
                for r in conn.execute(
                    """
                    SELECT l.resource_id FROM leases l
                    JOIN resources r ON r.resource_id = l.resource_id
                    WHERE r.resource_class = ? AND l.project = ?
                    """,
                    (resource_class, project),
                ).fetchall()
            ]
            need = max(0, my_target - len(already_held))

            # Pick free healthy instances (honoring preferred_ids order first)
            ordered = list(healthy)
            if preferred_ids:
                pref_set = {x: i for i, x in enumerate(preferred_ids)}
                ordered.sort(key=lambda rid: (0, pref_set[rid]) if rid in pref_set else (1, rid))

            candidates: list[str] = []
            for rid in ordered:
                if len(candidates) >= need:
                    break
                if rid in already_held:
                    continue
                ok, _ = self._check_resource_eligible(conn, rid, holder_id=holder_id, project=project, now=ts)
                if ok:
                    candidates.append(rid)

            if not candidates and not already_held:
                return {
                    "ok": False,
                    "status": "WAIT",
                    "resource_class": resource_class,
                    "healthy_total": len(healthy),
                    "target_share": my_target,
                    "granted": [],
                    "message": "No free eligible resources right now; waiter registered for cooperative yield.",
                }

        # Acquire each candidate atomically (respecting bound egresses)
        granted: list[str] = []
        tokens: dict[str, int] = {}
        for rid in candidates:
            res = self.acquire(
                [rid],
                holder_id=holder_id,
                project=project,
                unit_id=unit_id,
                purpose=purpose,
                liveness_kind=liveness_kind,
                liveness_ref=liveness_ref,
                ttl_s=ttl_s,
                hard_deadline_s=hard_deadline_s,
                now=ts,
            )
            if res["ok"]:
                granted.append(rid)
                tokens.update(res["tokens"])

        total_held = len(already_held) + len(granted)
        if total_held < want_min:
            return {
                "ok": False,
                "status": "WAIT",
                "resource_class": resource_class,
                "healthy_total": len(healthy),
                "target_share": my_target,
                "granted": granted,
                "tokens": tokens,
                "message": f"Granted {total_held}/{want_min} minimum; waiting for peers to yield.",
            }
        # Clear waiter once target met
        if total_held >= my_target:
            with self._tx() as conn:
                conn.execute("DELETE FROM waiters WHERE claim_id = ?", (claim_id,))
        return {
            "ok": True,
            "status": "CLAIMED",
            "resource_class": resource_class,
            "healthy_total": len(healthy),
            "target_share": my_target,
            "granted": granted,
            "already_held": already_held,
            "tokens": tokens,
        }

    # ── Heartbeat, cooperative yield signal, release & token verification ─

    def renew(
        self,
        holder_id: str,
        resource_ids: list[str] | None = None,
        *,
        ttl_s: float = 90.0,
        now: float | None = None,
    ) -> dict[str, Any]:
        ts = _now() if now is None else float(now)
        with self._tx() as conn:
            self._reap_locked(conn, now=ts)
            conn.execute(
                "UPDATE holders SET heartbeat_at = ? WHERE holder_id = ?",
                (ts, holder_id),
            )
            if resource_ids:
                placeholders = ",".join("?" for _ in resource_ids)
                rows = conn.execute(
                    f"SELECT * FROM leases WHERE holder_id = ? AND resource_id IN ({placeholders})",
                    [holder_id, *resource_ids],
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM leases WHERE holder_id = ?", (holder_id,)
                ).fetchall()

            renewed: dict[str, int] = {}
            by_class: dict[str, list[str]] = {}
            project = ""
            for r in rows:
                rid = r["resource_id"]
                project = project or r["project"]
                renewed[rid] = int(r["token"])
                conn.execute(
                    "UPDATE leases SET expires_at = ? WHERE resource_id = ? AND holder_id = ?",
                    (ts + float(ttl_s), rid, holder_id),
                )
                rc_row = conn.execute(
                    "SELECT resource_class FROM resources WHERE resource_id = ?", (rid,)
                ).fetchone()
                if rc_row and rc_row["resource_class"]:
                    by_class.setdefault(rc_row["resource_class"], []).append(rid)

            # Check whether another active project is waiting -> signal cooperative yield
            yield_plan: dict[str, list[str]] = {}
            for rc, held_rids in by_class.items():
                has_other_waiter = conn.execute(
                    "SELECT 1 FROM waiters WHERE resource_class = ? AND project != ? LIMIT 1",
                    (rc, project),
                ).fetchone()
                if not has_other_waiter:
                    continue
                _, targets = self._compute_fair_targets(conn, rc, now=ts)
                my_target = targets.get(project, len(held_rids))
                excess = max(0, len(held_rids) - my_target)
                if excess > 0:
                    yield_plan[rc] = sorted(held_rids)[-excess:]

            return {
                "ok": bool(renewed),
                "holder_id": holder_id,
                "renewed": renewed,
                "expires_at": ts + float(ttl_s),
                "yield_requested": sum(len(v) for v in yield_plan.values()),
                "yield_candidates": yield_plan,
            }

    def release(
        self,
        holder_id: str,
        resource_ids: list[str] | None = None,
        *,
        tokens: dict[str, int] | None = None,
        now: float | None = None,
    ) -> dict[str, Any]:
        ts = _now() if now is None else float(now)
        released: list[str] = []
        rejected: list[dict[str, Any]] = []
        with self._tx() as conn:
            if resource_ids:
                expanded = self._expand_claim_set(conn, resource_ids)
                placeholders = ",".join("?" for _ in expanded)
                rows = conn.execute(
                    f"SELECT * FROM leases WHERE resource_id IN ({placeholders})",
                    expanded,
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM leases WHERE holder_id = ?", (holder_id,)
                ).fetchall()

            for r in rows:
                rid = r["resource_id"]
                if r["holder_id"] != holder_id:
                    if resource_ids and rid in resource_ids:
                        rejected.append({"resource_id": rid, "reason": "held_by_other_holder"})
                    continue
                if tokens and rid in tokens and int(tokens[rid]) != int(r["token"]):
                    rejected.append({
                        "resource_id": rid,
                        "reason": f"stale_token({tokens[rid]} != {r['token']})",
                    })
                    continue
                conn.execute("DELETE FROM leases WHERE resource_id = ?", (rid,))
                released.append(rid)
                self._log(conn, rid, "lease_released", {"holder_id": holder_id, "token": r["token"]}, ts)
            conn.execute("DELETE FROM waiters WHERE holder_id = ?", (holder_id,))
        return {"ok": len(rejected) == 0, "released": released, "rejected": rejected}

    def verify_token(self, resource_id: str, token: int) -> bool:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT token FROM leases WHERE resource_id = ?", (resource_id,)
            ).fetchone()
            return bool(row and int(row["token"]) == int(token))
        finally:
            conn.close()

    # ── Global rate gate (egress spacing / GPU grab spacing) ─────────────

    def gate_take(
        self,
        gate_id: str,
        *,
        min_gap_s: float | None = None,
        now: float | None = None,
    ) -> dict[str, Any]:
        ts = _now() if now is None else float(now)
        with self._tx() as conn:
            row = conn.execute("SELECT min_gap_s, last_used_at FROM gates WHERE gate_id = ?", (gate_id,)).fetchone()
            gap = float(min_gap_s) if min_gap_s is not None else (float(row["min_gap_s"]) if row else 0.0)
            last_used = float(row["last_used_at"]) if row else 0.0
            elapsed = ts - last_used
            if last_used > 0 and elapsed < gap:
                wait_s = round(gap - elapsed, 3)
                return {"ok": False, "gate_id": gate_id, "wait_s": wait_s, "next_ready_at": last_used + gap}
            conn.execute(
                "INSERT INTO gates(gate_id, min_gap_s, last_used_at) VALUES (?, ?, ?) "
                "ON CONFLICT(gate_id) DO UPDATE SET min_gap_s = excluded.min_gap_s, last_used_at = excluded.last_used_at",
                (gate_id, gap, ts),
            )
            return {"ok": True, "gate_id": gate_id, "wait_s": 0.0, "taken_at": ts}

    # ── External submit write-ahead idempotency (SUBMIT_INTENT) ──────────

    def submit_intent(
        self,
        *,
        unit_id: str,
        shot_id: str,
        request_hash: str,
        attempt_id: str,
        resource_id: str,
        token: int,
        external_ref: dict[str, Any] | None = None,
        now: float | None = None,
    ) -> dict[str, Any]:
        ts = _now() if now is None else float(now)
        effect_id = f"eff-{uuid.uuid4().hex[:12]}"
        with self._tx() as conn:
            lease = conn.execute("SELECT token FROM leases WHERE resource_id = ?", (resource_id,)).fetchone()
            if not lease or int(lease["token"]) != int(token):
                return {
                    "ok": False,
                    "code": "stale_fencing_token",
                    "reason": f"Resource {resource_id} lease token mismatch (given {token})",
                }
            inflight = conn.execute(
                "SELECT * FROM effects WHERE unit_id = ? AND request_hash = ? "
                "AND state IN ('SUBMIT_INTENT', 'SUBMITTED', 'UNKNOWN')",
                (unit_id, request_hash),
            ).fetchone()
            if inflight:
                return {
                    "ok": False,
                    "code": "duplicate_inflight_effect",
                    "existing_effect_id": inflight["effect_id"],
                    "existing_state": inflight["state"],
                    "existing_attempt_id": inflight["attempt_id"],
                    "reason": "In-flight external submission already recorded; reconcile via recover() before retrying.",
                }
            conn.execute(
                """
                INSERT INTO effects(
                    effect_id, unit_id, shot_id, request_hash, attempt_id,
                    resource_id, token, state, external_ref_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'SUBMIT_INTENT', ?, ?, ?)
                """,
                (
                    effect_id,
                    unit_id,
                    shot_id,
                    request_hash,
                    attempt_id,
                    resource_id,
                    int(token),
                    json.dumps(external_ref or {}, ensure_ascii=False),
                    ts,
                    ts,
                ),
            )
            self._log(
                conn,
                resource_id,
                "submit_intent",
                {"effect_id": effect_id, "unit_id": unit_id, "shot_id": shot_id, "attempt_id": attempt_id, "token": token},
                ts,
            )
            return {"ok": True, "effect_id": effect_id, "state": "SUBMIT_INTENT"}

    def update_effect(
        self,
        effect_id: str,
        state: str,
        *,
        external_ref: dict[str, Any] | None = None,
        now: float | None = None,
    ) -> dict[str, Any]:
        allowed = {"SUBMITTED", "VERIFIED", "ABSENT", "UNKNOWN", "FAILED"}
        if state not in allowed:
            raise ValueError(f"Invalid effect state {state!r}")
        ts = _now() if now is None else float(now)
        with self._tx() as conn:
            row = conn.execute("SELECT resource_id, external_ref_json FROM effects WHERE effect_id = ?", (effect_id,)).fetchone()
            if not row:
                return {"ok": False, "code": "not_found"}
            merged = json.loads(row["external_ref_json"] or "{}")
            if external_ref:
                merged.update(external_ref)
            conn.execute(
                "UPDATE effects SET state = ?, external_ref_json = ?, updated_at = ? WHERE effect_id = ?",
                (state, json.dumps(merged, ensure_ascii=False), ts, effect_id),
            )
            self._log(conn, row["resource_id"], f"effect_{state.lower()}", {"effect_id": effect_id, "ref": merged}, ts)
            return {"ok": True, "effect_id": effect_id, "state": state, "external_ref": merged}

    # ── Status & Explain ─────────────────────────────────────────────────

    def verify_fencing_token(self, resource_id: str, token: int) -> bool:
        """Backward-compatible alias for verify_token()."""
        return self.verify_token(resource_id, token)

    def status(self, *, now: float | None = None) -> dict[str, Any]:
        ts = _now() if now is None else float(now)
        with self._tx() as conn:
            reap_info = self._reap_locked(conn, now=ts, dry_run=True)
            resources = [dict(r) for r in conn.execute("SELECT * FROM resources ORDER BY resource_id").fetchall()]
            health = {r["resource_id"]: dict(r) for r in conn.execute("SELECT * FROM health").fetchall()}
            leases = {r["resource_id"]: dict(r) for r in conn.execute("SELECT * FROM leases").fetchall()}
            reservations = {r["resource_id"]: dict(r) for r in conn.execute("SELECT * FROM reservations").fetchall()}
            waiters = [dict(r) for r in conn.execute("SELECT * FROM waiters ORDER BY enqueued_at").fetchall()]
            inflight_effects = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM effects WHERE state IN ('SUBMIT_INTENT', 'SUBMITTED', 'UNKNOWN') ORDER BY created_at"
                ).fetchall()
            ]
        return {
            "ts": ts,
            "db_path": str(self.db_path),
            "resources": [
                {
                    "id": r["resource_id"],
                    "kind": r["kind"],
                    "class": r["resource_class"],
                    "backend": r["backend"],
                    "families": json.loads(r["families_json"]),
                    "mode": r["mode"],
                    "billing": r["billing"],
                    "health": health.get(r["resource_id"], {"status": "ready"}),
                    "lease": leases.get(r["resource_id"]),
                    "reservation": reservations.get(r["resource_id"]),
                }
                for r in resources
            ],
            "leases_count": len(leases),
            "waiters": waiters,
            "inflight_effects": inflight_effects,
            "stale_unknown": reap_info["stale_unknown"],
        }


# ── CLI ──────────────────────────────────────────────────────────────────

def _run_wrapped(ledger: LeaseLedger, args: argparse.Namespace) -> int:
    holder_id = args.holder or f"wrap-{os.getpid()}-{uuid.uuid4().hex[:6]}"
    cmd = list(args.cmd)
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]
    if not cmd:
        print("No command provided after --", file=sys.stderr)
        return 2

    if args.resource:
        res = ledger.acquire(
            args.resource,
            holder_id=holder_id,
            project=args.project,
            unit_id=args.unit or "",
            purpose=args.purpose,
            ttl_s=args.ttl,
        )
        if not res["ok"]:
            print(json.dumps(res, ensure_ascii=False, indent=2), file=sys.stderr)
            return 10
        held_ids = res["resources"]
        tokens = res["tokens"]
    else:
        res = ledger.claim(
            args.claim_class,
            holder_id=holder_id,
            project=args.project,
            want_min=args.want_min,
            want_max=args.want_max,
            priority=args.priority,
            unit_id=args.unit or "",
            purpose=args.purpose,
            ttl_s=args.ttl,
        )
        if not res["ok"]:
            print(json.dumps(res, ensure_ascii=False, indent=2), file=sys.stderr)
            return 10
        held_ids = res["granted"]
        tokens = res["tokens"]

    stop_evt = threading.Event()

    def _beat() -> None:
        interval = max(5.0, min(20.0, args.ttl / 3.0))
        while not stop_evt.wait(interval):
            try:
                ledger.renew(holder_id, held_ids, ttl_s=args.ttl)
            except Exception:
                pass

    th = threading.Thread(target=_beat, daemon=True)
    th.start()
    env = os.environ.copy()
    env["VIDEO_LEASE_HOLDER"] = holder_id
    env["VIDEO_LEASE_RESOURCES"] = ",".join(held_ids)
    env["VIDEO_LEASE_TOKENS_JSON"] = json.dumps(tokens, ensure_ascii=False)
    try:
        proc = subprocess.run(cmd, env=env)
        return int(proc.returncode)
    finally:
        stop_evt.set()
        th.join(timeout=2.0)
        ledger.release(holder_id, held_ids, tokens=tokens)


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", default=str(DEFAULT_DB_PATH), help="Path to SQLite WAL ledger")
    sub = ap.add_subparsers(dest="cmd_name", required=True)

    p_sync = sub.add_parser("sync-fleet", help="Sync fleet.json instances & policies into ledger")
    p_sync.add_argument("fleet_json")

    sub.add_parser("status", help="Show current resources, leases, waiters, and in-flight effects")

    p_acq = sub.add_parser("acquire", help="Atomically acquire explicit resources")
    p_acq.add_argument("resources", nargs="+")
    p_acq.add_argument("--holder", required=True)
    p_acq.add_argument("--project", default="")
    p_acq.add_argument("--unit", default="")
    p_acq.add_argument("--purpose", default="production")
    p_acq.add_argument("--liveness", choices=("local", "remote"), default="local")
    p_acq.add_argument("--ttl", type=float, default=90.0)
    p_acq.add_argument("--hard-deadline", type=float, default=None)

    p_rel = sub.add_parser("release", help="Release leases held by holder")
    p_rel.add_argument("--holder", required=True)
    p_rel.add_argument("resources", nargs="*")

    p_rsv = sub.add_parser("reserve", help="Reserve a resource for a project")
    p_rsv.add_argument("resource")
    p_rsv.add_argument("--for", dest="project", required=True)
    p_rsv.add_argument("--until", default=None)
    p_rsv.add_argument("--note", default="")

    p_hl = sub.add_parser("set-health", help="Update resource health / cooldown")
    p_hl.add_argument("resource")
    p_hl.add_argument("status")
    p_hl.add_argument("--cooldown-until", default=None)
    p_hl.add_argument("--reason", default="")

    p_reap = sub.add_parser("reap", help="Reap expired local or confirmed-ended remote leases")
    p_reap.add_argument("--dry-run", action="store_true")

    p_run = sub.add_parser("run", help="Wrap any command with automatic lease acquire/heartbeat/release")
    grp = p_run.add_mutually_exclusive_group(required=True)
    grp.add_argument("--resource", action="append", help="Explicit resource id (repeatable)")
    grp.add_argument("--claim-class", help="Fair-share resource class")
    p_run.add_argument("--project", required=True)
    p_run.add_argument("--holder", default="")
    p_run.add_argument("--unit", default="")
    p_run.add_argument("--purpose", default="production")
    p_run.add_argument("--want-min", type=int, default=1)
    p_run.add_argument("--want-max", default="all")
    p_run.add_argument("--priority", type=float, default=1.0)
    p_run.add_argument("--ttl", type=float, default=90.0)
    p_run.add_argument("cmd", nargs=argparse.REMAINDER)
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    ledger = LeaseLedger(args.db)
    if args.cmd_name == "sync-fleet":
        cfg = json.loads(Path(args.fleet_json).read_text(encoding="utf-8"))
        print(json.dumps(ledger.sync_fleet(cfg), ensure_ascii=False, indent=2))
        return 0
    if args.cmd_name == "status":
        print(json.dumps(ledger.status(), ensure_ascii=False, indent=2))
        return 0
    if args.cmd_name == "acquire":
        res = ledger.acquire(
            args.resources,
            holder_id=args.holder,
            project=args.project,
            unit_id=args.unit,
            purpose=args.purpose,
            liveness_kind=args.liveness,
            ttl_s=args.ttl,
            hard_deadline_s=args.hard_deadline,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res["ok"] else 10
    if args.cmd_name == "release":
        res = ledger.release(args.holder, args.resources or None)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res["ok"] else 1
    if args.cmd_name == "reserve":
        res = ledger.reserve(args.resource, args.project, until=args.until, note=args.note)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    if args.cmd_name == "set-health":
        res = ledger.set_health(
            args.resource,
            args.status,
            cooldown_until=args.cooldown_until,
            reason=args.reason,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    if args.cmd_name == "reap":
        res = ledger.reap(dry_run=args.dry_run)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    if args.cmd_name == "run":
        return _run_wrapped(ledger, args)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
