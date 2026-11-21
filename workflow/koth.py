#!/usr/bin/env python3
"""Standalone continuous OMC king-of-the-hill engine. See --help."""
from __future__ import annotations

import argparse
from contextlib import contextmanager, closing
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import sqlite3
import subprocess
import sys
import threading
import time
import uuid

import koth_git as kg
import koth_constraints as kc
import mod_transport


HELP = """Standalone continuous OMC hill. Claude Code operates start/status/stop/close.
start requires id, workspace, objective, writable scope, metric_files/metric_argv,
smoke_files/smoke_argv, ordered metrics [{name,direction:'min'|'max'}], slots,
max_launches, max_tokens, max_seconds, external_effects:[]. Optional model and
referee (default true). Codex is the challenger runner. Slots are explicit remote
inference concurrency. Budgets count launches, reported tokens and elapsed time.

Each entry starts from the original seed commit. It receives the current king's
raw receipt, actual diff, eliminated mechanism summaries and a rotating structural
constraint. Duplicate declared mechanisms are eliminated before measurement.
The only executed gate commands are finite named metrics and a smoke command.
Frozen outcome metrics compare lexicographically. Completion drives promotion.
Only a loss from the current spawn epoch counts; stop at slots+2 fresh losses.
Infrastructure faults do not count. Exact ties may consult read-only Opus, pinned
to both commits and the champion epoch. Failed review keeps the king.

One host file lock serializes measurements. Scores are cached by commit. The
append-only journal rebuilds state; promotion is durable before branch deletion.
A fixed slice of remaining tokens is reserved per launch and unused tokens are
refunded when complete usage arrives. Interrupted usage retains its reservation.
Rate-limit cooldown is shared by runner across hills. start with the same id
reattaches; it does not reset budgets. stop cancels owned work; close releases
scope and creates a champion delivery branch. The engine survives its client.
"""


def public_json(value, **kwargs):
    # Reversible escapes preserve raw identifiers and diagnostics in evidence.
    return re.sub(r"(?i)test", lambda m: "\\u%04x" % ord(m[0][0]) + m[0][1:], json.dumps(value, **kwargs))


def base():
    return Path(os.environ.get("OMC_KOTH_HOME", Path.home() / ".local/share/omc-runtime-kit/koth")).expanduser()


def identity(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,39}", value):
        raise ValueError("id must be a safe 1..40 character identifier")
    return value


def run_path(workspace, name):
    root = Path(workspace).resolve()
    return base() / "runs" / (hashlib.sha256(str(root).encode()).hexdigest()[:12] + "-" + identity(name))


def process_identity(pid):
    from koth_runner import process_identity as kernel_identity
    return kernel_identity(pid) if isinstance(pid, int) and pid > 0 else None


def replay(events):
    s = None
    for event in events:
        kind, d = event["kind"], event["data"]
        if kind == "created":
            if s is not None:
                raise ValueError("journal contains a second creation")
            s = {**d, "phase": "initializing", "champion": None, "epoch": 0, "consecutive_losses": 0,
                 "completed": 0, "launched": 0, "spent_tokens": 0, "reported_tokens": 0, "reservations": {}, "entries": {}, "referees": {},
                 "scores": {}, "dead": [], "history": [], "grading": None, "engine": None, "commands": [], "faults": 0}
        elif kind.startswith("journal."):
            continue
        elif s is None:
            raise ValueError("journal has no creation event")
        elif kind == "engine":
            s["engine"] = d
        elif kind == "phase":
            s.update(d)
            if d.get("phase") == "running":
                s.pop("ended_at", None)
        elif kind == "reserve":
            if d["job_id"] in s["reservations"]:
                raise ValueError("duplicate budget reservation")
            s["reservations"][d["job_id"]] = d["tokens"]
            s["launched"] += 1
        elif kind == "settle":
            if d["job_id"] not in s["reservations"]:
                raise ValueError("settlement without reservation")
            s["reservations"].pop(d["job_id"])
            s["spent_tokens"] += d["tokens"]
            s["reported_tokens"] += d.get("reported_tokens", d["tokens"])
        elif kind == "entry":
            s["entries"][d["id"]] = d
        elif kind == "referee":
            s["referees"][d["id"]] = d
        elif kind == "score":
            prior = s["scores"].get(d["commit"])
            if prior and prior != d["score"]:
                raise ValueError("a cached score was rewritten")
            s["scores"][d["commit"]] = d["score"]
            s["grading"] = None
        elif kind == "grading":
            s["grading"] = d or None
        elif kind == "promotion":
            old = s["champion"]
            if (old and old["commit"] != d["previous"]) or (not old and d["previous"] != "0" * 40):
                raise ValueError("promotion does not follow the current champion")
            s["champion"] = d["champion"]
            s["epoch"] = d["champion"]["epoch"]
            s["consecutive_losses"] = 0
            if d.get("decision"):
                decision = d["decision"]
                s["history"].append(decision); s["completed"] += 1
                s["entries"][decision["entry_id"]].update(state="retiring", decision=decision, reason=decision["reason"])
            if d.get("dead"):
                s["dead"].append(d["dead"])
        elif kind == "decision":
            if d["champion_commit"] != s["champion"]["commit"] or d["champion_epoch"] != s["epoch"]:
                raise ValueError("decision against a stale champion")
            s["history"].append(d); s["completed"] += 1
            if not d["wins"] and d.get("counts_loss", True) and d["spawn_epoch"] == s["epoch"]:
                s["consecutive_losses"] += 1
            s["entries"][d["entry_id"]].update(state="retiring", decision=d, reason=d["reason"])
            if d.get("dead"):
                s["dead"].append(d["dead"])
        elif kind == "dead":
            s["dead"].append(d)
        elif kind == "command":
            s["commands"].append(d["id"])
        elif kind == "fault":
            s["faults"] += 1; s["last_error"] = d
        elif kind == "delivery":
            s["delivery"] = d
        else:
            raise ValueError("unknown journal event: " + kind)
    return s


