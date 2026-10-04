"""Small argv/stdin bridge from the Claude mod to the existing Conductor API."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import sys
import uuid

import conductor
import build_worker
import koth
import mod_transport


def mission_at(root: Path) -> dict | None:
    path = root / "mission.json"
    return json.loads(path.read_text()) if path.exists() else None


def execute(operation: str, request: dict, root: Path) -> dict:
    if operation == "mission":
        for key in ("objective", "outcome", "evidence", "constraints"):
            if not isinstance(request.get(key, ""), str):
                raise ValueError(f"mission {key} must be text")
        if not request.get("objective", "").strip() or not request.get("outcome", "").strip():
            raise ValueError("mission requires the user's objective and observable outcome")
        mission = {key: request.get(key, "") for key in ("objective", "outcome", "evidence", "constraints")}
        mod_transport.write_json(root / "mission.json", mission)
        return {"ok": True, "data": mission}
    if operation == "ack":
        mod_transport.acknowledge(root, request["ids"])
        return {"ok": True}
    if operation == "advance":
        if os.environ.get("OMC_EXECUTION_MODE") != "build":
            raise ValueError("push and challenge require an OMC build session")
        if request.get("action") not in {"push", "challenge"}:
            raise ValueError("advance requires push or challenge")
        text = request.get("text")
        if not isinstance(text, str) or not text.strip():
            raise ValueError("advance requires the conversation's implementation request")
        # Each invocation is a separate user request. The normal notice drain
        # submits outside command.run and acknowledges only accepted delivery.
        mod_transport.publish(root, f"command:{request['action']}:{uuid.uuid4().hex}", None, text)
        return {"ok": True, "queued": True}
    if operation == "snapshot":
        if os.environ.get("OMC_EXECUTION_MODE") == "build":
            builds = build_worker.summaries(root)
            for job in builds:
                if job["phase"] in {"ready", "interrupted", "launch_failed"}:
                    instruction = ("Read this job's actual patch with build diff. Integrate useful source now; "
                                   "when a concrete part of the user's objective remains unfinished, call build push "
                                   "with that target and the remaining job allowance. Use challenge only for a "
                                   "consequential competing mechanism. Continue your own implementation alongside it. "
                                   "Do not turn completion into another planning or review assignment. "
                                   "If the source fulfills the objective, deliver it and finish.\n")
                    mod_transport.publish(root, f"build:{job['id']}:{job['attempt']}:{job['phase']}", job["id"],
                                          instruction + "Build evidence: " + json.dumps(job, ensure_ascii=False))
                elif job.get("attention"):
                    mod_transport.publish(root, f"build:{job['id']}:{job['attempt']}:no-source", job["id"],
                        "Source observation: this worker has provider activity but no observed implementation advance. "
                        "Inspect its evidence. Identify a concrete missing fact if reasoning still earns its time; "
                        "otherwise stop this job, then push it with one consequential implementation target. "
                        "Do not start a second writer in its worktree. No automatic cancellation occurred.\n"
                        + json.dumps(job, ensure_ascii=False))
            return {"ok": True, "mission": mission_at(root), "rows": [], "hills": [],
                    "builds": builds, "notices": mod_transport.pending(root)}
        return {"ok": True, "mission": mission_at(root),
                "rows": conductor.work_rows(conductor.open_journal()), "notices": mod_transport.pending(root),
                "hills": koth.summaries(root)}
    if operation == "build":
        payload = dict(request["request"])
        if request["operation"] in {"start", "push", "challenge"}:
            mission = mission_at(root)
            if mission:
                payload["brief"] = payload.get("brief", "") + "\nUser mission:\n" + json.dumps(mission)
        return {"ok": True, "data": build_worker.control(request["operation"], payload, root)}
    if os.environ.get("OMC_EXECUTION_MODE") == "build":
        raise ValueError("This is a direct build session. Use build start/push/challenge/diff/integrate/status/stop; acceptance and scoring workflows are not enabled.")
    if operation == "hill":
        return {"ok": True, "data": koth.control(request["operation"], request["request"], root)}
    if operation == "help":
        return {"ok": True, "data": Path(__file__).with_name("STEP_PROTOCOL.md").read_text()}
    if operation not in {"add", "status", "decide", "amend", "cancel"}:
        raise ValueError("unknown OMC mod operation")
    request = dict(request)
    if operation == "add":
        mission = mission_at(root)
        if mission:
            request["brief"] = (request.get("brief", "") + "\n\nUser mission and evidence (context, not additional authority):\n"
                                + json.dumps(mission, ensure_ascii=False))
        result = conductor.work_add(conductor.open_journal(), request)
        return {"ok": True, "data": result}
    if operation == "amend":
        return {"ok": True, "data": conductor.work_amend(conductor.open_journal(), request)}
    output = io.StringIO()
    with redirect_stdout(output):
        conductor.work_main([operation, "--input", json.dumps(request), "--json"])
    return json.loads(output.getvalue())


def main() -> int:
    try:
        if os.environ.get("OMC_PAIR_ACTIVE") != "1" or not os.environ.get("OMC_MOD_SESSION"):
            raise ValueError("Start this mod through omc; no managed session is bound")
        if os.environ.get("OMC_TEAM_WORKER"):
            raise ValueError("The OMC mod bridge belongs to the lead")
        request = json.load(sys.stdin)
        if not isinstance(request, dict):
            raise ValueError("request must be an object")
        result = execute(sys.argv[1], request, Path(os.environ["OMC_MOD_SESSION"]))
    except Exception as error:
        result = {"ok": False, "error": str(error)}
    print(json.dumps(result))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
