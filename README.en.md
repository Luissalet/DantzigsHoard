# Dantzig's Hoard

*Versión en español: [README.md](README.md).*

Local workshop planner and constraint-based catalog configurator.

![Dantzig's Hoard](app-icon.png)

## Overview

Dantzig's Hoard uses the in-process CP-SAT solver from OR-Tools. Its two modules share a SQLite store and are available through HTTP and MCP. The **planner** schedules jobs on alternative resources. The **configurator** selects catalog components subject to compatibility rules.

The planner checks every returned schedule independently of the solver. A saved plan changes in place and keeps its earlier versions; each run stores the problem it solved and never changes. The planner and configurator calculate results without a language model.

## Features

**Will I make it?**

- `dantzig_fit_tasks` (in the app, See if a list of tasks fits, on the planner) takes tasks with a length and a date, as JSON or written by hand (`- Script (2 h) by Friday`), and the hours there are each day. It spreads long work over several days, orders it and answers in one sentence: whether everything fits and when it ends, or what is late, by how much and how many hours are missing. The plan is saved with its dates and exports as an ICS calendar.
- In any app of the family, the question appears next to a thing that has tasks or deadlines.

**Planner** (`/`)

- A run shows the order drawn by resource, with readable lengths (10 h 35 min) or dates when the plan has opening hours. Pointing at a job keeps lit what it waits for and what waits for it. Hours when everything is closed take no room.
- Save changes to this plan writes over the open plan and keeps the earlier version, which can be restored under Earlier versions. Save problem creates another.
- An agent can propose changes to a plan: each length, date or job shows in its cell and is kept or discarded on its own.

- Open a saved run and select **Use as baseline**. Open a second run and select **Compare with baseline**. **Jobs finishing later** links both positions and shows closures, direct changes and waits for predecessors or a shared resource. The analysis applies to the recorded sequence and flags unexplained waits. Timing comparisons require verified feasible plans with matching units.
- Assigns each job to exactly one compatible resource, without interruption, using integer times. Supports precedence, release times, due dates with weighted tardiness, hard deadlines, and minimum gaps between successive jobs from different families on the same resource.
- Resource calendars use half-open downtime intervals for closures and maintenance. The solver merges overlapping and adjacent intervals while the saved problem retains the original windows.
- Optimizes weighted tardiness and makespan lexicographically in either order. The second stage fixes the first objective only after proving its optimum. Both stages share the search budget.
- Reports `optimal`, `feasible` (a verified schedule without proof of optimality), `infeasible` (no plan meets the constraints and horizon), or `unknown` (the search was inconclusive). When there is a schedule, `objective_bounds.primary` and `objective_bounds.secondary` report the available bounds. The secondary bound can be null.
- Rejects precedence cycles with a specific message. With no explicit horizon, the solver derives one from release times, downtime, job durations, and family-change gaps.
- Provides a form-based editor, a timeline and equivalent table, downtime markers and a text calendar summary, objective comparison, a saved history of problems and runs, and a browser draft that survives reloads.
- Imports a problem or the problem from a single run. Exports the current problem, a single run, or compared runs as JSON. `POST /api/exports` saves the document and returns a download link.

**Configurator** (`/configurator`)

- Options shows every option of every position with its price, which still fit and which do not. Press one to choose it.

- In the configurator, search the positions by name or select Pending only. Changing the filters preserves existing selections.
- In a saved configuration, Compare materials shows the options, quantities and costs that differ from another configuration. It shows both totals and the difference when the currencies match.
- Catalogs have required and optional slots, with prices, quantities, stock, and option attributes. Rules include `requires`, `excludes`, `compare` (attribute-to-attribute or attribute-to-constant comparisons, with a factor and offset), and `sum`. `stock_policy` defaults to `strict` and can be set to `ignore`.
- Set the number of units per batch directly in the configurator or use `batch_size` in the catalog JSON editor. The default is 1. Stock checks and the bill of materials use the quantities required for the whole batch. Select the “Delta · 3 × X1” example to see how batch size affects the available options.
- `propagate` shows which choices remain possible given the selections in other slots, which choices are forced, and whether the current selections fit. It returns `ok` or `inconclusive` and keeps options it could not rule out within the search budget.
- `complete` fills unset slots while retaining selections. It defaults to minimizing price and accepts lexicographic objectives over `price`, `count`, or numeric attributes (`min` or `max`). Its bill of materials reports exact prices as integers, decimals, or `"p/q"` fractions.
- `repair` minimizes the number of changed selections, then applies the requested objectives. It reports the changes and any original conflicts it finds.
- `explain` looks for minimal sets of incompatible selections and the rules or stock constraints behind them. An `infeasible` response includes up to six conflicts and the `minimal` and `exhaustive` flags, which indicate whether minimality was established and whether the search was exhaustive. A `feasible` or `inconclusive` response includes an empty `conflicts` list.
- `verify` checks `complete` and `repair` against independent exhaustive enumeration, with a limit of 250,000 combinations, and checks that `complete` keeps the fixed selections.
- When the selections or the catalog change, the interface discards responses from earlier calculations so the current selection is kept.
- `complete` and `repair` return `optimal`, `feasible`, `infeasible`, or `inconclusive`. A later stage that runs out of time preserves the best configuration found so far as `feasible`. `seconds` sets the search budget (10 by default). `verify` applies it separately to its completion and repair searches, and enumeration runs separately.
- The interface opens example (`drive-kit`) and saved catalogs, edits catalog JSON, saves new catalogs, and records completion and repair runs. The planner and configurator are available in Spanish and English.

## Running locally

Requires Python 3.11 or later.

Windows:

```powershell
git clone https://github.com/Luissalet/DantzigsHoard.git
cd DantzigsHoard
python -m venv .venv
.venv\Scripts\python -m pip install -e .
.venv\Scripts\python -m dantzig   # http://127.0.0.1:5241
```

Linux and macOS:

```sh
git clone https://github.com/Luissalet/DantzigsHoard.git
cd DantzigsHoard
python3 -m venv .venv
.venv/bin/python -m pip install -e .
.venv/bin/python -m dantzig   # http://127.0.0.1:5241
```

`--port` changes the listening port. `DANTZIG_DATA` changes the folder for the SQLite store and the copilot's data-space ID. In a checkout, the default is `data/` beside the project files, ignored by Git.

Planner API. `GET /api/health`, `GET /api/example`, `POST /api/validate`, `POST /api/problems`, `POST /api/solve` (body `{"problem": ..., "seconds": 10}`), `GET /api/records`, `GET /api/records/{key}`, `POST /api/exports`, and `GET /api/exports/{key}`. An export takes `document` and an optional `kind` (`problem` or `results`).

Configurator API (under `/api/configurator`). `GET /examples` and `GET /examples/{key}` read bundled examples. `GET /catalogs`, `POST /catalogs`, and `GET /catalogs/{key}` list, save, and retrieve catalogs. `POST /{operation}` accepts `propagate`, `complete`, `repair`, `explain`, or `verify`. Pass an inline `catalog` or a saved or example `catalog_id`, and use a `selections` map from slot ID to option ID or `null` for an explicitly empty optional slot. `save: true` records the run and returns `record_id`.

Interactive API documentation is at `/docs` and the schema is at `/openapi.json`.

## Planner semantics

- `durations` maps each compatible resource to a positive duration.
- `release` is the earliest start. `after` lists jobs that must finish first.
- `due` is a preferred finish time. Positive lateness is multiplied by `weight`. `deadline` is a hard limit.
- `family_change` measures elapsed time between jobs and can run through downtime. With `setup_occupies: true` the change is a setup that occupies the resource within its hours and, with `setup_needs: {"Ana": 1}`, whoever does it.
- `setups: [{"resource": "Lathe", "before": "white", "after": "black", "duration": 5}]` gives the time of each change. An omitted field stands for any and the most specific rule wins. `initial_family` says what each resource already holds.
- `shared: [{"id": "Operators", "kind": "operator", "capacity": 2}]` declares people or tools that several jobs use at once, and `needs: {"Operators": 1}` what each job takes. `unavailability` can leave less capacity for a period (`capacity`).
- `calendar: {"start": "2027-01-04T08:00:00", "weekly": {"*": [{"days": [0, 1, 2, 3, 4], "start": "08:00", "end": "14:00"}]}, "holidays": ["2027-01-06"]}` sets the weekly hours (0 is Monday) of every resource and person, or of one by its name. A shift that ends before it starts crosses midnight.
- These fields are written in the problem's JSON, through the API or MCP. The editor keeps them, and the result shows the setups and how busy each group is.
- In a resource calendar, select Add recurring closure and enter the start, end, interval and total occurrences, including the first. The JSON field is `recurring_unavailability: {"Lathe": [{"start": 10, "end": 20, "every": 24, "repetitions": 5}]}`. Closures within the scheduled time appear in the timeline and reduce available capacity.
- If a run with hard deadlines is infeasible, Calculate with flexible deadlines uses those deadlines as due times and prioritizes deliveries. The variant shows which jobs exceed their original deadlines and links to the original run.
- On a saved problem or run, Save plan in Atlas registers its full scheduling conditions as JSON. Choose JSON plan in the Atlas picker to reopen the jobs, resources and calendars in an editable draft with links to the source file and earlier sources.
- Orders waiting for materials shows the jobs with their own shortages and jobs waiting on a predecessor with shortages. Open a job directly in the editor, even before setting all durations.
- In the Materials column, choose the lot parts for each job individually or select or clear all at once. A job that needs multiple outstanding parts waits for the last arrival. Schedule with available materials only compares full supply with a variant that defers orders held by their own shortages or those of their predecessors. With a material list, Compare material availability contrasts full supply with a partial reservation. Only show shortages narrows the list to outstanding parts and keeps the inputs for the other parts. Enter the default arrival in plan units and override it for parts arriving at other times. With a local workshop start, the comparison shows calendar finish dates. Final orders with no due time use the end of the requested day as their target. Reopening the comparison restores the quantities, arrival times and baseline draft. Both runs use the workshop calendar. Extra closures in the variant let you simulate downtime without editing that calendar. The saved comparison records the simulated closures and shows the change in completion and lateness. The result groups shortages by job, shows the baseline and variant time slots, and links to both schedule rows and the source parts. Adjust quantity takes you to the availability input in the scenario. Open material in lot takes you to that part in the original lot. Each lot row can copy its direct address. Download the comparison as CSV or save it in the lot's Atlas project. A dated variant can also be downloaded as an ICS calendar or saved directly in the same project.
- Use Duplicate jobs to copy a selected batch into the draft. An optional offset shifts availability, due times, hard deadlines and fixed starts. Dependencies between the selected jobs follow the copies, and dependencies on other jobs are kept.
- Find jobs by ID in the schedule and combine the search with resource and lateness filters. Select a resource or the late-job count in the summary to jump to the matching rows. Copy a job's family address from a saved run to open the exact row. Select a timeline bar to jump to the exact job row. If a filter hides the row, the planner adjusts it.
- With `unavailability: {"Lathe": [{"start": 10, "end": 20}]}`, a job can finish at 10 or start at 20. The solver clips downtime to the planning horizon.
- Import CSV or JSON from the planner. The CSV template uses a row per job and resource pair with `job/resource/duration` columns. Optional columns include due times and predecessors separated by `|`.
- Download a saved schedule or bill of materials as CSV from its result, or save the CSV as a registered file in the Atlas project. Plan preparation opens an editable draft with the components and quantities. Enter the preparation times before solving. Create workshop lot saves the configured batch with its requested date, its parts and its own record. Selecting an Atlas project links the lot from that project and enables inventory reservations and purchase tracking. Open each part at its exact bill of materials row and copy its address from that row. Exporting again preserves any edits in Atlas and puts the original results in a new copy.
- Results show on-time and late deliveries and the load on each resource up to the plan finish. Available capacity excludes closures within that span. Filter the schedule table by resource or show only late jobs.
- Reschedule from a cutoff keeps assignments for jobs that have started and moves pending availability to the cutoff. The original calculation becomes the comparison baseline.
- Use a calculation as a baseline and compare it with another to save changes in assignments, finish times and lateness by job. Reopen saved comparisons from the history.
- Set a job's fixed resource, start time, or both in the editor to keep committed work in place. Select “Pin and edit” on a result row to reuse its assignment in the draft. Imported JSON accepts `fixed_resource` and `fixed_start`.
- Durations and dates must share a unit and a time origin.
- The planner models exclusive resources and indivisible jobs. Shared workers, routes, and inventory are outside its scope. The configurator checks logical compatibility. Physical and strength calculations require a separate check.

## Connecting to Faustus and Hoard Hub

On a lot with a project, Inventory and purchasing finds rooms or containers by name or path, reserves materials and sends outstanding quantities for purchase tracking. Read purchase receipts adds quantities received in Hermes to the reservation and updates the comparison inputs. Each purchase line links to the receipts that contributed its quantities. Check purchase coverage separates available material, expected receipts and quantities still to order. Each part lists its contributing reservations and shipments with direct links and quantities. Track only uncovered quantities sends just the last group to purchase tracking. Reserve remaining materials completes a reservation at another location. Confirmed reservations are added together for comparison and purchase tracking, with a link to each inventory collection. After reopening a lot, check pending deliveries or retry failed ones using the saved request.

Incoming family lots appear as saved plans with their parts, units, requested date, and project. Save lot draft keeps the jobs, resources, and availability assumptions while you prepare the plan. Reopen the original address to resume the draft, even if some durations are still missing. Repeat lot uses the saved operations for another batch with its own quantity, requested date, inventory, and purchases. Open latest comparison jumps to the last saved result for that batch. The result links back to the batch. In Saved documents, Only received lots lists the original records by requested date. Schedule several lots builds a queue on shared resources and compares each finish with its independent run. Add another lot extends the queue. The picker previews the chosen preparation, batch quantity, requested date, missing durations and record link. The saved preparations use a common time zero. The result keeps material shortages, arrivals and links to the source lots. Recalculate from source lots uses the same queue and start time, reads current preparations and confirmed deliveries, and compares each new finish with the reference. Complete inventory reservation finds a location, reserves quantities still unreserved in Home Hoard, and shows the amounts and reservation link. Track outstanding purchases checks coverage, sends the uncovered amounts to Hermes and links to the confirmed tracking record. Simulate a resource closure saves a variant and shows how each lot’s finish changes from the reference run. An optional cutoff preserves the resource and start time of orders already underway. Open latest shared schedule goes back to the saved result from any participating lot. Check confirmed reservations and receipts brings reserved and received quantities into the run and shows the amounts, sources and unread shipments. A workshop start adds local finish times and shows whether each run meets its requested day. Final orders with no due time use the end of that day as their target. The summary searches lot names and combines the search with filters for shortages, late finishes and delays from the reference run. It also opens each lot’s finishing order in the schedule. Each shared assignment opens the exact order in its original lot. Download the dated schedule as an ICS file or save a calendar in each Atlas project with its orders, resources and source links. Save CSV per project registers that project’s assignments with time intervals, available dates and order addresses. Link schedule in source projects saves the result address in the source lots’ Atlas projects and provides links to the confirmed projects.

**Materials and gestures.** Plans, schedules, bills of materials, catalogues and comparisons are things of the family: Space looks at one, Ctrl K does something with what is selected, and they can be dragged to another app. A plan exports as a CSV that can be imported back; a schedule, as CSV, ICS or a drawing. The app takes CSV tables of orders or of tasks (`x-family.materials`).

**Family addresses.** Search in memory queries central memory from the planner and configurator. Results link to their exact records, and Atlas CSVs can be imported from the list. In the Atlas file picker, Add orders to draft preserves existing jobs, resources and calendar. It matches resources by name, distinguishes repeated job IDs and keeps the source links. CSV values are added in draft units, and a message flags any difference in the import unit. Addresses for saved problems, calculations, comparisons, catalogs, configurations and exports open the exact record. Open a saved item to copy its address or browse related items across the family. Related searches use the saved title across all spheres and show the project or sphere of each result. From the record you can check and publish its reference in central memory. Start a draft from an Atlas project, choose a registered CSV from an Atlas project or import it by address, or link a saved record to an existing or newly created project.

Use Saved references to attach a family address to a record, or select Link to record from a search result. The saved reference keeps its locator. You can reopen or remove it from the record.

`faustus-plugin.json` describes on-demand startup through the Hub, a health check, and port selection through `--port`. The shared copilot can read the planner's current draft and displayed results. `GET /api/copilot/info` returns the local metadata and the last known destination; Faustus is looked up when the panel opens or with `?recheck=1`. The copilot exposes `GET /api/copilot/info`, `GET /api/copilot/panel.js`, `GET /api/copilot/launcher.js`, and `POST /api/copilot/proxy`. Set `DANTZIG_FAUSTUS_URL` or the shared `HOARD_FAUSTUS_URL` to configure the Faustus address. `HOARD_FAUSTUS_TOKEN` supplies the relay credential and `HOARD_HUB_URL` sets the Hub address for placement lookup.

The manifest's `x-knowledge` block tells the family's central memory what this app knows: the kinds it writes (`plan`, `run`, `catalog`, `configuration`, `comparison`); it emits no event; and the tables its catalog may read (`records` without their hidden columns). See the Hub's docs/KNOWLEDGE.md.

The MCP stdio entry point is `python -m dantzig.mcp_server`. Discovery of its native tools is independent of the HTTP service and scheduling database. A call goes to the app when it is open and is answered in place when it is closed; either way it is in the history of the app, can be undone, and an agent that only proposes leaves a proposal. While the web app runs, the same tools are on the family's shared route, `GET /api/agent/tools` and `POST /api/agent/call` (bearer token in `data/mcp-token`), so the Hub's proxy (`hub_call_app`, `hub_app_tools`, resumable errands with `family_delivery_get`) reaches them (`dantzig/agent_bridge.py`).

| Group | Tools |
| --- | --- |
| Planning, read-only hints for Plan mode | `dantzig_example`, `dantzig_validate` |
| Plans and tasks | `dantzig_fit_tasks`, `dantzig_plan_from_table`, `dantzig_edit_plan`, `dantzig_solve_plan`, `dantzig_plan_revisions`, `dantzig_restore_plan` |
| Planning, calculation and records | `dantzig_solve`, `dantzig_save_problem`, `dantzig_export`, `dantzig_records`, `dantzig_record` |
| Configuration, catalogs | `dantzig_config_examples`, `dantzig_config_example`, `dantzig_config_save_catalog`, `dantzig_config_catalogs` |
| Configuration, calculation | `dantzig_config_propagate`, `dantzig_config_complete`, `dantzig_config_repair`, `dantzig_config_explain`, `dantzig_config_verify` |

The manifest requests `constraint-scheduling`, `spec-driven-development`, and `verification-loop` from the family skill library. Manage them in the Hub's Skills tab. When the local shelf is populated, MCP includes the available skills in its instructions, offers `skill-<slug>` prompts, and adds `skills_list`, `skill_read`, `skills_library`, and `skills_assign`. `DANTZIG_DATA_DIR` selects the folder containing the skill shelf, which defaults to `data/` beside the manifest. Set `HOARD_SKILLS=0` to disable this MCP integration.

The planner displays the result first when opening a saved calculation and filters the history by name. Edit one job at a time to see its fields in a responsive card. On narrow screens, the job column stays visible while scrolling the editor table.

## Project structure

| Path | Contents |
| --- | --- |
| `dantzig/solver.py`, `dantzig/models.py`, `dantzig/service.py` | Planner model, schemas, and service |
| `dantzig/app.py`, `dantzig/static/` | HTTP app and planner interface |
| `dantzig/fit.py` | Loose tasks into a dated plan, and the answer in one sentence |
| `dantzig/family_materials.py`, `plan_proposals.py` | Things and materials for the family; changes proposed to a plan |
| `dantzig/configurator/` | Configurator catalog, rules, solver, verification, API, MCP tools, and interface |
| `dantzig/mcp_server.py` | MCP server |
| `dantzig/hoard_link/` | Shared Hoard family code |
| `tests/` | Planner, calendar, configurator, HTTP, and MCP tests |
| `data/` | Local SQLite store for problems, runs, catalogs, and exports |

Run `python -m pip install pytest` in the project environment, then `python -m pytest -q`. The project already installs `httpx`.

## Credits

[OR-Tools](https://developers.google.com/optimization/scheduling/job_shop) (Apache 2.0, Google) runs in-process. The bundled examples use synthetic data.