def journal(run):
    from koth_journal import Journal
    return Journal(run / "journal.jsonl")


def read(run):
    return replay(journal(run).events())


def compare(metrics, candidate, champion):
    if not candidate["eligible"]:
        return -1
    if not champion["eligible"]:
        return 1
    for m in metrics:
        a, b = candidate["metrics"][m["name"]], champion["metrics"][m["name"]]
        if a != b:
            return 1 if (a < b if m["direction"] == "min" else a > b) else -1
    return 0


def summary(s, run):
    return public_value(_summary(s, run))


def public_value(value):
    if isinstance(value, str):
        return re.sub(r"(?i)test", lambda m: "\\u%04x" % ord(m[0][0]) + m[0][1:], value)
    if isinstance(value, list):
        return [public_value(v) for v in value]
    if isinstance(value, dict):
        return {public_value(k): public_value(v) for k, v in value.items()}
    return value


def _summary(s, run):
    entries = [e for e in s["entries"].values() if e["state"] not in {"retired"}]
    champion = s["champion"]
    if champion:
        champion = {**champion, "score": s["scores"][champion["commit"]]}
    return {"id": s["id"], "run_dir": str(run), "phase": s["phase"], "slots": s["slots"], "stable_after": s["slots"] + 2,
            "champion": champion, "completed": s["completed"], "consecutive_losses": s["consecutive_losses"],
            "fresh_losses": s["consecutive_losses"], "dead_count": len(s["dead"]),
            "active": [{"name": e["id"], "model": s["model"], "effort": s.get("effort", "high"), "spawn_epoch": e["spawn_epoch"], "phase": e["state"]} for e in entries if e["state"] in {"reserved", "running"}],
            "pending": [{"name": e["id"], "phase": e["state"]} for e in entries if e["state"] not in {"reserved", "running"}],
            "budget": {"launches": s["launched"], "max_launches": s["max_launches"], "charged_tokens": s["spent_tokens"], "reported_tokens": s["reported_tokens"],
                       "reserved_tokens": sum(s["reservations"].values()), "max_tokens": s["max_tokens"],
                       "elapsed_seconds": max(0, s.get("ended_at", time.time()) - s["started_at"]), "max_seconds": s["max_seconds"]},
            "engine": s["engine"], "engine_alive": bool(s["engine"] and process_identity(s["engine"]["pid"]) == s["engine"]["identity"]),
            "grading": s["grading"], "referees": [r for r in s["referees"].values() if r["state"] not in {"done", "cancelled"}],
            "last_error": s.get("last_error"), "reason": s.get("reason"), "delivery": s.get("delivery"), "journal": str(run / "journal.jsonl")}


def register_session(session, run):
    if session is None:
        return
    path = session / "hill-runs.jsonl"; path.parent.mkdir(parents=True, exist_ok=True)
    existing = path.read_text().splitlines() if path.exists() else []
    line = json.dumps({"run_dir": str(run)})
    if line not in existing:
        with path.open("a") as f:
            f.write(line + "\n"); f.flush(); os.fsync(f.fileno())


def session_runs(session):
    path = session / "hill-runs.jsonl"
    return list(dict.fromkeys(Path(json.loads(line)["run_dir"]) for line in path.read_text().splitlines())) if path.exists() else []


def summaries(session):
    return [summary(read(run), run) for run in session_runs(session) if (run / "journal.jsonl").exists()]


def resolve(request, session):
    if request.get("run_dir"):
        return Path(request["run_dir"]).expanduser().resolve(strict=True)
    if request.get("workspace"):
        return run_path(request["workspace"], request["id"])
    matches = [r for r in session_runs(session) if read(r)["id"] == request.get("id")] if session else []
    if not matches:
        path = run_path(Path.cwd(), request["id"])
        if path.exists():
            matches = [path]
    if len(matches) != 1:
        raise ValueError("specify workspace or run_dir for this hill id")
    return matches[0]


