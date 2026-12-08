"""The monitoring pipeline: reading -> window -> classifier -> event -> RAG / LLM / template -> SQLite.

MONITORING ONLY: nothing here sends anything to the ESP32.
"""
from __future__ import annotations

import json
import logging
import queue
import sqlite3
import sys
import threading
import time
from collections import deque
from pathlib import Path
from typing import Callable

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config as C  # noqa: E402
from llm.consistency import (build_evidence, check_consistency, check_report, evidence_report,  # noqa: E402
                             lowered_confidence, mismatch_instruction)
from llm.templates import template_report  # noqa: E402

log = logging.getLogger("pipeline")
LLM_PRIORITIES = {"high", "critical"}
PRANK = {p: i for i, p in enumerate(C.PRIORITY_LEVELS)}
JSON_COLS = ("reading", "evidence", "report_check")


class EventLog:
    """SQLite log of every diagnosed event (with timings)."""

    def __init__(self, path: Path = C.EVENTS_DB):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.lock = threading.Lock()
        self.db.execute("""CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, t_s INTEGER, fault_type TEXT, priority TEXT,
            confidence REAL, source TEXT, rag_match TEXT, signature TEXT, rag_lookup_ms REAL,
            llm_ms REAL, total_ms REAL, report TEXT, reading TEXT, status TEXT, incident INTEGER)""")
        have = {r[1] for r in self.db.execute("PRAGMA table_info(events)")}
        for col, typ in (("incident", "INTEGER"), ("consistency", "TEXT"), ("report_source", "TEXT"),
                         ("evidence", "TEXT"), ("report_check", "TEXT"), ("confidence_raw", "REAL")):
            if col not in have:             # migrate databases made by older versions
                self.db.execute(f"ALTER TABLE events ADD COLUMN {col} {typ}")
        self.db.commit()

    def add(self, e: dict) -> int:
        cols = ["ts", "t_s", "fault_type", "priority", "confidence", "source", "rag_match", "signature",
                "rag_lookup_ms", "llm_ms", "total_ms", "report", "reading", "status", "incident",
                "consistency", "report_source", "evidence", "report_check", "confidence_raw"]
        vals = [json.dumps(e.get(c)) if c in JSON_COLS else e.get(c) for c in cols]
        with self.lock:
            cur = self.db.execute(f"INSERT INTO events ({','.join(cols)}) VALUES ({','.join('?'*len(cols))})", vals)
            self.db.commit()
            return cur.lastrowid

    def update(self, eid: int, **kw):
        kw = {k: json.dumps(v) if k in JSON_COLS else v for k, v in kw.items()}
        with self.lock:
            self.db.execute(f"UPDATE events SET {', '.join(f'{k}=?' for k in kw)} WHERE id=?", [*kw.values(), eid])
            self.db.commit()

    def list(self, limit=100) -> list[dict]:
        with self.lock:
            cur = self.db.execute("SELECT * FROM events ORDER BY id DESC LIMIT ?", (limit,))
            names = [d[0] for d in cur.description]
            rows = [dict(zip(names, r)) for r in cur.fetchall()]
        for r in rows:
            for c in JSON_COLS:
                r[c] = json.loads(r[c]) if r.get(c) else None
        return rows

    def clear(self):
        with self.lock:
            self.db.execute("DELETE FROM events")
            self.db.execute("DELETE FROM sqlite_sequence WHERE name='events'")
            self.db.commit()


