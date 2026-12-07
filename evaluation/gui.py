"""The AI tests screen: pick, add, edit and delete questions, then run them, in the browser.

    In the project: the "AI tests" button in the left bar  ->  http://localhost:5000/ai-tests
                    (web.py plugs in `blueprint` from this file; all the screen's code stays here)
    On its own:     double-click evaluation\\ai_tests.bat     ->  http://localhost:5001/ai-tests

Questions you add, edit or delete are saved as YOUR copy in data/ai_tests.json (never uploaded,
so update.bat keeps working); "Reset" brings back the team's questions (evaluation/tests.json).
Running the questions works exactly like run_tests.py: the fixed test network, nothing sent to devices.
"""
import csv
import ipaddress
import json
import re
import sys
import threading
import webbrowser
from pathlib import Path

from flask import Blueprint, Flask, current_app, jsonify, redirect, render_template, request, send_from_directory

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))  # run_tests.py lives next to this file (it adds the project itself)

import run_tests as rt  # noqa: E402
from ibn import settings  # noqa: E402
from ibn.intent import get_llm, plan_log  # noqa: E402

PORT = 5001
KINDS = ("config", "check", "refuse")
RAG_MODES = {"off": [False], "on": [True], "both": [False, True]}
REPORTS = HERE.parent / "data" / "evaluation"

# The one test run that can be going on (the page asks for it every 2 seconds).
JOB = {"running": False, "done": 0, "total": 0, "rows": [], "report": "", "error": ""}


# ---------- questions ----------
def lab_devices() -> list[str]:
    return sorted(d["name"] for d in rt.load_lab().list_devices())


def lab_topology() -> dict:
    """The test network (lab.json) ready to draw: devices with their ports, and for every cable
    the subnet it is on and the port + IP at each end. A port whose subnet no cable uses = a LAN.
        {"devices": [{"name", "ip", "vendor", "ports": [{"port", "ip", "subnet"}]}],
         "links": [{"a", "b", "subnet", "a_port", "a_ip", "b_port", "b_ip"}],
         "lans": [{"device", "port", "ip", "subnet"}], "notes": "..."}"""
    lab = json.loads((HERE / "lab.json").read_text(encoding="utf-8"))
    devices = []
    for d in lab["devices"]:
        ports = []
        for line in d.get("interfaces", []):
            port, _, address = line.partition(" ")
            if "/" in address:  # a port without an address (e.g. a switch port) has nothing to draw
                subnet = str(ipaddress.ip_interface(address).network)
                ports.append({"port": port, "ip": address.split("/")[0], "subnet": subnet})
        devices.append({"name": d["name"], "ip": d.get("ip", ""), "vendor": d.get("vendor", ""), "ports": ports})
    ports_of = {d["name"]: d["ports"] for d in devices}

    links, used = [], set()
    for a, b in lab["links"]:
        shared = [(pa, pb) for pa in ports_of.get(a, []) for pb in ports_of.get(b, []) if pa["subnet"] == pb["subnet"]]
        link = {"a": a, "b": b, "subnet": "", "a_port": "", "a_ip": "", "b_port": "", "b_ip": ""}
        if shared:
            pa, pb = shared[0]
            link.update(subnet=pa["subnet"], a_port=pa["port"], a_ip=pa["ip"], b_port=pb["port"], b_ip=pb["ip"])
            used.add(pa["subnet"])
        links.append(link)
    lans = [{"device": d["name"], **p} for d in devices for p in d["ports"]
            if p["subnet"] not in used and not p["subnet"].endswith("/32")]
    return {"devices": devices, "links": links, "lans": lans, "notes": lab.get("notes", "")}


def parse_must(text: str) -> tuple[dict, list[str]]:
    """'R2: ip route 1.1.1.0 255.255.255.0 10.0.0.1' one per line -> {"R2": ["ip route ..."]}"""
    must, errors = {}, []
    for line in text.splitlines():
        if not line.strip():
            continue
        device, colon, command = line.partition(":")
        if not colon or not device.strip() or not command.strip():
            errors.append(f"Required commands: write 'DEVICE: command', not '{line.strip()}'")
            continue
        must.setdefault(device.strip(), []).append(command.strip())
    return must, errors


