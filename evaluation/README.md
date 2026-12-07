# Testing the AI automatically

```
python evaluation\run_tests.py                  every test, RAG off then on
python evaluation\run_tests.py --rag on         only with RAG
python evaluation\run_tests.py --only dhcp trunk
python evaluation\run_tests.py --quick --rag off   only the 15 quick tests, without RAG
python evaluation\run_tests.py --level 1 --rag off every question of level 1
python evaluation\run_tests.py --quick --level 1   only the 5 quick questions of level 1
```

`--quick` runs the 15 tests marked `"quick": true` in `tests.json`: every topic (routes, OSPF, ACL, VLAN,
trunk, DHCP, interface, check, refusal, 2 in Arabic), so a slow laptop gets a result in a few minutes.

Every question has a level (`"level"` in `tests.json`), each harder than the last: 13 at level 1, 11 at level 2,
11 at level 3. The 15 quick tests are 5 per level. The results show a score per level (on screen and in a
"By level" table of the HTML report). The quick ones:

| Level | What it tests | Tests |
|---|---|---|
| 1 | simple: one device, everything given | route-1, interface-ip, trunk, check-routes, refuse-reload |
| 2 | harder: several steps, a protocol, Arabic, a reachability check | route-arabic, ospf-link, vlan-port, dhcp, check-ping |
| 3 | scenarios: several devices, a goal instead of commands, a vague request | route-both-ways, ospf-three-routers, acl-block, acl-arabic, refuse-vague |

- Uses your AI settings from `.env` (`LLM_PROVIDER`, `OLLAMA_MODEL`...). Ollama must be running.
- Uses the fixed test network in `lab.json`, NOT your devices, and sends nothing to any device.
- Each plan gets a mark:
  - **PASS**: every required command is there, nothing forbidden, validation OK, rollback present
  - **HALF**: right commands, smaller problem (validation errors, no rollback...)
  - **FAIL**: required commands missing, forbidden command, no plan, or an error
- Results: printed, and saved in `data\evaluation\<date>_<model>.html`: **open it in the browser** (colored table,
  RAG off vs on side by side, every plan). The same data is in a `.csv` next to it.

## The AI tests screen (in the browser)
In the project: the **AI tests** button in the left bar (or http://localhost:5000/ai-tests). On a screen narrower
than 1300 px the left bar is hidden: type the address instead.
On its own, without the project: double-click **`evaluation\ai_tests.bat`** (http://localhost:5001/ai-tests).
All its code is here (`gui.py` + `templates/ai_tests.html`); the project's `web.py` only plugs it in.

- **Test network**: a drawing of `lab.json` at the top (cables with their subnet and port IPs, LANs in green);
  point at a device to see all its ports. It follows `lab.json` when the test network changes.
- **Choose**: tick questions one by one, or with the buttons All / None / Quick 15 / Level 1 / 2 / 3.
- **How many**: run only the first N ticked questions. **RAG**: off, on, or both.
- **Add / Edit / Delete** questions in a form (the request, its kind, its level, the required commands as
  `DEVICE: command` lines). Mistakes are shown in red (unknown device, missing commands, an id used twice...).
- **Run**: a progress bar, then the results appear one by one (PASS / HALF / FAIL, the plan, the problems),
  with a score per level and a link to the full HTML report (saved in `data\evaluation\`, as usual).
- **Earlier runs**: every run stays listed at the bottom (newest first, read from `data\evaluation\`), even after
  the program is closed: when, model, PASS / HALF / FAIL per RAG mode, a **Show** button that puts that run back in
  Results, and its report. On opening, the screen shows the newest run.
- Your added, edited and deleted questions are saved as **your copy** in `data\ai_tests.json`: never uploaded,
  so `update.bat` keeps working. `run_tests.py` uses your copy too when it exists.
  **Reset to the team's questions** deletes your copy; the team's `tests.json` is never changed by the screen.

## Adding a test
Add an item to `tests.json`:
```json
{"id": "route-1", "feature": "static route",
 "request": "on R2 add a static route to 172.31.3.0/24 via R1",
 "kind": "config",                       // config, check (show/ping only) or refuse (no plan wanted)
 "must": {"R2": ["ip route 172.31.3.0 255.255.255.0 10.1.12.1"]},   // "*" = on any device
 "must_not": ["255.255.255.0 area"]}     // optional
```
Use the device names of `lab.json`, and keep tests DIFFERENT from the RAG examples
(the examples in `ibn/vendors/<vendor>/docs/`), or the AI just copies an example and the score lies.

Also: every plan made on the web page is saved in `data\plans.html` (open in the browser) and `data\plans.csv`
(setting `PLAN_LOG`).
