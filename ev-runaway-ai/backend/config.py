"""Central configuration: every threshold, path and model name lives here."""
from pathlib import Path

# ---------------------------------------------------------------- paths
BACKEND_DIR = Path(__file__).resolve().parent
DATA_DIR = BACKEND_DIR / "data"
SYNTH_DIR = DATA_DIR / "synthetic"
REAL_DIR = DATA_DIR / "real"
FINETUNE_DIR = DATA_DIR / "llm_finetune"
KNOWLEDGE_DIR = DATA_DIR / "knowledge"
PLOTS_DIR = BACKEND_DIR / "outputs" / "plots"

# ---------------------------------------------------------------- serial
SERIAL_PORT = "COM5"          # change to your ESP32's port
SERIAL_BAUD = 115200
SERIAL_RECONNECT_S = 2.0      # retry the port every 2 s after the USB cable is unplugged
SERIAL_LOG_LINES = 500        # raw ESP32 lines kept for the dashboard's serial monitor
# Real rig: 3 cells. In the 8-module 3D pack, cell 1/2/3 = module M5/M6/M7 (index 4/5/6).
CELL_MODULES = {1: "M5", 2: "M6", 3: "M7"}
SWELL_CELL = 2                # the flex sensor sits on cell 2 (M6); hiss is pack-level (one mic)
CSV_COLUMNS = ["t_s", "T1", "T2", "T3", "V1", "V2", "V3", "swell_pct", "hiss_s",
               "S1", "S2", "S3", "total", "status", "oldAlarm", "packOn"]

# ---------------------------------------------------------------- fault classes
FAULT_CLASSES = ["normal", "swelling", "venting", "overheating", "voltage_drop",
                 "swelling_venting", "full_runaway"]

# ---------------------------------------------------------------- simulator
SIM_N_RUNS = 3000
SIM_SEED = 42
SIM_RUN_LEN_S = (120, 600)
SIM_ROOM_TEMP_C = (22.0, 34.0)
SIM_NOISE = {"temp": 0.1, "volt": 0.01, "swell": 1.0}
SIM_V_NOMINAL = 3.7
SIM_HEATER_RATE_C_PER_MIN = (0.5, 6.0)
SIM_NEIGHBOUR_FRACTION = (0.20, 0.30)
SIM_SWELL_PEAK_PCT = (30.0, 75.0)   # new flex scale: firmware +1 at 25 %, +2 at 50 % (was 15-40 % with the old 8/20 % rule)
SIM_SWELL_MAX_PCT = 100.0
SIM_SWELL_RAMP_S = (10, 40)
SIM_VENT_BURST_S = (3, 15)
SIM_VDROP_V = (0.05, 0.4)
SIM_VDROP_DURATION_S = (5, 30)
SIM_HARD_NORMAL_FRACTION = 0.5   # share of normal runs that are "tricky" normals
SIM_EXTRA_HARD_NORMAL_RUNS = 600 # extra hard-normal runs added to TRAINING only (see ml/tune_false_alarms.py)

# ---------------------------------------------------------------- firmware rule table (copied from ESP32)
FW_WINDOW_S = 10
FW_RISE_C_PER_MIN = (2.0, 5.0)     # +1, +2
FW_VFALL_V = (0.05, 0.15)          # +1, +2
FW_NEIGHBOUR_DIFF_C = (3.0, 6.0)   # +1, +2
FW_SWELL_PCT = (25.0, 50.0)        # +1, +2  (firmware: swelling present from 25 %, serious from 50 %)
FW_HISS_S = (1, 3)                 # +1, +2
FW_ABS_TEMP_C = (45.0, 55.0)       # +1, +4
FW_ABS_TEMP_POINTS = (1, 4)
FW_STATUS = {"NORMAL": (0, 1), "SUSPICIOUS": (2, 3), "CRITICAL": (4, 99)}
FW_OLD_ALARM_C = 55.0              # plain fixed-limit alarm
FW_HARD_CUT_C = 60.0               # always cut above this

# ---------------------------------------------------------------- features / ML
FEATURE_WINDOW_S = 10      # short window for rates (rise, voltage fall, swell slope, hiss count)
HISTORY_S = 120            # long memory: "has it swelled / vented in the last 2 min?"
TRAIN_ROW_STRIDE = 3       # use every 3rd second for training (neighbouring seconds are near-duplicates)
TEST_RUN_FRACTION = 0.2    # split BY RUN, not by row
# Fix 3 (ml/tune_false_alarms.py): class_weight=None + 600 extra hard-normal runs + 400 trees cut false
# alarms on normal runs from 15.1 % to 2.3 % with no loss in accuracy or detection time.
# ("balanced" fixes the TOTAL weight of 'normal', so extra normal runs could not teach it anything.)
RF_PARAMS = dict(n_estimators=400, max_depth=22, min_samples_leaf=4,
                 class_weight=None, n_jobs=-1, random_state=0)
