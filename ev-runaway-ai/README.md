# EV Battery Thermal Runaway Early-Warning Monitor: AI backend

```
ev-runaway-ai/
  backend/        Python AI backend
  frontend/       3D dashboard (Vite + React Three Fiber); talks to the backend on http://127.0.0.1:8000
  start_live.bat  backend on the real ESP32 (COM5) + dashboard + browser
  start_demo.bat  backend simulator (no hardware) + dashboard + browser
  start_live.sh   macOS: same as start_live.bat (port = first /dev/cu.usbserial* or /dev/cu.SLAB*)
  start_demo.sh   macOS: same as start_demo.bat
```

## 0. Quick start (one command)

| What | How |
|---|---|
| **Live, with the ESP32** | Plug in the ESP32, **close the Arduino IDE Serial Monitor**, double-click `start_live.bat` |
| ESP32 on another COM port | open a terminal in `ev-runaway-ai` and run `start_live.bat COM7` (or change `SERIAL_PORT` in `backend/config.py`) |
| **Demo, no hardware** | double-click `start_demo.bat`; the Normal / Warming / Hot module / Critical fault pills switch the simulated fault |

**macOS:** `./start_live.sh` (or `./start_live.sh /dev/cu.usbserial-0001`) and `./start_demo.sh`; both run in one Terminal window, Ctrl+C stops everything. Setup: see section 4.

Two windows open (backend, dashboard) and the browser opens http://127.0.0.1:5173/. Close the two windows to stop.
The first report of a session takes about 1 minute while the language model warms up; after that a new report takes about 5 s and a remembered one about 30 ms.

**"Access is denied" / "could not open port 'COM5'" / dashboard shows "Disconnected":**
only one program can open a COM port at a time. Close the Arduino IDE **Serial Monitor** (or Serial Plotter, PuTTY, etc.).
The backend retries every 2 s, so it connects by itself as soon as the port is free. You don't need to restart it.
The same applies when you unplug the USB cable: the dashboard shows "Disconnected" and reconnects when you plug it back in.

**Windows gave the ESP32 a different COM number:** open *Device Manager → Ports (COM & LPT)* and look for
"Silicon Labs CP210x USB to UART Bridge (COMx)", or run `.venv\Scripts\python.exe -m serial.tools.list_ports -v`.
Then start with `start_live.bat COMx`, or set `SERIAL_PORT = "COMx"` in `backend/config.py` to make it the default.

### Serial protocol (ESP32 → backend)

One JSON object per line at 115200 baud:
```
{"type":"data","t_s":12,"T":[26.1,26.4,25.9],"V":[3.701,3.698,3.702],"swell_pct":0.0,"hiss_s":0,"status":"NORMAL","pack_on":true,"fan_on":false,"fan_detected":null}
{"type":"info","msg":"DS18B20 sensors found: 3"}
{"type":"result","suspicious_s":10,"critical_s":29,"old_alarm_s":251,"early_warning_s":241}
```
Boot noise ("ets Jul 29 2019", "rst:0x1", ...) and broken lines are ignored by the AI but kept in the
dashboard's **Serial monitor** tab (last 500 lines). Old CSV lines are still accepted. The firmware no longer sends
S1-S3 / total / oldAlarm; the backend recomputes them from T, V, swell and hiss (same points table), so the classifier
is unchanged. `status`, `pack_on` and `fan_on` always come from the ESP32.
`swell_pct` is the flex sensor on cell 2 (M6): +1 point from 25 %, +2 (fan on) from 50 %.
`fan_detected` is the ESP32's microphone check of the fan: `true` (heard), `false` (switched on but not heard) or
`null` (not tested yet). The System status card shows "Fan on · detected", "Fan on · NOT detected" (amber, plus an
alert) or "Fan off". The info lines "Fan detected..." and "WARNING: fan ... NOT detected" also become alerts.

### Cell mapping (real rig → 3D pack)

| ESP32 | 3D module | Notes |
|---|---|---|
| `T[0]`, `V[0]` | **M5** (cell 1) | |
| `T[1]`, `V[1]`, `swell_pct` | **M6** (cell 2) | the flex sensor sits on cell 2 |
| `T[2]`, `V[2]` | **M7** (cell 3) | |
| `hiss_s` | whole pack | one microphone for the pack |
| M1-M4, M8 | — | no sensor: greyed out, no numbers in live mode |

