"""ESP32 JSON protocol, cell mapping, reconnect logic and the raw serial-log ring buffer."""
import threading

import serial as pyserial

import config as C
from api.cells import map_reading
from ingest.serial_reader import SerialLog, SerialSource, classify_line, json_data_to_row

DATA = ('{"type":"data","t_s":12,"T":[26.1,31.4,25.9],"V":[3.701,3.598,3.702],"swell_pct":4.5,'
        '"hiss_s":2,"status":"SUSPICIOUS","pack_on":true,"fan_on":true}')


def test_data_line_maps_to_internal_fields():
    c = classify_line(DATA + "\r\n")
    assert c["kind"] == "data"
    r = c["row"]
    assert (r["t_s"], r["T1"], r["T2"], r["T3"]) == (12, 26.1, 31.4, 25.9)
    assert (r["V1"], r["V2"], r["V3"]) == (3.701, 3.598, 3.702)
    assert r["swell_pct"] == 4.5 and r["hiss_s"] == 2
    assert r["status"] == "SUSPICIOUS" and r["packOn"] == 1 and r["fan_on"] == 1
    assert r["fan_detected"] is None
    for v in ("true", "false"):
        assert classify_line(DATA[:-1] + f',"fan_detected":{v}}}')["row"]["fan_detected"] is (v == "true")


def test_info_result_boot_and_broken_lines():
    assert classify_line('{"type":"info","msg":"DS18B20 sensors found: 3"}') == \
        {"kind": "info", "msg": "DS18B20 sensors found: 3"}
    res = classify_line('{"type":"result","suspicious_s":10,"critical_s":29,"old_alarm_s":251,"early_warning_s":241}')
    assert res["kind"] == "result" and res["result"]["early_warning_s"] == 241
    for junk in ("ets Jul 29 2019 12:21:46", "rst:0x1 (POWERON_RESET),boot:0x13", "load:0x3fff0030,len:1344",
                 "", '{"type":"data","t_s":12,"T":[26.1,26', '{"type":"data","T":[1,2]}', "{not json", "[1,2,3]",
                 '{"type":"mystery"}'):
        assert classify_line(junk)["kind"] == "noise", junk


def test_csv_fallback_still_works():
    line = "5,25.0,26.0,25.5,3.70,3.69,3.71,0.0,0,0,0,0,0,NORMAL,0,1"
    c = classify_line(line)
    assert c["kind"] == "csv" and c["row"]["T2"] == 26.0 and c["row"]["packOn"] == 1


def test_cell_mapping_t1_goes_to_m6():
    r = json_data_to_row(__import__("json").loads(DATA))
    m = map_reading(r)
    mods = m["modules"]
    assert mods["M5"]["T"] == 26.1 and mods["M6"]["T"] == 31.4 and mods["M7"]["T"] == 25.9   # T[1] -> M6
    assert mods["M5"]["V"] == 3.701 and mods["M6"]["V"] == 3.598 and mods["M7"]["V"] == 3.702
    assert mods["M6"]["swell_pct"] == 4.5 and mods["M5"]["swell_pct"] is None and mods["M7"]["swell_pct"] is None
    for k in ("M1", "M2", "M3", "M4", "M8"):
        assert mods[k] == {"module": k, "live": False, "cell": None}       # no fake numbers
    assert m["pack"] == {"hiss_s": 2, "status": "SUSPICIOUS", "pack_on": True, "fan_on": True, "fan_detected": None}


class FakePort:
    def __init__(self, lines, fail_after=False):
        self.lines, self.fail_after = list(lines), fail_after

    def readline(self):
        if self.lines:
            return self.lines.pop(0)
        if self.fail_after:
            raise pyserial.SerialException("device disconnected")
        return b""

    def close(self):
        pass


def test_reconnect_after_unplug_and_derived_columns():
    log = SerialLog()
    opens = {"n": 0}
    states = []
    stop = threading.Event()

    def opener(port, baud):
        opens["n"] += 1
        if opens["n"] == 1:
            raise pyserial.SerialException("could not open port 'COM5'")      # not plugged in yet
        if opens["n"] == 2:   # boot noise, a half line split over two reads, then the cable is pulled
            return FakePort([b"ets Jul 29 2019\r\n", b'{"type":"info","msg":"hi"}\r\n',
                             DATA[:30].encode(), DATA[30:].encode() + b"\r\n"], fail_after=True)
        return FakePort([DATA.replace('"t_s":12', '"t_s":13').encode() + b"\n"])

    src = SerialSource("COM5", serial_log=log, opener=opener, reconnect_s=0.01)
    src.state_listeners.append(states.append)
    rows = []
    for row in src.rows(stop):
        rows.append(row)
        if len(rows) == 2:
            stop.set()
    assert [r["t_s"] for r in rows] == [12, 13]
    assert opens["n"] == 3
    assert states[:3] == [True, False, True]          # first failure is already "disconnected" (initial state)
    assert "device disconnected" in (src.last_error or "") or src.connected is False
    for k in ("S1", "S2", "S3", "total", "oldAlarm"):
        assert k in rows[0]                           # recomputed for the classifier features
    kinds = [e["kind"] for e in log.tail()]
    assert kinds == ["noise", "info", "data", "data"]
    assert log.tail()[0]["line"] == "ets Jul 29 2019"


def test_serial_log_ring_buffer():
    log = SerialLog(maxlen=C.SERIAL_LOG_LINES)
    got = []
    log.listeners.append(got.append)
    for i in range(C.SERIAL_LOG_LINES + 120):
        log.add(f"line {i}\n")
    tail = log.tail(10_000)
    assert len(tail) == C.SERIAL_LOG_LINES == 500
    assert tail[0]["line"] == "line 120" and tail[-1]["line"] == f"line {C.SERIAL_LOG_LINES + 119}"
    assert [e["line"] for e in log.tail(3)] == ["line 617", "line 618", "line 619"]
    assert len(got) == 620 and all("ts" in e and "seq" in e for e in tail)


def test_rows_keep_receive_time_when_consumer_is_slow():
    """Lines are stamped when read, not when processed: a slow consumer must not bunch timestamps."""
    import time as _t
    lines = [DATA.replace('"t_s":12', f'"t_s":{i}').encode() + b"\n" for i in range(5)]

    class SlowPort(FakePort):
        def readline(self):
            _t.sleep(0.05)                   # ESP32 sends a line every 50 ms
            return super().readline()

    stop = threading.Event()
    src = SerialSource("COM5", opener=lambda p, b: SlowPort(lines), reconnect_s=0.01)
    rows = []
    for row in src.rows(stop):
        _t.sleep(0.2)                        # consumer is 4x slower than the ESP32
        rows.append(row)
        if len(rows) == 5:
            stop.set()
    assert [r["t_s"] for r in rows] == [0, 1, 2, 3, 4]        # exactly one row per data line
    seqs = [r["rx_seq"] for r in rows]
    assert seqs == sorted(set(seqs))
    gaps = [b["rx_ts"] - a["rx_ts"] for a, b in zip(rows, rows[1:])]
    assert all(0.03 <= g <= 0.12 for g in gaps), gaps          # the ESP32's 50 ms spacing, not the consumer's 200 ms