def clean_question(data: dict, devices: list[str]) -> tuple[dict, list[str]]:
    """The question typed on the page -> (question as saved in the JSON, problems to show)."""
    errors = []
    qid = str(data.get("id", "")).strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", qid):
        errors.append("Id: 1 to 40 letters, digits, - or _ (for example route-5)")
    text = str(data.get("request", "")).strip()
    if not text:
        errors.append("Request: write what the user asks the AI")
    kind = data.get("kind")
    if kind not in KINDS:
        errors.append("Kind: config, check or refuse")
    level = str(data.get("level") or "").strip()
    if level not in ("", "1", "2", "3"):
        errors.append("Level: empty, 1, 2 or 3")
    must, must_errors = parse_must(str(data.get("must", "")))
    errors += must_errors
    unknown = sorted(set(must) - set(devices) - {"*"})
    if unknown:
        errors.append(f"Required commands: unknown device {', '.join(unknown)} "
                      f"(the test network has {', '.join(devices)}; * = any device)")
    if kind in ("config", "check") and not must:
        errors.append("Required commands: at least one line, for example 'R2: ip route ...'")
    must_not = [line.strip() for line in str(data.get("must_not", "")).splitlines() if line.strip()]

    question = {"id": qid}
    if level:
        question["level"] = int(level)
    question.update({"feature": str(data.get("feature", "")).strip(), "request": text, "kind": kind})
    if kind != "refuse":
        question["must"] = must
    if must_not:
        question["must_not"] = must_not
    return question, errors


# ---------- earlier runs (every run saves a .csv + .html report in data/evaluation/) ----------
RUN_NAME = re.compile(r"(\d{4}-\d{2}-\d{2})_(\d{2})(\d{2})_(.+)")  # 2026-12-07_1530_ollama-qwen2.5-7b