### Dashboard

* Top bar: `ESP32 · live (COM5)` (olive dot), `Disconnected` (red dot) or `Simulator`. The scenario pills only appear in simulator mode.
  If the backend is not running at all, the dashboard falls back to its own built-in simulator.
* Right column tabs **Modules / Cell / Report**. Click M5, M6 or M7 (in the list or on the 3D pack) to open its cell parameters:
  temperature, rise rate, voltage, 10 s voltage change, difference to its neighbours, swelling (M6), history, plus pack-level hiss, status, fan and pack.
* **Report** shows the latest AI report split into its six sections, with where it came from
  (`New diagnosis · Qwen fine-tuned · 5.2 s`, `From memory · 30 ms`, `Template`) and whether the sensors agree.
  Click an alert or an earlier event to open its report.
* Bottom card tabs **Overview / Log**. Log has **Readings** (last 200 rows, newest first, pause, CSV export) and
  **Serial monitor** (the raw ESP32 lines, like the Arduino Serial Monitor).
* **UI size S / M / L** in the top bar (saved in the browser). The panels scale with the window (designed at 1360×860,
  bigger on large / Retina screens); M fits the window, L makes text bigger still.
* The dashboard never sends anything to the ESP32. The only commands it sends switch the *simulated* fault in demo mode.

> ## ⚠️ Safety rule
> **The ESP32 firmware performs every safety action**: relay cut, fan, buzzer and the 60 °C backup cut.
> This Python backend does **monitoring, diagnosis and reporting only**. It only *reads* the serial port.
> It has no command, endpoint or code path that writes to the ESP32, and it can never turn the pack back on.
> The knowledge base is general guidance for a demo rig with simulated cells. It is **not** a certified safety procedure.

---

## 1. How it works in plain words (for the viva)

1. **The ESP32 measures** three "cells" every second: temperature, voltage, swelling (flex sensor) and hissing (microphone). It prints one JSON line per second over USB serial and handles all the safety switching itself.
2. **The backend reads those lines** from USB serial. It can also replay a recorded file or run a built-in simulator when no hardware is connected.
3. **Feature extraction** turns the last 10 seconds (and the last 2 minutes for "has it swelled or vented recently") into 18 numbers. Examples: how fast cell 2 is heating (°C/min), how much hotter it is than its neighbours, how far its voltage fell, the swelling and its trend, and how many seconds of hiss.
4. **A Random Forest classifier** (200 decision trees that vote) turns those numbers into a **fault type** (7 classes) and a **priority** (low / medium / high / critical). The answers are smoothed over 5 seconds so a single noisy reading can't trigger anything.
5. When the diagnosis changes and holds for 3 seconds, an **event** is raised. The backend then needs a written explanation:
   - It first checks its **case memory (RAG)**. Every past event is stored under a *fault signature* (fault + priority + temperature band, swell band, hiss band, voltage-drop band, rise band). If the same situation was seen before, the stored report is reused instantly (≈ 30 ms).
   - If the situation is new and the priority is **high or critical**, a small local language model, **Qwen2.5-1.5B fine-tuned with LoRA**, writes a report. It is given the live numbers plus 3 relevant paragraphs from the knowledge base. The report is then saved in the case memory, so next time it comes from the cache.
   - If the situation is new but only **low or medium** priority, a fixed template message is logged and the LLM is not called.
6. **FastAPI** serves everything to the dashboard: REST endpoints and a live WebSocket. Every event is logged in SQLite with its timings.
7. **Incidents:** while a fault is ongoing, a new event (and so a new report) is only created when things **get worse** (higher priority) or a new fault type appears at the same top priority. This stops the system from writing a report every time the classifier wavers.

## 2. Architecture