class Pipeline:
    def __init__(self, predict_fn: Callable | None = None, reporter_fn: Callable | None = None,
                 rag=None, knowledge_fn: Callable | None = None, event_log: EventLog | None = None,
                 use_llm: bool = True, async_llm: bool = True):
        if predict_fn is None:
            from ml.classifier import predict as predict_fn
        if rag is None:
            from rag import case_store as rag
        if knowledge_fn is None:
            from rag.build_kb import query_for, retrieve
            knowledge_fn = lambda f, p: retrieve(query_for(f, p))  # noqa: E731
        if reporter_fn is None and use_llm:
            from llm.reporter import generate_report as reporter_fn
        self.predict_fn, self.reporter_fn, self.rag, self.knowledge_fn = predict_fn, reporter_fn, rag, knowledge_fn
        self.use_llm = use_llm and reporter_fn is not None
        self.events = event_log or EventLog()
        self.window: deque = deque(maxlen=C.HISTORY_S)
        self.history: deque = deque(maxlen=C.HISTORY_KEEP_S)
        self._probs: deque = deque(maxlen=C.SMOOTH_S)
        self._pprobs: deque = deque(maxlen=C.SMOOTH_S)
        self.latest: dict = {}
        self.state = ("normal", "low")          # last announced (fault, priority)
        self._candidate, self._candidate_n = None, 0
        self._normal_streak = 0
        self.incident: dict | None = None
        self._incident_seq = 0
        self.listeners: list[Callable[[dict], None]] = []
        self.async_llm = async_llm
        self._jobs: queue.Queue = queue.Queue()
        if async_llm:
            threading.Thread(target=self._llm_worker, daemon=True).start()

    # ------------------------------------------------------------ per-second step
    def process(self, row: dict) -> dict:
        if "rx_ts" not in row:          # simulator / replay rows: stamp them here (serial rows are stamped on read)
            from ingest.serial_reader import RX_BOOT, RX_SEQ
            row = {**row, "rx_ts": round(time.time(), 3), "rx_seq": next(RX_SEQ), "rx_boot": RX_BOOT}
        self.window.append(row)
        result = None
        if len(self.window) >= C.FEATURE_WINDOW_S:
            raw = self.predict_fn(pd.DataFrame(list(self.window)))
            result = self._smooth(raw)
            self._maybe_event(row, result)
        msg = {"type": "reading", "reading": row, "classification": result,
               "state": {"fault_type": self.state[0], "priority": self.state[1]},
               "incident": self.incident_info()}
        self.latest = msg
        self.history.append({**row, **({"fault_pred": result["fault_type"], "priority_pred": result["priority"],
                                        "confidence": result["confidence"]} if result else {})})
        for fn in list(self.listeners):
            try:
                fn(msg)
            except Exception:  # a broken websocket must not stop monitoring
                log.exception("listener failed")
        return msg

    def _smooth(self, raw: dict) -> dict:
        """Average class probabilities over the last SMOOTH_S seconds (same as in the evaluation)."""
        self._probs.append(raw["probabilities"])
        self._pprobs.append(raw.get("priority_probabilities", {raw["priority"]: 1.0}))
        avg = pd.DataFrame(list(self._probs)).fillna(0).mean()
        pavg = pd.DataFrame(list(self._pprobs)).fillna(0).mean()
        out = dict(raw)
        out["fault_type"] = str(avg.idxmax())
        out["confidence"] = round(float(avg.max()), 3)
        out["probabilities"] = {k: round(float(v), 3) for k, v in avg.items()}
        out["priority"] = str(pavg.idxmax())
        out["raw_fault_type"], out["raw_priority"] = raw["fault_type"], raw["priority"]
        return out

    # ------------------------------------------------------------ event logic (debounced, per incident)
    def _maybe_event(self, row: dict, result: dict):
        fault = result["fault_type"]
        # a non-normal fault must be confident enough before it can become an event (fewer false alarms)
        if fault != "normal" and result["confidence"] < C.EVENT_CONFIDENCE_THRESHOLD:
            fault = "normal"
            result["below_event_threshold"] = True
        key = (fault, result["priority"])
        self._normal_streak = self._normal_streak + 1 if key[0] == "normal" else 0
        if self.incident and self._normal_streak >= C.INCIDENT_CLEAR_S:
            log.info("incident %s closed at t=%s", self.incident["id"], row.get("t_s"))
            self.incident = None
        # debounce: the new (fault, priority) must hold DETECT_CONSECUTIVE_S seconds
        if key == self._candidate:
            self._candidate_n += 1
        else:
            self._candidate, self._candidate_n = key, 1
        if self._candidate_n < C.DETECT_CONSECUTIVE_S or key == self.state:
            return
        self.state = key
        fault, prio = key
        if fault == "normal":
            return
        rank = PRANK[prio]
        if self.incident is None:
            self._incident_seq += 1
            self.incident = {"id": self._incident_seq, "max_rank": rank, "faults": {fault},
                             "opened_t": row.get("t_s")}
        elif rank > self.incident["max_rank"]:
            self.incident["max_rank"] = rank; self.incident["faults"].add(fault)
        elif fault not in self.incident["faults"] and rank == self.incident["max_rank"]:
            self.incident["faults"].add(fault)
        else:
            return          # same or lower severity inside an open incident: no new event
        self._diagnose(row, result)

    def incident_info(self):
        if not self.incident:
            return None
        return {"id": self.incident["id"], "opened_t": self.incident["opened_t"],
                "max_priority": C.PRIORITY_LEVELS[self.incident["max_rank"]],
                "faults": sorted(self.incident["faults"])}

    def _diagnose(self, row: dict, result: dict):
        """One event -> exactly one report (RAG hit / LLM / template).

        Before any report is written the classifier is checked against the raw sensor evidence.
        A mismatch lowers the shown confidence, skips the RAG cache and asks for an honest report."""
        t0 = time.perf_counter()
        fault, prio = result["fault_type"], result["priority"]
        evidence = build_evidence(row, result["features"])
        cons = check_consistency(fault, evidence)
        mismatch = cons["consistency"] == "mismatch"
        if mismatch:
            result = dict(result, confidence_raw=result["confidence"],
                          confidence=lowered_confidence(result["confidence"]))
            from rag.case_store import signature
            hit = {"hit": False, "match": None, "signature": signature(fault, prio, result["features"])}
        else:
            hit = self.rag.lookup(fault, prio, result["features"])
        rag_ms = (time.perf_counter() - t0) * 1000
        ev = dict(ts=time.time(), t_s=row.get("t_s"), incident=self.incident["id"] if self.incident else None, fault_type=fault, priority=prio,
                  confidence=result["confidence"], signature=hit["signature"], rag_lookup_ms=round(rag_ms, 1),
                  rag_match=hit["match"], reading=row, llm_ms=None,
                  consistency=cons["consistency"], confidence_raw=result.get("confidence_raw"),
                  evidence={**{k: evidence[k] for k in ("swelling", "venting", "heating", "voltage_drop",
                                                         "T2_trend", "swell_trend")},
                            **evidence["values"], "missing_signs": cons["missing_signs"]},
                  report_check=None)
        if mismatch:
            log.warning("event %s/%s: classifier claims %s but sensors do not show it", fault, prio,
                        cons["missing_signs"])
        if hit["hit"]:
            ev.update(source="rag_cache", report_source="rag_cache", report=hit["report"],
                      total_ms=round(rag_ms, 1), status="done")
            ev["id"] = self.events.add(ev)
            log.info("event %s %s/%s -> RAG %s hit (%.0f ms)", ev["id"], fault, prio, hit["match"], rag_ms)
        elif prio in LLM_PRIORITIES and self.use_llm:
            ev.update(source="llm", report_source=None, report=None, total_ms=None, status="generating")
            ev["id"] = self.events.add(ev)
            job = (ev, row, result, t0, evidence, cons)
            self._jobs.put(job) if self.async_llm else self._run_llm(*job)
        else:
            rep = (evidence_report(row, result, evidence, cons["missing_signs"]) if mismatch
                   else template_report(row, result))
            ev.update(source="template", report_source="template", report=rep,
                      total_ms=round((time.perf_counter() - t0) * 1000, 1), status="done")
            ev["id"] = self.events.add(ev)
            log.info("event %s %s/%s -> template (log only)", ev["id"], fault, prio)
        self._notify_event(ev)

    def _llm_worker(self):
        while True:
            self._run_llm(*self._jobs.get())

    def _run_llm(self, ev, row, result, t0, evidence, cons):
        fault, prio = result["fault_type"], result["priority"]
        mismatch = cons["consistency"] == "mismatch"
        snapshot = {"reading": row, "result": result, "evidence": evidence}
        if mismatch:
            snapshot["extra_instruction"] = mismatch_instruction(fault, evidence, cons["missing_signs"])
        check = None
        try:
            knowledge = self.knowledge_fn(fault, prio)
            t1 = time.perf_counter()
            report = self.reporter_fn(snapshot, knowledge)
            llm_ms = (time.perf_counter() - t1) * 1000
            check = check_report(report, row, result, evidence, require_uncertain=mismatch)
            if check["ok"]:
                source = "llm"
                if not mismatch:               # only verified, consistent reports are reused later
                    self.rag.store(fault, prio, result["features"], report, source="llm")
            else:
                log.warning("event %s: LLM report failed the post-check (%s) -> template", ev["id"],
                            "; ".join(check["problems"]))
                report, source = self._template(row, result, evidence, cons), "template_fallback"
                # the rejected LLM text is never stored; the template replacement is stored only if the
                # event is consistent and the template itself passes the same check
                if not mismatch and check_report(report, row, result, evidence)["ok"]:
                    self.rag.store(fault, prio, result["features"], report, source="template")
        except Exception as e:  # LLM unavailable -> still give a useful report
            log.exception("LLM failed, using template")
            report = self._template(row, result, evidence, cons) + f"\n(LLM unavailable: {e})"
            llm_ms, source = None, "template_fallback"
        total = (time.perf_counter() - t0) * 1000
        upd = dict(report=report, llm_ms=None if llm_ms is None else round(llm_ms, 1), total_ms=round(total, 1),
                   source=source, report_source=source, status="done", report_check=check)
        self.events.update(ev["id"], **upd)
        ev.update(upd)
        log.info("event %s %s/%s -> %s (%.1f s)", ev["id"], fault, prio, source, total / 1000)
        self._notify_event(ev)

    @staticmethod
    def _template(row, result, evidence, cons):
        if cons["consistency"] == "mismatch":
            return evidence_report(row, result, evidence, cons["missing_signs"])
        return template_report(row, result)

    def _notify_event(self, ev):
        e = {k: v for k, v in ev.items() if k != "reading"}
        e["latency_ms"] = ev.get("total_ms")
        msg = {"type": "event", "event": e}
        for fn in list(self.listeners):
            try:
                fn(msg)
            except Exception:
                log.exception("listener failed")

    def wait_idle(self, timeout=600):
        """Block until queued LLM jobs are finished (used by demo/tests)."""
        t_end = time.time() + timeout
        while (not self._jobs.empty() or any(e["status"] == "generating" for e in self.events.list(20))) \
                and time.time() < t_end:
            time.sleep(0.2)

    def reset_window(self):
        self.window.clear(); self._probs.clear(); self._pprobs.clear()