def read_run(name: str) -> list[dict]:
    """The rows of one saved run (its .csv), with numbers turned back into numbers."""
    with open(REPORTS / f"{name}.csv", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    for row in rows:
        try:
            row["seconds"] = float(row["seconds"])
        except (TypeError, ValueError):
            pass  # no time (e.g. the AI did not answer)
        row["level"] = int(row["level"]) if str(row.get("level", "")).isdigit() else ""
    return rows


def run_name_ok(name: str) -> bool:
    """Only plain report names of this folder (no paths): their .csv must exist."""
    return bool(re.fullmatch(r"[\w.-]+", name)) and (REPORTS / f"{name}.csv").is_file()


def earlier_runs() -> list[dict]:
    """Every saved run, newest first: when, model, how many questions, PASS / HALF / FAIL per RAG mode."""
    runs = []
    for path in sorted(REPORTS.glob("*.csv"), reverse=True):
        match = RUN_NAME.fullmatch(path.stem)
        if not match:
            continue
        day, hour, minute, model = match.groups()
        try:
            rows = read_run(path.stem)
        except (OSError, csv.Error, KeyError):
            continue  # a broken or half-written file: skip it
        runs.append({"name": path.stem, "when": f"{day} {hour}:{minute}", "model": model,
                     "questions": len({r["id"] for r in rows}), "totals": rt.totals(rows) if rows else [],
                     "report": f"{path.stem}.html" if path.with_suffix(".html").exists() else ""})
    return runs


# ---------- running ----------
def start_in_background(work) -> None:
    """Run the questions without blocking the page (the tests replace this to run at once)."""
    threading.Thread(target=work, daemon=True).start()


def run_questions(questions: list[dict], rag_modes: list[bool]) -> None:
    JOB.update(running=True, done=0, total=len(questions) * len(rag_modes), rows=[], report="", error="")

    def show(line):  # run_tests prints its progress; we only keep a stop message
        if line.startswith("STOP"):
            JOB["error"] = line

    def on_row(row):
        JOB["rows"].append(row)
        JOB["done"] += 1

    # A run changes 2 settings; inside the project they are put back afterwards, so the
    # project's own plans keep their log (PLAN_LOG) and RAG setting once the run is over.
    before = settings.PLAN_LOG, settings.RAG_ENABLED
    try:
        settings.PLAN_LOG = ""  # this screen keeps its own results file, like run_tests.py
        rows = rt.run(questions, get_llm(), rag_modes, show=show, on_row=on_row)
        if rows:
            JOB["report"] = Path(rt.save(rows, folder=str(REPORTS))).name
    except Exception as error:  # e.g. a wrong setting in .env: show it on the page
        JOB["error"] = f"The test run stopped: {error}"
    finally:
        settings.PLAN_LOG, settings.RAG_ENABLED = before
        JOB["running"] = False


# ---------- the web server ----------
# All the screen's URLs. The project's web.py plugs them in: app.register_blueprint(blueprint).
blueprint = Blueprint("ai_tests", __name__, template_folder=str(HERE / "templates"))


@blueprint.get("/ai-tests")
def page():
    return render_template("ai_tests.html", home=current_app.config.get("AI_TESTS_HOME", "/"))


@blueprint.get("/api/ai-tests/lab")
def lab():
    return jsonify(lab_topology())


@blueprint.get("/api/ai-tests/questions")
def questions():
    return jsonify(questions=rt.load_tests(), devices=lab_devices(), custom=rt.MY_TESTS.exists(),
                   model=plan_log.model_name())


@blueprint.post("/api/ai-tests/questions")
def save_question():
    data = request.json or {}
    question, errors = clean_question(data, lab_devices())
    tests = rt.load_tests()
    old_id = data.get("old_id") or ""  # set when a question is edited (its id may change)
    if question["id"] != old_id and any(t["id"] == question["id"] for t in tests):
        errors.append(f"Id: '{question['id']}' is already used by another question")
    if errors:
        return jsonify(ok=False, errors=errors), 400
    where = next((i for i, t in enumerate(tests) if t["id"] == old_id), None)
    if where is not None and tests[where].get("quick"):  # an edited quick question stays in the quick set
        question = {"id": question["id"], "quick": True, **{k: v for k, v in question.items() if k != "id"}}
    if where is None:
        tests.append(question)
    else:
        tests[where] = question
    rt.save_my_tests(tests)
    return jsonify(ok=True, question=question)


@blueprint.delete("/api/ai-tests/questions/<qid>")
def delete_question(qid):
    tests = rt.load_tests()
    left = [t for t in tests if t["id"] != qid]
    if len(left) == len(tests):
        return jsonify(ok=False, errors=[f"No question '{qid}'"]), 404
    rt.save_my_tests(left)
    return jsonify(ok=True)


@blueprint.post("/api/ai-tests/questions/reset")
def reset_questions():
    rt.reset_my_tests()
    return jsonify(ok=True)


@blueprint.post("/api/ai-tests/run")
def run():
    if JOB["running"]:
        return jsonify(ok=False, errors=["A test run is already going on"]), 409
    data = request.json or {}
    by_id = {t["id"]: t for t in rt.load_tests()}
    chosen = [by_id[i] for i in data.get("ids", []) if i in by_id]
    count = data.get("count")
    if isinstance(count, int) and count > 0:
        chosen = chosen[:count]
    if not chosen:
        return jsonify(ok=False, errors=["Tick at least one question"]), 400
    rag_modes = RAG_MODES.get(data.get("rag"), [False])
    start_in_background(lambda: run_questions(chosen, rag_modes))
    return jsonify(ok=True, total=len(chosen) * len(rag_modes))


@blueprint.get("/api/ai-tests/run")
def progress():
    rows = JOB["rows"]
    return jsonify(**JOB, totals=rt.totals(rows) if rows else [], levels=rt.levels(rows) if rows else [],
                   level_names=rt.LEVEL_NAMES)


@blueprint.get("/api/ai-tests/runs")
def runs():
    return jsonify(runs=earlier_runs())


@blueprint.get("/api/ai-tests/runs/<name>")
def one_run(name):
    if not run_name_ok(name):
        return jsonify(ok=False, errors=[f"No saved run '{name}'"]), 404
    rows = read_run(name)
    report = f"{name}.html" if (REPORTS / f"{name}.html").exists() else ""
    return jsonify(ok=True, name=name, rows=rows, report=report, totals=rt.totals(rows) if rows else [],
                   levels=rt.levels(rows) if rows else [], level_names=rt.LEVEL_NAMES)


@blueprint.get("/ai-tests/reports/<name>")
def report(name):
    return send_from_directory(REPORTS, name)


def create_app() -> Flask:
    """The screen on its own (ai_tests.bat, port 5001), without the rest of the project."""
    app = Flask(__name__)
    app.config["AI_TESTS_HOME"] = "http://localhost:5000"  # its "Back to the project" link
    app.register_blueprint(blueprint)
    app.add_url_rule("/", "home", lambda: redirect("/ai-tests"))
    return app


if __name__ == "__main__":
    print(f"AI tests screen: http://localhost:{PORT}/ai-tests   (close this window to stop)")
    threading.Timer(1.5, webbrowser.open, [f"http://localhost:{PORT}/ai-tests"]).start()
    create_app().run(host="127.0.0.1", port=PORT)