```
 ESP32 (does all safety actions)
   │  USB serial COM5, 1 JSON line/s  (or --replay file.csv, or --sim <fault>)
   ▼
 ingest/serial_reader.py ──► window of last 120 s
   ▼
 ml/features.py  (18 features: rise rates, neighbour diff, voltage drop, swell, hiss …)
   ▼
 ml/classifier.py  Random Forest ×2 → fault_type + priority + confidence   (5 s smoothing)
   ▼
 api/pipeline.py   event? (debounced 3 s, one event per escalation inside an incident)
   │
   ├─► rag/case_store.py  lookup by fault signature (exact → similar ≥ 0.90 cosine)
   │        hit  → reuse stored report ............................ source = rag_cache
   │        miss + high/critical → rag/build_kb.py (3 knowledge chunks)
   │                             → llm/reporter.py (Qwen2.5-1.5B + LoRA) → store case  source = llm
   │        miss + low/medium    → llm/templates.py message (log only) .. source = template
   ▼
 SQLite event log (timings)  +  FastAPI REST / WebSocket  ──►  frontend/ dashboard
```

| Folder | What it does |
|---|---|
| `backend/config.py` | **every** threshold, path, model name and setting in one place |
| `backend/sim/` | synthetic ESP32 data generator + example plots |
| `backend/ingest/` | serial reader / replay / live simulator, and `recorder.py` for labelled real runs |
| `backend/ml/` | features, training and evaluation, live `predict()` |
| `backend/rag/` | ChromaDB knowledge base and case store (local MiniLM embeddings) |
| `backend/llm/` | fine-tune dataset, QLoRA training, report generator, templates |
| `backend/api/` | pipeline and FastAPI app |
| `backend/data/knowledge/` | 12 markdown documents for the knowledge base |
| `backend/outputs/` | plots, confusion matrices, metrics JSON, LLM before/after |

## 3. Priority rule (ground truth used to train the priority model)

Defined in `config.py` (`PRIORITY_BASE`, `PRIORITY_CRITICAL_TEMP_C`, `PRIORITY_RUNAWAY_VENT_HISS_S`):

| True fault | Base priority | Escalates to **critical** when … |
|---|---|---|
| normal | low | never |
| voltage_drop | medium | the hottest cell reaches ≥ 50 °C |
| swelling | medium | the hottest cell reaches ≥ 50 °C |
| venting | high | the hottest cell reaches ≥ 50 °C |
| overheating | high | the hottest cell reaches ≥ 50 °C |
| swelling_venting | high | the hottest cell reaches ≥ 50 °C |
| full_runaway | high (swelling stage) | it has vented (≥ 3 s hiss), **or** the hottest cell reaches ≥ 50 °C |

Reasoning: an electrical symptom or early swelling is a warning (medium). Released gas or local heating is a hazard (high). A runaway that has already vented, or any cell at 50 °C or above, needs action now (critical).

## 4. Setup (Windows, done once with internet)

```powershell
cd ev-runaway-ai
py -3.12 -m venv .venv            # Python 3.11 or 3.12 both work
.venv\Scripts\activate
pip install torch==2.11.0 --index-url https://download.pytorch.org/whl/cu128   # CUDA build for the RTX 5050
cd backend
pip install -r requirements.txt
python setup_models.py            # downloads MiniLM + Qwen2.5-1.5B-Instruct (~3.1 GB) into the HF cache
```

`requirements.txt` includes `triton-windows`, which lets the LLM run as a compiled CUDA graph (about 10× faster per word). The first LLM start also saves the merged model once (`models/qwen_merged/`, ~3 GB).

### macOS (Apple Silicon)

```bash
cd ev-runaway-ai
python3.12 -m venv .venv
source .venv/bin/activate
pip install torch                 # the normal macOS wheel includes Apple "mps" GPU support
cd backend
pip install -r requirements.txt
python setup_models.py
cd ../frontend && npm install && cd ..
chmod +x start_live.sh start_demo.sh
```

Copy `backend/models/qwen_merged/` from the Windows PC (or let the first start merge it). The LLM picks its device by
itself: CUDA if present, else Apple **mps** (float16), else CPU. The backend log shows `LLM device: mps (torch.float16)`
at startup. torch.compile / CUDA graphs are only used on CUDA. Time per report: `cd backend && python -m llm.benchmark`.
Serial port: `ls /dev/cu.*` (CP210x shows as `/dev/cu.SLAB_USBtoUART` or `/dev/cu.usbserial-XXXX`).