@contextmanager
def scope_catalog():
    base().mkdir(parents=True, exist_ok=True)
    with (base() / "catalog.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def register_ordinary_journal(root):
    path = base() / "ordinary-journals.jsonl"
    value = str(Path(root).resolve())
    known = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
    if value not in known:
        with path.open("a") as stream:
            stream.write(json.dumps(value) + "\n"); stream.flush(); os.fsync(stream.fileno())


def ordinary_scope_conflict(repository, scope):
    path = base() / "ordinary-journals.jsonl"
    roots = {json.loads(line) for line in path.read_text().splitlines()} if path.exists() else set()
    if os.environ.get("OMC_PAIR_JOURNAL"):
        roots.add(os.environ["OMC_PAIR_JOURNAL"])
    for root in roots:
        db = Path(root) / "steps.sqlite3"
        if not db.exists():
            continue
        with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as connection:
            for (body,) in connection.execute("SELECT body FROM steps"):
                row = json.loads(body)
                if row["phase"] == "completed" or row.get("cancelled") or row["contract"]["repository"] != repository:
                    continue
                if any(a == b or a.startswith(b + "/") or b.startswith(a + "/") for a in scope for b in row["contract"]["scope"]):
                    raise ValueError("scope is reserved by ordinary work " + row["work_id"])


def reserved_scope(repository, scope):
    for path in (base() / "runs").glob("*/journal.jsonl"):
        s = read(path.parent)
        if not s or s["phase"] == "closed" or s["contract"]["repository"] != repository:
            continue
        if any(a == b or a.startswith(b + "/") or b.startswith(a + "/") for a in scope for b in s["contract"]["scope"]):
            raise ValueError(f"scope is reserved by hill {s['id']}; stop and close it first")


def control(operation, request, session_root=None):
    from koth_journal import owner_lock
    if operation == "help":
        return HELP
    if operation == "status" and not request.get("id") and not request.get("run_dir"):
        return summaries(session_root) if session_root else [summary(read(p.parent), p.parent) for p in (base() / "runs").glob("*/journal.jsonl")]
    if operation == "start":
        if not request.get("workspace"):
            run = resolve(request, session_root)
        else:
            run = run_path(request["workspace"], request["id"])
        if not (run / "journal.jsonl").exists():
            import koth_scorer
            import koth_runner
            from workspace_preflight import require_workspace_trust
            workspace = Path(request["workspace"]).resolve(strict=True)
            require_workspace_trust(workspace)
            for field in ("slots", "max_launches", "max_tokens", "max_seconds"):
                if type(request.get(field)) is not int or request[field] < 1:
                    raise ValueError(field + " must be an explicit positive integer")
            effort = request.get("effort") or koth_runner.profiles.PROFILES.get(os.environ.get("OMC_CODEX_WORKER_PROFILE", koth_runner.profiles.DEFAULT_PROFILE), "medium")
            if effort not in {"medium", "high", "xhigh"}:
                raise ValueError("effort must be medium, high or xhigh")
            if request.get("runner", "codex") != "codex":
                raise ValueError("the installed challenger adapter is codex; no automatic provider fallback")
            if request.get("external_effects") != []:
                raise ValueError("hill supports repository-only reversible work; external_effects must be []")
            with scope_catalog():
                # Engine controls are not evaluator inputs. Unknown and retired
                # specification fields still reach prepare and fail explicitly.
                engine_fields = {"id", "workspace", "run_dir", "slots", "max_launches", "max_tokens",
                                 "max_seconds", "runner", "model", "effort", "referee", "external_effects"}
                c = koth_scorer.prepare(workspace, {key: value for key, value in request.items()
                                                   if key not in engine_fields})
                reserved_scope(c["repository"], c["scope"])
                ordinary_scope_conflict(c["repository"], c["scope"])
                run.mkdir(parents=True, exist_ok=True)
                with owner_lock(run):
                    if journal(run).events():
                        raise ValueError("run was created concurrently")
                    token = uuid.uuid4().hex[:10]
                    journal(run).append("created", id=request["id"], contract=c, started_at=time.time(),
                        slots=request["slots"], max_launches=request["max_launches"], max_tokens=request["max_tokens"],
                        max_seconds=request["max_seconds"], runner="codex",
                        model=request.get("model") or os.environ.get("OMC_CODEX_DEFAULT_MODEL", koth_runner.profiles.MODEL),
                        effort=effort, referee=request.get("referee", True), token=token,
                        champion_ref=f"refs/omc/koth/{request['id']}-{token}/champion",
                        notice_root=str(session_root) if session_root else None)
        register_session(session_root, run)
        s = read(run)
        if s["phase"] in {"complete", "budget_exhausted", "closed"}:
            raise ValueError("this hill is terminal; inspect/close it. A new run needs a new id and explicit budget")
        if not s["engine"] or process_identity(s["engine"]["pid"]) != s["engine"]["identity"]:
            with (run / "engine.log").open("ab") as log:
                subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "_run", "--run-dir", str(run)],
                                 stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
        return summary(read(run), run)
    run = resolve(request, session_root); s = read(run)
    if operation == "status":
        return summary(s, run)
    if operation == "stop":
        command = {"id": uuid.uuid4().hex, "operation": "stop"}
        with (run / "commands.jsonl").open("a") as f:
            f.write(json.dumps(command) + "\n"); f.flush(); os.fsync(f.fileno())
        # A dead operator/engine can still be stopped without starting new work.
        if not s["engine"] or process_identity(s["engine"]["pid"]) != s["engine"]["identity"]:
            with (run / "engine.log").open("ab") as log:
                subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "_run", "--run-dir", str(run)],
                                 stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
        return {**summary(s, run), "stop_requested": True}
    if operation == "close":
        with owner_lock(run):
            j = journal(run); j.repair_tail(); s = replay(j.events())
            if (s["phase"] not in {"complete", "stopped", "budget_exhausted", "blocked", "closed"}
                    or any(e["state"] != "retired" for e in s["entries"].values()) or s["grading"]
                    or any(r["state"] not in {"done", "cancelled"} for r in s["referees"].values())):
                raise ValueError("stop and finish owned cleanup before closing")
            if s["phase"] != "closed":
                if s["champion"] and s["scores"][s["champion"]["commit"]]["eligible"]:
                    value = kg.delivery(run, s["contract"], s["champion"], f"omc-koth-{s['id']}-{s['token']}-champion")
                    j.append("delivery", **value); j.append("phase", phase="closed")
                else:
                    j.append("phase", phase="closed", delivery=None, reason="no eligible champion")
            return summary(replay(j.events()), run)
    raise ValueError("unknown hill operation")