RF_N_ESTIMATORS_TUNED = 400       # "more trees" variant tried in ml/tune_false_alarms.py
# A non-normal fault needs at least this (smoothed) confidence to become an event. Tested 0.30-0.70:
# with the Fix-3 model it gave no fewer false alarms but slower detection, so it is OFF (0.0).
EVENT_CONFIDENCE_THRESHOLD = 0.0
SMOOTH_S = 5               # live pipeline averages class probabilities over the last 5 s
DETECT_CONSECUTIVE_S = 3   # classifier must hold the right answer 3 s in a row to count as "detected"
MODELS_DIR = BACKEND_DIR / "models"
REPORTS_DIR = BACKEND_DIR / "outputs" / "reports"

# PRIORITY RULE (ground truth used to train the priority model)
#   Start from the base priority of the true fault, then escalate:
#     - any fault with hottest cell >= 50 °C              -> critical
#     - full_runaway once venting has happened (hiss>=3 s) -> critical
#   normal is always low.
PRIORITY_LEVELS = ["low", "medium", "high", "critical"]
PRIORITY_BASE = {
    "normal": "low",
    "voltage_drop": "medium",       # electrical symptom only, no gas, no heat
    "swelling": "medium",           # early warning stage: gas building inside the cell
    "venting": "high",              # cell has released gas
    "overheating": "high",          # abnormal heating of one cell
    "swelling_venting": "high",     # two stages of runaway already seen
    "full_runaway": "high",         # swelling stage of a runaway sequence
}
PRIORITY_CRITICAL_TEMP_C = 50.0
PRIORITY_RUNAWAY_VENT_HISS_S = 3

# ---------------------------------------------------------------- models / offline
import os as _os
OFFLINE = True             # after running setup_models.py once, nothing touches the internet
if OFFLINE:
    _os.environ.setdefault("HF_HUB_OFFLINE", "1")
    _os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
_os.environ.setdefault("ANONYMIZED_TELEMETRY", "False")
_os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
_os.environ.setdefault("TRANSFORMERS_VERBOSITY", "error")
EMBED_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
LLM_BASE = "Qwen/Qwen2.5-1.5B-Instruct"
ADAPTER_DIR = BACKEND_DIR / "models" / "qwen_lora_adapter"
MERGED_DIR = BACKEND_DIR / "models" / "qwen_merged"   # adapter merged into the base once (fp16/bf16, ~3 GB)
LLM_MAX_NEW_TOKENS = 300
LLM_COMPILE = True          # static KV cache + torch.compile (CUDA graphs): ~10x faster per token on GPU
LLM_CACHE_LEN = 2048        # fixed cache size (prompt ~900 tokens + 300 new) so it compiles only once

# ---------------------------------------------------------------- RAG
CHROMA_DIR = BACKEND_DIR / "data" / "chroma"
KB_COLLECTION = "knowledge"
CASES_COLLECTION = "cases"
KB_CHUNK_CHARS = 600
KB_TOP_K = 3
CASE_SIMILARITY_THRESHOLD = 0.90   # cosine similarity needed to reuse a *similar* (not exact) case
# bins that make up the fault signature: (upper edges, names)
SIG_BINS = {
    "temp":  ("T_max",           [35, 45, 55],     ["room", "warm", "hot", "veryhot"]),
    "swell": ("swell_max_long",  [25, 50],          ["none", "mild", "high"]),
    "hiss":  ("hiss_max_long",   [1, 3],           ["none", "short", "vent"]),
    "vdrop": ("V_below_others",  [0.05, 0.15],     ["none", "small", "large"]),
    "rise":  ("T_rise_max_c_per_min", [2, 5],      ["flat", "rising", "fast"]),
}

# ---------------------------------------------------------------- API / pipeline
API_HOST = "127.0.0.1"
API_PORT = 8000
CORS_ORIGINS = ["*"]                       # local dashboard (tighten later if needed)
EVENTS_DB = BACKEND_DIR / "data" / "events.sqlite"
HISTORY_KEEP_S = 3600                      # readings kept in memory for /api/history
INCIDENT_CLEAR_S = 30                      # an incident closes after 30 s of stable 'normal'
# Inside an open incident a new event (and so at most one new report) is raised only when
# the priority escalates, or a new fault type appears at the incident's top priority.

# ---------------------------------------------------------------- consistency check (classifier vs raw sensors)
EVIDENCE_SWELL_PCT = 25.0          # swelling present (same as the firmware +1 threshold)
SWELL_SERIOUS_PCT = 50.0           # serious swelling (firmware +2)
EVIDENCE_HISS_S = 1                # venting seen (hiss in the last 2 min)
EVIDENCE_RISE_C_PER_MIN = 2.0      # heating: T2 rise ...
EVIDENCE_NEIGH_DIFF_C = 3.0        # ... or neighbour difference
EVIDENCE_RISE60_CONFIRM_C = 0.5    # the noisy 10 s rise only counts if the 60 s rise is at least this
EVIDENCE_DEFLATE_PCT = 3.0         # swelling counts as "falling" once it is this far below its 2-min peak
EVIDENCE_VDROP_V = 0.05            # voltage drop (10 s fall, or below the other cells)
MISMATCH_CONFIDENCE_FACTOR = 0.5   # shown confidence is halved when the classifier disagrees with the sensors