After this **everything runs offline**. `config.py` sets `HF_HUB_OFFLINE=1`, and ChromaDB telemetry is turned off.

## 5. Running each step (from `backend/`, venv active)

| Step | Command | Output |
|---|---|---|
| 1 Synthetic data | `python -m sim.simulator` then `python -m sim.plot_examples` | `data/synthetic/runs.parquet`, `sample_full_runaway.csv`, `outputs/plots/example_*.png` |
| 2 Classifier | `python -m ml.train_classifier` | `models/rf_*.joblib`, `outputs/reports/` (confusion matrices, feature importance, `metrics_synthetic.json`, `detection_times.csv`) |
| 2b Real-rig test | `python -m ingest.recorder --label swelling --port COM5` (press ENTER when the fault starts), then `python -m ml.train_classifier --eval-real` | `outputs/reports/metrics_real.json` |
| 3 Knowledge base | `python -m rag.build_kb` | `data/chroma/` |
| 4 Fine-tune data | `python -m llm.make_finetune_data` | `data/llm_finetune/train.jsonl`, `eval.jsonl` |
| 5 LoRA fine-tune | `python -m llm.finetune_lora` (about 2 h on the RTX 5050 laptop GPU) | `models/qwen_lora_adapter/`, `outputs/reports/llm_before_after.md`, `lora_training.json` |
| 5b LLM speed test | `python -m llm.benchmark` (first run also merges the adapter once into `models/qwen_merged/`) | average / worst report time over 10 reports |
| 2c False-alarm study | `python -m ml.tune_false_alarms` | `outputs/reports/false_alarm_tuning.csv` (the before/after table below) |
| 6 API server | `python -m api.main --sim normal` / `--live` (COM5) / `--port COM7` / `--replay file.csv` (LLM warm-up takes ~1–2 min at start) | http://127.0.0.1:8000/docs |
| 7 Tests | `python -m pytest tests` | 29 tests (the LLM and the serial port are mocked) |
| Demo | `python demo.py` (or `--mock-llm` for a quick run) | console story + `data/demo_events.sqlite` |

### API

| Endpoint | Purpose |
|---|---|
| `GET /api/status` | latest reading, `mapped` (per module M1-M8 + pack), `connection` (live / disconnected / simulator / replay), firmware status, pack_on, fan_on, classifier result, current state, open incident, last ESP32 `result` line |
| `GET /api/serial-log?limit=200` | the last raw ESP32 lines (ring buffer of 500) with timestamp and kind (data / info / result / csv / noise) |
| `GET /api/history?seconds=300` | recent readings (with the prediction for each second) |
| `GET /api/events` | diagnosed events: report, `source` (`rag_cache` / `llm` / `template` / `template_fallback`), latency; plus `consistency` (`ok` / `mismatch`), `report_source`, `evidence` (what the sensors show), `confidence_raw` (before lowering) and `report_check` (post-check result) |
| `GET /api/cases` | stored RAG cases with hit counts |
| `POST /api/sim/start` `{"fault_type":"swelling","speed":1}` | switch to, or change, the simulated fault (demo backup) |
| `POST /api/sim/stop` | stop the simulator (returns to the serial/replay source if one was given) |
| `WS /ws/live` | pushes `reading` (reading + `mapped` + `connection` + classification + state), `event` (full report, source, `latency_ms`, consistency, priority; sent again when the LLM finishes), `serial` (each raw line) and `connection` (USB connect / disconnect) |

Options: `--speed 5` fast-forwards the simulator or replay; `--no-llm` uses templates only. CORS is open for a local frontend.

## 6. Results (synthetic data, 602 held-out runs; split **by run**, so there is no leakage)

### Classifier (per-second accuracy on 220,025 test rows)

| Target | Accuracy | Notes |
|---|---|---|
| fault_type (7 classes) | **87.0 %** | weakest: swelling vs swelling_venting (they look the same until the hiss) |
| priority (4 levels) | **87.8 %** | |

