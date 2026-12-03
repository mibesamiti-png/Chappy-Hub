"""Isolated Hub driver for the opt-in, non-distributable Lab cycle fixture.

No live HLT routes, installed configuration, provider clients, or market data.
Use a trusted matching Lab candidate checkout and a new disposable directory.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import sys
import uuid

from hub_launch import exclusive
from hub_update_transaction import atomic_write

SCOPE = "LOCAL_CONFIGURABLE_SYNTHETIC_CYCLES_ONLY"
JOURNAL = "hub-offline-cycle-agreement.json"
SCHEMA = 1
TERMINAL = frozenset(("COMPLETE", "STOPPED"))


def max_cycles(value):
    if type(value) is not int or not 1 <= value <= 5:
        raise ValueError("OFFLINE_MAX_CYCLES_1_TO_5")
    return value


def projection(data):
    if type(data) is not dict or data.get("scope") != SCOPE:
        raise ValueError("OFFLINE_SCOPE")
    if data.get("research_access") != "LOCKED" or data.get("holdout") != "LOCKED":
        raise ValueError("OFFLINE_SCOPE")
    session = data.get("session_id")
    if type(session) is not str or not re.fullmatch("[0-9a-f]{32}", session):
        raise ValueError("OFFLINE_SESSION_ID")
    cap = max_cycles(data.get("max_cycles"))
    count = data.get("completed_cycles")
    rem = data.get("remaining_cycles")
    if type(count) is not int or not 0 <= count <= cap or type(rem) is not int or rem != cap - count:
        raise ValueError("OFFLINE_PROGRESS")
    return {"scope": SCOPE, "session_id": session, "max_cycles": cap,
            "completed_cycles": count, "remaining_cycles": rem}


def read_agreement(root):
    path = root / JOURNAL
    if not path.is_file() or path.is_symlink() or path.stat().st_size > 4096:
        raise ValueError("OFFLINE_AGREEMENT_NOT_FOUND")
    row = json.loads(path.read_text(encoding="utf-8"))
    fields = {"schema", "session_id", "scope", "max_cycles", "completed_cycles",
              "remaining_cycles", "phase"}
    if (type(row) is not dict or set(row) != fields or type(row["schema"]) is not int
            or row["schema"] != SCHEMA or row["phase"] not in ("READY", "PENDING", "TERMINAL")):
        raise ValueError("OFFLINE_AGREEMENT_FORMAT")
    projection(dict(row, research_access="LOCKED", holdout="LOCKED"))
    return row


def write_agreement(root, row):
    path = root / JOURNAL
    if path.is_symlink():
        raise ValueError("OFFLINE_AGREEMENT_PATH")
    atomic_write(path, (json.dumps(row, sort_keys=True) + "\n").encode("utf-8"))


def adopt(root, peer, selected, session):
    if (root / JOURNAL).exists() or (root / JOURNAL).is_symlink():
        raise ValueError("OFFLINE_AGREEMENT_EXISTS")
    selected = max_cycles(selected)
    pin = projection(peer.status())
    if pin["session_id"] != session or pin["max_cycles"] != selected or pin["completed_cycles"] != 0:
        raise ValueError("OFFLINE_AGREEMENT_MISMATCH")
    row = dict(pin, schema=SCHEMA, phase="READY")
    write_agreement(root, row)
    return row


def verify_against(row, peer_result, *, advance=False):
    remote = projection(peer_result)
    for key in ("scope", "session_id", "max_cycles"):
        if row[key] != remote[key]:
            raise ValueError("OFFLINE_AGREEMENT_MISMATCH")
    before, after = row["completed_cycles"], remote["completed_cycles"]
    if after not in ((before, before + 1) if advance else (before,)):
        raise ValueError("OFFLINE_PROGRESS_MISMATCH")
    return remote


def run_cycles(root, peer, *, pause_after=None):
    row = read_agreement(root)
    if row["phase"] == "PENDING":
        raise ValueError("OFFLINE_PENDING_REVIEW_NO_REPLAY")
    verify_against(row, peer.status())
    if row["phase"] == "TERMINAL":
        return row
    if pause_after is not None and not row["completed_cycles"] < pause_after < row["max_cycles"]:
        raise ValueError("OFFLINE_PAUSE_BOUNDARY")
    answer = None
    # An independent finite tick bound even if the synthetic driver has a bug.
    for _ in range(12 * row["max_cycles"]):
        before = peer.status()
        verify_against(row, before)
        write_agreement(root, dict(row, phase="PENDING"))
        result = peer.tick(response=answer)
        remote = verify_against(row, result, advance=True)
        verify_against(remote, peer.status())
        state = result.get("state")
        if state not in ("NEED_DECISION", "SAVED", "COMPLETE", "STOPPED"):
            raise ValueError("OFFLINE_UNEXPECTED_PEER_STATE")
        if state == "COMPLETE" and remote["remaining_cycles"] != 0:
            raise ValueError("OFFLINE_PREMATURE_COMPLETE")
        row = dict(remote, schema=SCHEMA, phase="TERMINAL" if state in TERMINAL else "READY")
        write_agreement(root, row)
        if state in TERMINAL:
            return row
        # Only pause at an observed complete cycle with no unfinished decision.
        if pause_after == row["completed_cycles"] and state == "SAVED":
            return row
        answer = peer.answer(result) if state == "NEED_DECISION" else None
    raise ValueError("OFFLINE_TICK_BUDGET")


def evidence(root, row, peer):
    verify_against(row, peer.status())
    lab_root = root / "lab"
    saved = []
    items = [("fixed_measurements", lab_root / "synthetic_cycle_fixture.local.json")]
    items.extend(("cycle_%02d_analysis" % n, lab_root / ("synthetic_cycle_%02d" % n) / "analysis.local.json")
                 for n in range(1, row["completed_cycles"] + 1))
    if row["phase"] == "TERMINAL":
        items.append(("terminal", lab_root / "synthetic_cycle_terminal.local.json"))
    terminal = None
    for kind, path in items:
        if kind == "fixed_measurements" and not path.exists() and row["completed_cycles"] == 0:
            continue
        if path.resolve() != path or not path.is_file() or path.stat().st_size > 65536:
            raise ValueError("OFFLINE_EVIDENCE_MISSING_OR_UNSAFE")
        raw = path.read_bytes()
        saved.append({"kind": kind, "sha256": hashlib.sha256(raw).hexdigest()})
        if kind == "terminal":
            data = json.loads(raw)
            if (data.get("state") not in TERMINAL or data.get("scope") != SCOPE
                    or data.get("completed_cycles") != row["completed_cycles"]):
                raise ValueError("OFFLINE_TERMINAL_EVIDENCE_MISMATCH")
            terminal = {"state": data["state"], "reason": data.get("reason")}
    return dict(row, terminal=terminal, saved_evidence=saved, computations_this_process=peer.computations,
                research_access="LOCKED", holdout="LOCKED", real_provider_used=False)


def load_fixture(lab):
    lab = lab.resolve()
    expected = lab / "tests" / "test_runner_zip_synthetic_offline_cycles.py"
    if not expected.is_file() or expected.resolve() != expected:
        raise ValueError("OFFLINE_LAB_CANDIDATE_REQUIRED")
    sys.path[:0] = [str(lab / "operations"), str(lab / "tests"), str(lab)]
    spec = importlib.util.spec_from_file_location("_chappy_lab_offline_fixture", expected)
    if spec is None or spec.loader is None:
        raise ValueError("OFFLINE_LAB_CANDIDATE_REQUIRED")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module.OfflineFixture


def disable_external_io():
    def audit(event, args):
        if event.startswith("socket.") or event in ("subprocess.Popen", "os.startfile", "os.system"):
            raise RuntimeError("OFFLINE_CANDIDATE_EXTERNAL_IO_BLOCKED")
    sys.addaudithook(audit)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lab", type=Path, required=True, help="trusted Lab experimental checkout")
    parser.add_argument("--work-dir", type=Path, required=True, help="new/disposable offline fixture directory")
    parser.add_argument("--max-cycles", type=int, help="before start only (1..5, default 2)")
    parser.add_argument("--approve-max-cycles", type=int, help="explicit agreement to the selected initial cap")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--resume", action="store_true", help="resume saved fixture without changing its cap")
    action.add_argument("--status", action="store_true", help="report saved progress and result digests without a tick")
    parser.add_argument("--pause-after-cycle", type=int, help="fixture-only pause after a completed cycle")
    args = parser.parse_args(argv)
    root = args.work_dir.absolute()
    lab = args.lab.resolve()
    source = Path(__file__).resolve().parent
    if root.resolve() != root or root.is_relative_to(lab) or root.is_relative_to(source):
        raise ValueError("OFFLINE_USE_SEPARATE_DISPOSABLE_DIRECTORY")
    if args.resume or args.status:
        if (args.max_cycles is not None or args.approve_max_cycles is not None
                or (args.status and args.pause_after_cycle is not None)):
            raise ValueError("OFFLINE_APPROVED_LIMIT_IS_IMMUTABLE")
        if not root.is_dir() or not (root / JOURNAL).is_file():
            raise ValueError("OFFLINE_AGREEMENT_NOT_FOUND")
    else:
        cap = max_cycles(2 if args.max_cycles is None else args.max_cycles)
        if args.approve_max_cycles is None or max_cycles(args.approve_max_cycles) != cap:
            raise ValueError("OFFLINE_EXACT_CAP_APPROVAL_REQUIRED")
        if args.pause_after_cycle is not None and not 0 < args.pause_after_cycle < cap:
            raise ValueError("OFFLINE_PAUSE_BOUNDARY")
    disable_external_io()
    OfflineFixture = load_fixture(lab)
    if not (args.resume or args.status):
        root.mkdir(exist_ok=False)
        (root / "lab").mkdir()
    with exclusive(root):
        if args.resume or args.status:
            with OfflineFixture(root / "lab", resume=True) as peer:
                row = read_agreement(root) if args.status else run_cycles(root, peer, pause_after=args.pause_after_cycle)
                summary = evidence(root, row, peer)
        else:
            session = uuid.uuid4().hex
            with OfflineFixture(root / "lab", max_cycles=cap, session_id=session) as peer:
                adopt(root, peer, cap, session)
                summary = evidence(root, run_cycles(root, peer, pause_after=args.pause_after_cycle), peer)
    print(json.dumps(summary, sort_keys=True))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, RuntimeError) as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1)