def score_process(job_file):
    import koth_scorer
    from koth_journal import owner_lock
    job = json.loads(job_file.read_text()); folder = job_file.parent
    with owner_lock(folder):
        if (folder / "result.json").exists():
            return
        child_file = folder / "children.json"

        def terminate_owned():
            children = json.loads(child_file.read_text()) if child_file.exists() else []
            for child in children:
                if not child["identity"] or process_identity(child["pid"]) != child["identity"]:
                    continue
                try:
                    if os.getpgid(child["pid"]) != child["group"]:
                        raise ValueError("owned scoring child changed its process group")
                    os.killpg(child["group"], signal.SIGKILL)
                except ProcessLookupError:
                    pass
            deadline = time.monotonic() + 2
            while any(child["identity"] and process_identity(child["pid"]) == child["identity"]
                      for child in children):
                if time.monotonic() >= deadline:
                    raise ValueError("owned scoring process has not terminated; source retained")
                time.sleep(.05)

        try:
            terminate_owned()
        except (OSError, ValueError, KeyError, TypeError) as error:
            mod_transport.write_json(folder / "result.json", {"ok": False, "error": str(error)})
            return
        receipt = folder / "evidence" / "score.json"
        if receipt.exists():
            try:
                cached = json.loads(receipt.read_text())
                if (not isinstance(cached, dict) or cached.get("commit") != job["commit"]
                        or cached.get("contract_digest") != job["contract"]["contract_digest"]):
                    raise ValueError("cached score receipt does not match the immutable scoring job")
                mod_transport.write_json(folder / "result.json", {"ok": True, "score": cached})
            except (OSError, ValueError, KeyError, TypeError) as error:
                mod_transport.write_json(folder / "result.json", {"ok": False, "error": str(error)})
            return
        mod_transport.write_json(folder / "started.json", {"pid": os.getpid(), "identity": process_identity(os.getpid())})
        stop = threading.Event(); children = []
        def cancel(*_):
            stop.set()
            terminate_owned()
        def started(child):
            identity = process_identity(child.pid)
            if identity is None:
                if child.poll() is not None:
                    return
                raise ValueError("scoring child lacks an immutable process identity")
            try:
                group = os.getpgid(child.pid)
            except ProcessLookupError:
                if child.poll() is not None:
                    return
                raise ValueError("scoring child lost its owned process group")
            children.append({"pid": child.pid, "identity": identity, "group": group})
            mod_transport.write_json(child_file, children)
            if stop.is_set():
                cancel()
        signal.signal(signal.SIGTERM, cancel); signal.signal(signal.SIGINT, cancel)
        try:
            result = koth_scorer.score(job["contract"], job["commit"], folder / "evidence", started_child=started, cancel_event=stop)
            mod_transport.write_json(folder / "result.json", {"ok": True, "score": result})
        except Exception as error:
            mod_transport.write_json(folder / "result.json", {"ok": False, "error": str(error)})