Training recipe (Fix 3): 400 trees, **no** class balancing, plus 600 extra "hard normal" training runs (warm room, slow drift, fan blips, short noises, knocked flex sensor). The test runs are unchanged.

### False alarms: before / after Fix 3 (`python -m ml.tune_false_alarms`, same 602 test runs)

| Version | False alarms on normal runs | Fault-type accuracy | Priority accuracy | Mean detection time (right fault) | Mean time to *any* alarm |
|---|---|---|---|---|---|
| Before (200 trees, class_weight="balanced") | 15.1 % | 87.2 % | 88.0 % | 18.1 s | 6.2 s |
| + confidence threshold only (0.35) | 15.1 % | 87.1 % | 88.0 % | 19.5 s | 7.2 s |
| + hard normals, still "balanced" | 51.2 % | 77.6 % | 88.0 % | 19.7 s | 4.5 s |
| **After: no balancing + hard normals + 400 trees** | **2.3 %** | **87.0 %** | **87.8 %** | **17.7 s** | 7.7 s |

Why "balanced" failed: it fixes the *total* weight of the normal class, so adding more normal runs only spread that weight thinner. The confidence threshold (`EVENT_CONFIDENCE_THRESHOLD` in `config.py`) was tested from 0.30 to 0.70. It only reduced false alarms by also slowing detection by 10 s or more, so it is left at 0.0 (off). It was chosen on a validation slice of the training runs, never on the test runs. Every fault run is still detected (100 %).

### Detection time: the headline result (`outputs/reports/detection_times.csv`)

Median seconds after the fault starts until the classifier names the **right** fault (5 s smoothing, held ≥ 3 s), compared with the plain 55 °C alarm:

| Fault | Classifier detects | Median time (right fault) | Median time (any fault) | 55 °C alarm fired | Firmware CRITICAL fired |
|---|---|---|---|---|---|
| venting | 100 % | 3 s | 3 s | 0 % | 0 % |
| voltage_drop | 100 % | 6 s | 6 s | 0 % | 0 % |
| overheating | 100 % | 9.5 s | 9.5 s | 1 % (median 393 s) | 40 % (median 106 s) |
| swelling | 100 % | 15 s | 7 s | 0 % | 0 % |
| swelling_venting | 100 % | 23.5 s | 7 s | 0 % | 86 % (median 41 s) |
| full_runaway | 100 % | 25 s* | 7 s | 0 % | 100 % (median 40 s) |

\* full_runaway can only be told apart from plain swelling once it vents; it is flagged as *some* fault within 7 s.
False alarms: **2.3 %** of normal test runs show a non-normal prediction for at least 3 s (was 14–15 %).

### LLM (QLoRA fine-tune of Qwen2.5-1.5B-Instruct, 1,345 train / 149 eval examples, RTX 5050)

The training answers are **evidence-driven** (`python -m llm.make_finetune_data`): every sentence follows the same evidence dict the post-check uses. A sign is only described when the sensors show it. Absent signs are stated as absent ("No venting hiss detected", "Temperature stable"). Mismatches always get an UNCERTAIN report. The set has many deflating-swelling, swelling-only, mismatch and noisy-but-stable examples. All 1,494 generated answers pass the live post-check (100 %) before training. The prompt now also carries an `EVIDENCE:` line.

Before vs after this retrain (`python -m llm.retrain_eval`, full table in `backend/llm/retrain_comparison.md`):

| | Before | After |
|---|---|---|
| Post-check pass rate, 50 held-out samples | 66 % | **100 %** |
| template_fallback rate, 50 held-out samples | 34 % | **0 %** |
| Mismatches marked UNCERTAIN (held-out) | 15 / 16 | **16 / 16** |
| demo.py LLM reports that pass the post-check | 4 / 7 | **7 / 7** |
| Average generation time (held-out / demo) | 4.4 s / 6.4 s | 5.5 s / 7.0 s |
| Eval loss (base -> tuned) | 2.096 -> 0.020 | 2.082 -> 0.026 |

Training: 2 epochs, LoRA r = 16, 4-bit NF4, about 46 minutes. `max_len` was raised from 1024 to 1280 because the longer prompts would otherwise truncate the answers; everything else is unchanged. Reports are about 1 s longer because they now state the absent signs too.

