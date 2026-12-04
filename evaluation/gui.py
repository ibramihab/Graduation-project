"""The AI tests screen: pick, add, edit and delete questions, then run them, in the browser.

    In the project: the "AI tests" button in the left bar  ->  http://localhost:5000/ai-tests
                    (web.py plugs in `blueprint` from this file; all the screen's code stays here)
    On its own:     double-click evaluation\\ai_tests.bat     ->  http://localhost:5001/ai-tests

Questions you add, edit or delete are saved as YOUR copy in data/ai_tests.json (never uploaded,
so update.bat keeps working); "Reset" brings back the team's questions (evaluation/tests.json).
Running the questions works exactly like run_tests.py: the fixed test network, nothing sent to devices.
"""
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
        question.update({"quick": True, "level": int(level)})  # a level = one of the quick tests
    question.update({"feature": str(data.get("feature", "")).strip(), "request": text, "kind": kind})
    if kind != "refuse":
        question["must"] = must
    if must_not:
        question["must_not"] = must_not
    return question, errors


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