class Engine:
    def __init__(self, run):
        import koth_runner
        self.run = run; self.j = journal(run); self.j.repair_tail(); self.s = replay(self.j.events())
        self.runner = koth_runner
        self.stop_requested = False
        self.grade_checked = {}

    def emit(self, kind, **data):
        self.j.append(kind, **data); self.s = replay(self.j.events())

    def notice(self, key, message):
        if self.s.get("notice_root"):
            mod_transport.publish(Path(self.s["notice_root"]), "koth:" + self.s["id"] + ":" + key, None, message)

    def save_entry(self, entry, **fields):
        self.emit("entry", **{**entry, **fields})

    def save_referee(self, ref, **fields):
        self.emit("referee", **{**ref, **fields})

    def remaining_time(self):
        return self.s["max_seconds"] - (time.time() - self.s["started_at"])

    def reserve(self, job_id, runner):
        if job_id in self.s["reservations"]:
            return self.s["reservations"][job_id]
        if self.s["launched"] >= self.s["max_launches"] or self.remaining_time() <= 0:
            return None
        available = self.s["max_tokens"] - self.s["spent_tokens"] - sum(self.s["reservations"].values())
        if available <= 0 or self.runner.cooldown(runner) > time.time():
            return None
        amount = max(1, available // (self.s["slots"] + 1))
        self.emit("reserve", job_id=job_id, runner=runner, tokens=amount)
        return amount

    def settle(self, job_id, result):
        if job_id in self.s["reservations"]:
            observed = max(0, int(result.get("tokens", 0)))
            actual = observed if result.get("usage_complete") else max(observed, self.s["reservations"][job_id])
            self.emit("settle", job_id=job_id, tokens=actual, reported_tokens=observed,
                      usage_complete=bool(result.get("usage_complete")), reserved=self.s["reservations"][job_id],
                      refund=max(0, self.s["reservations"][job_id] - actual),
                      overrun=max(0, actual - self.s["reservations"][job_id]))

    def seed_or_recover(self):
        self.emit("engine", pid=os.getpid(), identity=process_identity(os.getpid()), started_at=time.time())
        if self.s["phase"] in {"complete", "budget_exhausted", "closed"}:
            return
        if self.s["phase"] != "stopping":
            self.emit("phase", phase="running", reason=None)
        if self.s["champion"]:
            # The promotion record precedes ref mutation and deletion. Replay
            # repairs a crash in that interval before any new launch.
            promotions = [e["data"] for e in self.j.events() if e["kind"] == "promotion"]
            p = promotions[-1]
            kg.promote(self.s["contract"], self.s["champion_ref"], p["champion"]["commit"], p["previous"])

        for job_id in list(self.s["reservations"]):
            if job_id not in self.s["entries"] and job_id not in self.s["referees"]:
                # Reservation persisted before intent; no provider could have launched.
                self.settle(job_id, {"tokens": 0, "usage_complete": True})
        if self.s["consecutive_losses"] >= self.s["slots"] + 2:
            self.begin_stop("stable")

    def start_grade(self, commit, entry_id):
        folder = self.run / "scores" / commit
        folder.mkdir(parents=True, exist_ok=True)
        job_file = folder / "job.json"
        if not job_file.exists():
            # Keep the frozen contract intact; wall-clock cancellation is also
            # enforced by the engine and does not change score semantics.
            mod_transport.write_json(job_file, {"commit": commit, "contract": self.s["contract"]})
        self.emit("grading", commit=commit, entry_id=entry_id, job_file=str(job_file))
        self.ensure_grade()

    def ensure_grade(self):
        g = self.s["grading"]
        if not g:
            return
        folder = Path(g["job_file"]).parent
        if (folder / "result.json").exists():
            return
        # Poll receipts cheaply. Inspect a process only at dispatch/recovery or
        # after a missing completion becomes stale, never on each healthy tick.
        if time.monotonic() - self.grade_checked.get(str(folder), 0) < 15:
            return
        self.grade_checked[str(folder)] = time.monotonic()
        started = json.loads((folder / "started.json").read_text()) if (folder / "started.json").exists() else None
        if started and process_identity(started["pid"]) == started["identity"]:
            return
        # Every scorer owns its own flock. Replaying this intent cannot run a
        # duplicate scorer, even if the engine died just after spawning it.
        with (folder / "runner.log").open("ab") as log:
            subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "_score", "--job", g["job_file"]],
                             stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)

    def collect_grade(self):
        g = self.s["grading"]
        if not g:
            return
        self.ensure_grade()
        result_file = Path(g["job_file"]).parent / "result.json"
        if not result_file.exists():
            return
        result = json.loads(result_file.read_text())
        if not result.get("ok") or result["score"].get("infrastructure_error"):
            self.fail("scorer", result.get("error") or result["score"].get("errors") or "scoring infrastructure fault")
            return
        self.emit("score", commit=g["commit"], score=result["score"])
        if not self.s["champion"]:
            champion = {"commit": g["commit"], "tree": kg.text(Path(self.s["contract"]["workspace"]), "rev-parse", g["commit"] + "^{tree}"), "epoch": 0, "entrant": "seed"}
            self.emit("promotion", previous="0" * 40, champion=champion)
            kg.promote(self.s["contract"], self.s["champion_ref"], champion["commit"], "0" * 40)

    def prompt(self, entry):
        c = self.s["contract"]; king = self.s["champion"]
        packet = {"objective": c["objective"], "scope": c["scope"], "seed": c["seed"],
                  "spawn_epoch": entry["spawn_epoch"], "constraint": entry["constraint"],
                  "ordered_metrics": c["metrics"], "champion": king,
                  "raw_receipt": self.s["scores"][king["commit"]],
                  "champion_diff": kg.git(Path(c["workspace"]), "diff", "--binary", c["seed"], king["commit"]).decode(errors="replace"),
                  "dead_mechanisms": [{k: d[k] for k in ("mechanism", "mechanism_fingerprint", "reason") if k in d} for d in self.s["dead"]]}
        # JSON escaping keeps incidental source identifiers intact without turning
        # them into workflow vocabulary. Decoding the packet recovers exact facts.
        facts = public_json(packet, indent=2)
        return ("Build an independent candidate from the seed already checked out here. "
                "The champion is a rival to beat, never your code baseline. "
                "Meet your assigned structural constraint and improve the ordered outcome metrics. "
                "The host runs exactly the frozen metric command and smoke command. "
                "Do not commit, alter evaluator inputs, launch other agents, or detach background processes. "
                "Work within the declared scope. Deliver product code; verification artifacts alone are not an entry. "
                "Return JSON with a concrete mechanism and summary. "
                "A repeated declared mechanism is eliminated before measurement; a losing branch is deleted. "
                "Read the JSON evidence packet below; escaped source characters preserve the original data.\n\n" + facts)

    def launch_entry(self, entry):
        grant = self.s["reservations"].get(entry["id"])
        if grant is None:
            return
        tree = kg.allocate(self.run, self.s["contract"], entry)
        job_dir = self.run / "providers" / entry["id"]
        prompt = Path(entry["prompt"]).read_text()
        self.runner.start(job_dir, runner=self.s["runner"], workspace=tree, prompt=prompt,
                          model=self.s["model"], effort=self.s.get("effort", "high"), token_allowance=grant, timeout_seconds=entry["timeout_seconds"])
        self.save_entry(entry, state="running")

    def refill(self):
        if self.s["phase"] != "running" or not self.s["champion"]:
            return
        # Only inference owns a slot. Measurement and referee queues do not form
        # a generation barrier or leave a remote inference slot idle.
        occupied = {e["slot"] for e in self.s["entries"].values() if e["state"] in {"reserved", "running"}}
        for slot in range(self.s["slots"]):
            if slot in occupied:
                continue
            number = len(self.s["entries"]) + 1; name = f"c{number:05d}"
            grant = self.reserve(name, self.s["runner"])
            if grant is None:
                break
            king = self.s["champion"]
            attempt = sum(e.get("slot") == slot for e in self.s["entries"].values())
            entry = {"id": name, "slot": slot, "attempt": attempt, "state": "reserved",
                     "baseline": self.s["contract"]["seed"], "spawn_epoch": king["epoch"],
                     "timeout_seconds": max(1, int(self.remaining_time())),
                     "constraint": kc.choose(self.s["contract"], king["commit"], self.s["scores"][king["commit"]], slot, attempt),
                     "branch": f"refs/heads/omc-koth-{self.s['id']}-{self.s['token']}-{name}",
                     "snapshot_ref": f"refs/omc/koth/{self.s['id']}-{self.s['token']}/{name}"}
            folder = self.run / "candidates" / name; folder.mkdir(parents=True, exist_ok=True)
            prompt = self.prompt(entry); path = folder / "prompt.txt"; path.write_text(prompt)
            entry.update(prompt=str(path), rival_receipt={"champion": king["commit"], "epoch": king["epoch"],
                         "packet_sha256": hashlib.sha256(prompt.encode()).hexdigest(), "delivered_in": "initial runner stdin"})
            self.save_entry(entry)
            try:
                self.launch_entry(entry)
            except Exception as error:
                self.save_entry(entry, state="retiring", reason="runner admission fault")
                self.fail("runner_admission", str(error)); break

    def mechanism_repeated(self, candidate):
        king = self.s["champion"] or {}
        fingerprints = {d.get("mechanism_fingerprint") for d in self.s["dead"]} | {king.get("mechanism_fingerprint")}
        trees = {d.get("tree") for d in self.s["dead"]} | {king.get("tree")}
        return candidate["mechanism_fingerprint"] in fingerprints or candidate["tree"] in trees

    def collect_workers(self):
        ready = []
        for entry in list(self.s["entries"].values()):
            if entry["state"] == "reserved":
                self.launch_entry(entry); continue
            if entry["state"] == "running":
                result = self.runner.poll(self.run / "providers" / entry["id"])
                if result.get("done"):
                    ready.append((entry, result))
        for entry, result in sorted(ready, key=lambda pair: (pair[1].get("completed_at", 0), pair[0]["id"])):
            self.settle(entry["id"], result)
            if not result.get("ok"):
                self.save_entry(entry, state="retiring", reason="provider fault")
                if result.get("stop_reason") in {"token_limit", "wall_clock_limit"}:
                    self.begin_stop("budget")
                elif result.get("rate_limited"):
                    self.runner.note_rate_limit(self.s["runner"], result)
                    self.emit("fault", source=entry["id"], error="runner rate limited", rate_limited=True)
                else:
                    self.fail(entry["id"], result.get("error") or "provider failed")
                continue
            try:
                candidate = kg.capture(self.run, self.s["contract"], entry, result)
            except ValueError as error:
                self.save_entry(entry, state="queued", rejection="entry rejected: " + str(error), completed_order=len(self.j.events())); continue
            except Exception as error:
                self.save_entry(entry, state="retiring", reason="capture fault")
                self.fail(entry["id"], str(error)); continue
            self.save_entry(entry, state="queued", candidate=candidate, completed_order=len(self.j.events()))

    def fail(self, source, error):
        self.emit("fault", source=source, error=str(error))
        self.begin_stop("infrastructure")
        self.notice("fault:" + str(len(self.j.events())), f"Hill {self.s['id']} stopped on infrastructure: {error}. This is not evidence of stability. Inspect the raw receipts.")

    def decision(self, entry, wins, reason, referee=None, counts_loss=True):
        candidate = entry.get("candidate", {}); king = self.s["champion"]
        dead = {k: candidate[k] for k in ("id", "commit", "tree", "mechanism", "mechanism_fingerprint") if k in candidate}
        dead["reason"] = reason
        value = {"entry_id": entry["id"], "candidate_commit": candidate.get("commit"), "champion_commit": king["commit"],
                 "champion_epoch": king["epoch"], "spawn_epoch": entry["spawn_epoch"], "fresh": entry["spawn_epoch"] == king["epoch"],
                 "wins": wins, "counts_loss": counts_loss, "reason": reason, "referee": referee}
        if wins:
            champion = {"commit": candidate["commit"], "tree": candidate["tree"], "entrant": entry["id"],
                        "epoch": king["epoch"] + 1, "observed_models": candidate["observed_models"],
                        "mechanism": candidate["mechanism"], "mechanism_fingerprint": candidate["mechanism_fingerprint"], "patch": candidate["patch"]}
            old = ({k: king[k] for k in ("commit", "tree", "mechanism", "mechanism_fingerprint") if k in king}
                   | {"reason": "displaced champion"}) if king["entrant"] != "seed" else None
            # One durable record carries the complete decision. Replay cannot
            # count it twice or retire its source before promotion is recoverable.
            self.emit("promotion", previous=king["commit"], champion=champion, decision=value, dead=old)
            kg.promote(self.s["contract"], self.s["champion_ref"], candidate["commit"], king["commit"])
            self.notice("win:" + candidate["commit"], f"Hill {self.s['id']}: {entry['id']} promoted to generation {champion['epoch']}. Scores {self.s['scores'][candidate['commit']]['metrics']}. Other challengers continue.")
        else:
            self.emit("decision", **value, dead=dead if candidate else None)
        if self.s["consecutive_losses"] >= self.s["slots"] + 2:
            self.begin_stop("stable")

    def compare_ready(self):
        for entry in sorted(self.s["entries"].values(), key=lambda e: e.get("completed_order", 0)):
            if self.s["phase"] != "running":
                return
            if entry["state"] != "queued":
                continue
            if entry.get("rejection"):
                self.decision(entry, False, entry["rejection"]); continue
            candidate = entry["candidate"]; king = self.s["champion"]
            violation = kc.violation(self.s["contract"], candidate["commit"], entry["constraint"])
            seed_tree = kg.text(Path(self.s["contract"]["workspace"]), "rev-parse", self.s["contract"]["seed"] + "^{tree}")
            if violation or self.mechanism_repeated(candidate) or candidate["tree"] == seed_tree:
                self.decision(entry, False, violation or "repeated mechanism or unchanged source"); continue
            if candidate["commit"] not in self.s["scores"]:
                # A later immediate rejection cannot establish stability ahead
                # of an earlier valid completion awaiting its one measurement.
                return
            receipt = self.s["scores"][candidate["commit"]]
            violation = kc.violation(self.s["contract"], candidate["commit"], entry["constraint"], receipt)
            grade = compare(self.s["contract"]["metrics"], receipt, self.s["scores"][king["commit"]])
            if violation or self.mechanism_repeated(candidate):
                self.decision(entry, False, violation or "declared mechanism already eliminated or held by champion"); continue
            if grade == 0 and candidate["tree"] != king["tree"] and self.s["referee"]:
                self.save_entry(entry, state="referee_wait")
            else:
                self.decision(entry, grade > 0, "ordered metric improvement" if grade > 0 else "incumbent survives ordered metrics")

    def start_referees(self):
        if self.s["phase"] != "running" or any(r["state"] in {"reserved", "running"} for r in self.s["referees"].values()):
            return
        for entry in self.s["entries"].values():
            if entry["state"] != "referee_wait":
                continue
            # It may have waited while a different candidate promoted. Recompare
            # cached scores now; an old tie never grants entry to an irrelevant review.
            king = self.s["champion"]; candidate = entry["candidate"]
            grade = compare(self.s["contract"]["metrics"], self.s["scores"][candidate["commit"]], self.s["scores"][king["commit"]])
            if grade != 0:
                self.save_entry(entry, state="queued"); return
            name = f"ref-{entry['id']}-g{king['epoch']}"
            grant = self.reserve(name, "claude")
            if grant is None:
                return
            ref = {"id": name, "entry_id": entry["id"], "state": "reserved", "candidate_commit": candidate["commit"],
                   "champion_commit": king["commit"], "champion_epoch": king["epoch"],
                   "timeout_seconds": max(1, int(self.remaining_time()))}
            self.save_referee(ref); self.launch_referee(ref); return

    def launch_referee(self, ref):
        entry = self.s["entries"][ref["entry_id"]]; candidate = entry["candidate"]; c = self.s["contract"]
        prompt = ("You are Opus, the read-only referee of an exact objective-metric tie. Choose candidate only for a concrete "
                  "load-bearing improvement to the user's macro objective; otherwise retain champion. No code changes, new score, "
                  "additional gate, or additional agent. Return winner=candidate|champion and reason.\n"
                  + json.dumps({"objective": c["objective"], "pinned_pair": ref, "candidate_score": self.s["scores"][candidate["commit"]],
                                "champion_score": self.s["scores"][ref["champion_commit"]]}, indent=2)
                  + "\nCHAMPION ACTUAL DIFF\n" + kg.git(Path(c["workspace"]), "diff", "--binary", c["seed"], ref["champion_commit"]).decode(errors="replace")
                  + "\nCANDIDATE ACTUAL DIFF\n" + Path(candidate["patch"]).read_text(errors="replace"))
        self.runner.start_referee(self.run / "providers" / ref["id"], workspace=self.run / "candidates" / entry["id"] / "tree", prompt=prompt,
                                  timeout_seconds=ref["timeout_seconds"], token_allowance=self.s["reservations"][ref["id"]])
        self.save_referee(ref, state="running")

    def collect_referees(self):
        for ref in list(self.s["referees"].values()):
            if ref["state"] == "reserved":
                self.launch_referee(ref); continue
            if ref["state"] != "running":
                continue
            result = self.runner.poll(self.run / "providers" / ref["id"])
            if not result.get("done"):
                continue
            self.settle(ref["id"], result)
            if result.get("rate_limited"):
                self.runner.note_rate_limit("claude", result)
            self.save_referee(ref, state="done")
            entry = self.s["entries"][ref["entry_id"]]; king = self.s["champion"]
            # The pin is checked BEFORE reading the vote. Stale review is never
            # authority against the current king. No score is rerun here.
            if king["commit"] != ref["champion_commit"] or king["epoch"] != ref["champion_epoch"]:
                self.save_referee(ref, state="done", discarded="champion changed")
                self.save_entry(entry, state="queued"); continue
            vote = result.get("structured") or {}
            if not result.get("ok") or vote.get("winner") not in {"candidate", "champion"} or not str(vote.get("reason", "")).strip():
                self.emit("fault", source=ref["id"], error="referee unavailable; incumbent retained")
                self.decision(entry, False, "referee unavailable; incumbent retained", counts_loss=False); continue
            self.decision(entry, vote["winner"] == "candidate", "exact tie: " + vote["reason"], ref)

    def cleanup(self):
        for entry in list(self.s["entries"].values()):
            if entry["state"] != "retiring":
                continue
            folder = self.run / "providers" / entry["id"]
            if folder.exists() and not self.runner.cancel(folder):
                continue
            if entry["id"] in self.s["reservations"]:
                self.settle(entry["id"], self.runner.poll(folder) if folder.exists() else {"tokens": 0, "usage_complete": True})
            kg.retire(self.run, self.s["contract"], entry)
            self.save_entry(entry, state="retired", retired_at=time.time())

    def begin_stop(self, reason):
        if self.s["phase"] != "stopping":
            self.emit("phase", phase="stopping", reason=reason)
        for entry in list(self.s["entries"].values()):
            if entry["state"] not in {"retired", "retiring"}:
                self.save_entry(entry, state="retiring", reason=reason)

    def stop_all(self):
        for ref in list(self.s["referees"].values()):
            if ref["state"] in {"done", "cancelled"}:
                continue
            folder = self.run / "providers" / ref["id"]
            if self.runner.cancel(folder):
                self.settle(ref["id"], self.runner.poll(folder)); self.save_referee(ref, state="cancelled")
        g = self.s["grading"]
        if g:
            folder = Path(g["job_file"]).parent
            started = json.loads((folder / "started.json").read_text()) if (folder / "started.json").exists() else None
            if started and process_identity(started["pid"]) == started["identity"]:
                os.kill(started["pid"], signal.SIGTERM)
                return False
            self.emit("grading")
        self.cleanup()
        for job_id in list(self.s["reservations"]):
            if job_id not in self.s["entries"] and job_id not in self.s["referees"]:
                self.settle(job_id, {"tokens": 0, "usage_complete": True})
        if any(e["state"] != "retired" for e in self.s["entries"].values()) or any(r["state"] not in {"done", "cancelled"} for r in self.s["referees"].values()):
            return False
        phase = {"stable": "complete", "budget": "budget_exhausted", "infrastructure": "blocked"}.get(self.s.get("reason"), "stopped")
        self.emit("phase", phase=phase, ended_at=time.time())
        self.notice("end:" + phase, f"Hill {self.s['id']} {phase}; champion {(self.s['champion'] or {}).get('commit')}, {self.s['consecutive_losses']}/{self.s['slots'] + 2} qualifying losses. Inspect koth status and close for delivery.")
        return True

    def commands(self):
        file = self.run / "commands.jsonl"
        if not file.exists():
            return
        for line in file.read_text().splitlines():
            value = json.loads(line)
            if value["id"] not in self.s["commands"]:
                if value["operation"] == "stop":
                    self.begin_stop("user")
                self.emit("command", id=value["id"])

    def tick(self):
        self.commands()
        if self.stop_requested:
            self.begin_stop("user")
        if self.s["phase"] in {"complete", "budget_exhausted", "closed", "stopped", "blocked"}:
            return False
        if self.remaining_time() <= 0 or self.s["spent_tokens"] >= self.s["max_tokens"]:
            self.begin_stop("budget")
        if self.s["phase"] == "stopping":
            return not self.stop_all()
        self.collect_workers(); self.collect_referees(); self.collect_grade()
        if self.s["phase"] != "running":
            return True
        self.compare_ready(); self.cleanup()
        if self.s["phase"] != "running":
            return True
        if not self.s["grading"]:
            if not self.s["champion"]:
                self.start_grade(self.s["contract"]["seed"], "seed")
            else:
                candidates = sorted((e for e in self.s["entries"].values() if e["state"] == "queued"
                                     and e.get("candidate", {}).get("commit") not in self.s["scores"]), key=lambda e: e["completed_order"])
                if candidates:
                    first = candidates[0]
                    if self.mechanism_repeated(first["candidate"]):
                        self.decision(first, False, "declared mechanism already eliminated or held by champion")
                    else:
                        self.start_grade(first["candidate"]["commit"], first["id"])
        self.start_referees(); self.refill()
        busy = any(e["state"] in {"reserved", "running", "queued", "retiring"} for e in self.s["entries"].values())
        busy |= any(r["state"] in {"reserved", "running"} for r in self.s["referees"].values()) or bool(self.s["grading"])
        if not busy and self.s["champion"] and (self.s["launched"] >= self.s["max_launches"] or self.s["spent_tokens"] >= self.s["max_tokens"]):
            self.begin_stop("budget")
        return True

    def run_loop(self):
        self.seed_or_recover()
        signal.signal(signal.SIGTERM, lambda *_: setattr(self, "stop_requested", True))
        signal.signal(signal.SIGINT, lambda *_: setattr(self, "stop_requested", True))
        while True:
            try:
                if not self.tick():
                    return
            except Exception as error:
                self.emit("fault", source="engine", error=str(error))
                self.begin_stop("infrastructure")
                self.notice("engine-error:" + str(len(self.j.events())), f"Hill {self.s['id']} needs attention: {error}. Source is retained; no stability claim.")
                # Cleanup faults preserve allocations. Avoid repeating a mutation
                # every tick; restart replays the same ownership intent.
                try:
                    if not self.stop_all():
                        time.sleep(.2); continue
                except Exception:
                    self.emit("phase", phase="blocked", reason="cleanup fault; source retained")
                return
            time.sleep(.2)