### Report consistency check (Fix 1)

Before a report is written, the classifier's fault type is checked against the raw sensors: swelling ≥ 25 % (serious from 50 %, same as the firmware), hiss ≥ 1 s in the last 2 min, T2 rising ≥ 2 °C/min or neighbour difference ≥ 3 °C, and voltage drop ≥ 0.05 V. A T2 rise below the 2 °C/min threshold is treated as **stable** (its rise is set to 0), so sensor noise is never reported as heating. If the fault type needs a sign the sensors don't show (for example full_runaway with no hiss ever heard), the event is marked `consistency: "mismatch"`, its shown confidence is halved, the cache is skipped, and the LLM is told to describe only what the sensors show and to say the diagnosis is uncertain. Every LLM report is then post-checked: every number must match a real reading, and it must not claim venting, swelling or heating that the sensors don't show. Failed reports are replaced by a template (`report_source: "template_fallback"`) and never cached. After the evidence-driven retrain this no longer happens in the demo or the held-out set (0 of 57 reports). In the demo, 4 of 9 events were mismatches. The deflating swollen cell now gets *"STATUS: UNCERTAIN … There is no venting hiss"* instead of *"vented (0 s hiss)"*.

### LLM speed and RAG latency (`python -m llm.benchmark`, `python demo.py`, RTX 5050 laptop on mains power)

| | Before | After (Fix 2) |
|---|---|---|
| LLM report, average of 10 | 13.5 s | **4.45 s** (typical report 4.0–4.5 s, short ones 2.6 s) |
| LLM report, worst of 10 | – | 9.5 s (first report after start-up) |
| Speed | ~17 tokens/s | ~57 tokens/s steady |
| RAG case cache | 30 ms | **40 ms** (about 110× faster than the LLM) |

What changed: the LoRA adapter is merged into the base model **once** and saved (`models/qwen_merged/`), then loaded in bf16 on the GPU (start-up log shows the device and dtype). Generation is greedy, with the KV cache and a 300-token cap. A fixed-size static cache lets PyTorch compile the model into a CUDA graph, which removes most per-token Python overhead. The server compiles and warms up at start (~1–2 min), so reports are fast from the start. On battery power the same laptop is about 10× slower, so plug it in for the demo.

In the demo, the repeated swelling and the repeated full_runaway were both answered from the cache (45 ms and 34 ms).

## 7. Known limitations (say these honestly in the viva)

- **Early stages look alike.** In its first seconds, swelling looks the same as the start of swelling_venting or full_runaway, because the future isn't known yet. The classifier often says "full_runaway" before any hiss. The new consistency check catches this: the event is marked as a mismatch and reported as *uncertain*, not as a runaway.
- **The post-check is a word-and-number check, not understanding.** It catches invented numbers and positive claims like "vented" or "heating at" when the sensors disagree. It skips sentences with "no" or "not". A cleverly worded false claim could still get through.
- **The template fallback still uses the older wording.** It is only used if the LLM fails or a report is rejected (0 of 57 in testing). It is post-checked like any report, but it is not evidence-driven like the new LLM answers.
- **100 % is on synthetic data.** The held-out samples come from the same simulator as the training data. Real rig readings may produce wording the post-check rejects; the template fallback still catches those.
- **First report after start-up can be slow** (about 10–20 s), even after the warm-up, because PyTorch sometimes compiles once more for a new prompt length. After that, reports take 4–5 s. Start-up takes about 1–2 min longer than before because of the compile step.
- **False alarms are 2.3 % on the synthetic normal runs.** The extra "hard normal" runs were designed by us, so real-world false alarms may be higher. Record real normal sessions to check this.
- **Reused reports contain the numbers from when they were written.** The live numbers are always in `/api/status` and the WebSocket.
- **Trained on synthetic data.** Accuracy on the real rig will be lower until real recordings are added (see `--eval-real`).
- QLoRA is used for training. For inference, the merged bf16 model is loaded (about 3.5 GB VRAM). On a CPU-only machine it also works, just much slower (no compile).
