"""E1 — environmental crash (dispatcher restart) requeues without counting a failure.

Mirrors the rate_limited neutral path: a dead worker whose claim lock was
made by a *different* dispatcher process was killed by the environment
(e.g. ``hermes update`` restarting the gateway), not by a task bug. The
task is released back to ``ready`` without touching ``consecutive_failures``,
so the circuit breaker never trips on an update storm.
"""

from __future__ import annotations

import os

import pytest

from hermes_cli import kanban_db as kb


@pytest.fixture
def kanban_home(tmp_path, monkeypatch):
    """Isolated HERMES_HOME with an empty kanban DB."""
    from pathlib import Path

    home = tmp_path / ".hermes"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    kb.init_db()
    return home


def _exited_status(code: int) -> int:
    """Compose a raw wait-status for ``_record_worker_exit`` (POSIX-only)."""
    if os.name == "nt":
        return code
    return code << 8


# ---------------------------------------------------------------------------
# _claimer_is_stale unit tests
# ---------------------------------------------------------------------------


def test_claimer_is_stale_basic():
    assert kb._claimer_is_stale(None) is False
    assert kb._claimer_is_stale("") is False
    assert kb._claimer_is_stale("not-a-lock") is False
    # Different PID than this process -> stale.
    assert kb._claimer_is_stale(f"host:{os.getpid() + 1}") is True
    # Same PID -> current dispatcher owns it -> not stale.
    assert kb._claimer_is_stale(f"host:{os.getpid()}") is False
    # Same host, non-numeric PID -> parse failure -> not stale (safe path).
    assert kb._claimer_is_stale("Errortia:w0") is False


# ---------------------------------------------------------------------------
# End-to-end through detect_crashed_workers
# ---------------------------------------------------------------------------


def test_environmental_crash_requeues_without_counting_failure(
    kanban_home, monkeypatch,
):
    """A dead worker claimed by an old dispatcher PID is requeued with zero
    failure accounting — the breaker must not trip on an update restart."""
    import hermes_cli.kanban_db as _kb

    monkeypatch.setattr(_kb, "_pid_alive", lambda _pid: False)
    monkeypatch.setenv("HERMES_KANBAN_CRASH_GRACE_SECONDS", "0")

    with kb.connect() as conn:
        host = _kb._claimer_id().split(":", 1)[0]
        tid = kb.create_task(conn, title="env", assignee="a")

        # Claim with a STALE dispatcher PID (simulates a claim made by the
        # dispatcher that was restarted out from under the worker).
        old_pid = os.getpid() + 424242
        kb.claim_task(conn, tid, claimer=f"{host}:{old_pid}")
        conn.execute(
            "UPDATE tasks SET worker_pid=?, consecutive_failures=? "
            "WHERE id=?",
            (70001, 0, tid),
        )
        conn.commit()

        # No _record_worker_exit -> _classify_worker_exit returns unknown.
        crashed = kb.detect_crashed_workers(conn)

        assert tid not in crashed
        env = getattr(_kb.detect_crashed_workers, "_last_environmental", [])
        assert tid in env

        task = kb.get_task(conn, tid)
        assert task.status == "ready", (
            f"environmental kill must requeue ready, got {task.status}"
        )
        assert task.consecutive_failures == 0, (
            "environmental kill must not count a failure, "
            f"got {task.consecutive_failures}"
        )

        # The crashed event carries the environmental marker.
        events = kb.list_events(conn, tid)
        crash_evs = [e for e in events if e.kind == "crashed"]
        assert crash_evs, "expected a crashed event"
        assert (crash_evs[-1].payload or {}).get("environmental") is True

        # Run outcome recorded as crashed (physical truth) with the marker
        # riding in run metadata.
        runs = conn.execute(
            "SELECT outcome, metadata FROM task_runs WHERE task_id=?", (tid,),
        ).fetchall()
        assert runs, "expected a closed run"
        assert runs[-1]["outcome"] == "crashed"
        import json
        meta = json.loads(runs[-1]["metadata"] or "{}")
        assert meta.get("environmental") is True


def test_genuine_crash_still_counts(kanban_home, monkeypatch):
    """A dead worker claimed by the CURRENT dispatcher is a genuine crash and
    must count normally — the environmental path must not swallow real bugs."""
    import hermes_cli.kanban_db as _kb

    monkeypatch.setattr(_kb, "_pid_alive", lambda _pid: False)
    monkeypatch.setenv("HERMES_KANBAN_CRASH_GRACE_SECONDS", "0")

    with kb.connect() as conn:
        tid = kb.create_task(conn, title="genuine", assignee="a")
        # Default claimer == current dispatcher PID -> not stale.
        kb.claim_task(conn, tid)
        conn.execute(
            "UPDATE tasks SET worker_pid=?, consecutive_failures=? "
            "WHERE id=?",
            (70002, 0, tid),
        )
        conn.commit()

        crashed = kb.detect_crashed_workers(conn)

        assert tid in crashed
        env = getattr(_kb.detect_crashed_workers, "_last_environmental", [])
        assert tid not in env

        task = kb.get_task(conn, tid)
        # counter ticked (still below DEFAULT_FAILURE_LIMIT -> ready)
        assert task.consecutive_failures == 1, (
            f"genuine crash must count, got {task.consecutive_failures}"
        )

        events = kb.list_events(conn, tid)
        crash_evs = [e for e in events if e.kind == "crashed"]
        assert crash_evs
        assert (crash_evs[-1].payload or {}).get("environmental") is None