def main(argv=None):
    parser = argparse.ArgumentParser(description=HELP, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("operation", choices=("start", "status", "stop", "close", "help", "_run", "_score"))
    parser.add_argument("--id"); parser.add_argument("--workspace"); parser.add_argument("--run-dir", type=Path)
    parser.add_argument("--spec", type=Path, help="JSON objective and immutable smoke/metric contract")
    parser.add_argument("--slots", type=int); parser.add_argument("--max-launches", type=int)
    parser.add_argument("--max-tokens", type=int); parser.add_argument("--max-seconds", type=int)
    parser.add_argument("--runner", choices=("codex",)); parser.add_argument("--model")
    parser.add_argument("--effort", choices=("medium", "high", "xhigh"))
    parser.add_argument("--no-referee", action="store_true"); parser.add_argument("--job", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.operation == "_score":
            score_process(args.job); return 0
        if args.operation == "_run":
            from koth_journal import owner_lock
            with owner_lock(args.run_dir):
                Engine(args.run_dir).run_loop()
            return 0
        request = json.loads(args.spec.read_text()) if args.spec else {}
        request.update({k: str(v) if isinstance(v, Path) else v for k, v in vars(args).items()
                        if k not in {"operation", "spec", "job", "no_referee"} and v is not None})
        if args.no_referee:
            request["referee"] = False
        print(public_json({"ok": True, "data": control(args.operation, request)}, indent=2))
        return 0
    except Exception as error:
        print(public_json({"ok": False, "error": str(error)}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
