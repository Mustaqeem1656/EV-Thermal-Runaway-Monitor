/*
  EV Battery Thermal Runaway Early-Warning Monitor  -  firmware v3
  Board : ESP32 Dev Module (classic ESP32-WROOM-32), Serial Monitor 115200 baud, "No line ending"

  Hardware (v3):
    DS18B20 x3 (parallel) ... DATA -> GPIO 4 (one 4.7k pull-up to 3V3)
    Pots x3 (cell voltage) .. middle pins -> GPIO 34 / 35 / 32
    Flex sensor (cell 2) .... leg 1 -> 3V3, leg 2 -> GPIO 39 (VN), 47k from GPIO 39 to GND
                              (resting value < 100 at start-up = not fitted: swelling 0, only via 'w')
    INMP441 I2S mic ......... SCK -> GPIO 26, WS -> GPIO 25, SD -> GPIO 33, L/R -> GND, VDD -> 3V3
                              (also checks that the fan can be heard when it is switched on)
    2-ch relay module ....... IN1 -> GPIO 18 (heater / "pack"), IN2 -> GPIO 19 (fan, 12 V adapter), VCC -> VIN (5 V)
    BOOT button (GPIO 0) .... reset after CRITICAL
  No OLED, buzzer or LEDs.

  Libraries: OneWire, DallasTemperature  (Tools > Manage Libraries)

  Settings (top of the code):
    FLEX_GAIN = 6.0           swell_pct = |raw - restFlex| / 4095 * 100 * FLEX_GAIN  (below 0.5 % = noise)
    FLEX_WARN / FLEX_CRIT     25 % -> +1 point, 50 % -> +2 points (fan on); cell 2 only
    FAN_DETECT_FACTOR = 1.25  fan "heard" when the mic level with the fan on >= resting level x this
                              (checked at start-up and every ~3 s while the fan is on)

  Output: one JSON object per line (newline-delimited JSON), e.g.
    {"type":"data","t_s":12,"T":[26.1,26.4,25.9],"V":[3.701,3.698,3.702],"swell_pct":0.0,"hiss_s":0,
     "status":"SUSPICIOUS","pack_on":true,"fan_on":true,"fan_detected":true}
  fan_detected: true / false, or null before the first fan test.
  Other lines: {"type":"info","msg":"..."} and {"type":"result",...}

  Serial commands:
    s  start stopwatch          f  fake heat + voltage drop on cell 2 (also starts stopwatch)
    w  fake swelling on/off     a  fake hiss on/off
    x  stop all fake faults     c  compare mode on/off (new method only warns, cut at old 55 C limit)
    k  re-learn resting sound + flex values
    r  reset after CRITICAL (same as BOOT button)
*/

#include <stdarg.h>
#include <OneWire.h>
#include <DallasTemperature.h>
#include <ESP_I2S.h>   // built into ESP32 Arduino core 3.x (do not use the old driver/i2s.h: it conflicts with analogRead)

// ---------------- pins ----------------
const int PIN_ONEWIRE   = 4;
const int PIN_POT[3]    = {34, 35, 32};
const int PIN_FLEX      = 39;
const int PIN_I2S_SCK   = 26;
const int PIN_I2S_WS    = 25;
const int PIN_I2S_SD    = 33;
const int PIN_RELAY_PACK = 18;   // CH1: heater circuit = "pack connected"
const int PIN_RELAY_FAN  = 19;   // CH2: fan
const int PIN_BOOT       = 0;

// Most 2-channel relay modules switch ON when IN is LOW. If yours is the opposite, set this to false.
const bool RELAY_ACTIVE_LOW = true;

// ---------------- tunable settings ----------------
float MIC_LOUD_FACTOR = 3.0;   // "loud" = louder than this x resting level (raise to 4-5 in a noisy room)
float FLEX_WARN = 25.0;        // swell % for +1 (no fan on its own)
float FLEX_CRIT = 50.0;        // swell % for +2 -> SUSPICIOUS, fan on
float FLEX_GAIN = 6.0;         // swell % = |raw - rest| / 4095 * 100 * FLEX_GAIN
float FAN_DETECT_FACTOR = 1.25;  // fan heard when its mic level >= resting level x this
const float HISS_FRACTION = 0.6;   // a second counts as hiss when >= 60 % of it is loud
const float T_ACTIVE      = 30.0;  // temperature checks only count once a cell is above this (no warnings at room temp)
const float T_CUT_ABS     = 60.0;  // safety backup: always cut above this
const float T_RESET_MAX   = 45.0;  // all cells must be below this to reset after CRITICAL
const float T_OLD_ALARM   = 55.0;  // the "old" limit-only alarm

// Cell voltage scaling: pot 0..4095 -> 2.8..4.6 V, so the middle of the knob is about 3.7 V
const float V_MIN = 2.8, V_SPAN = 1.8;

// ---------------- I2S microphone ----------------
I2SClass mic;
const int SAMPLE_RATE = 16000;
const int CHUNK = 800;           // 50 ms of audio per chunk
int32_t audioBuf[CHUNK];

// ---------------- state ----------------
OneWire oneWire(PIN_ONEWIRE);
DallasTemperature ds(&oneWire);
DeviceAddress addr[3];
int sensorCount = 0;

const int HIST = 11;             // 10 s of history + now
float tHist[3][HIST], vHist[3][HIST];
int histFill = 0;

float T[3], V[3];
float restRms = 1, fanRms = 1;
int   restFlex = 0;
bool  flexEnabled = true;
float swellPct = 0;
int   hissSeconds = 0;
int   loudChunks = 0, totalChunks = 0;

bool fakeHeat = false, fakeSwell = false, fakeHiss = false;
float fakeHeatOffset = 0, fakeVDrop = 0, fakeSwellLevel = 0;

bool critLatched = false;
bool compareMode = false;
bool oldAlarmLatched = false;
bool packOn = true;
bool fanOn = false;
int  fanDetected = -1;           // -1 = not tested yet (null), 0 = not heard, 1 = heard
double fanQuietSum = 0;          // RMS of non-loud mic chunks while the fan is on
int  fanQuietN = 0;

unsigned long bootMs, nextTick;
// stopwatch
bool swRunning = false;
unsigned long swStart = 0;
long tSusp = -1, tCrit = -1, tOld = -1;
bool resultPrinted = false;

// ---------------- helpers ----------------
// Every line printed is one JSON object (newline-delimited JSON).
//   {"type":"info", ...}    status messages
//   {"type":"data", ...}    one reading per second
//   {"type":"result", ...}  compare-mode result
void info(const char* fmt, ...) {
  char msg[200];
  va_list ap; va_start(ap, fmt); vsnprintf(msg, sizeof(msg), fmt, ap); va_end(ap);
  for (char* p = msg; *p; p++) if (*p == '"') *p = '\'';   // keep the JSON valid
  Serial.printf("{\"type\":\"info\",\"msg\":\"%s\"}\n", msg);
}

void relayWrite(int pin, bool on) {
  digitalWrite(pin, (on ^ RELAY_ACTIVE_LOW) ? HIGH : LOW);
}

void setupI2S() {
  mic.setPins(PIN_I2S_SCK, PIN_I2S_WS, -1, PIN_I2S_SD);   // bclk, ws, dout (unused), din
  if (!mic.begin(I2S_MODE_STD, SAMPLE_RATE, I2S_DATA_BIT_WIDTH_32BIT, I2S_SLOT_MODE_MONO, I2S_STD_SLOT_LEFT)) {
    info("ERROR: I2S mic failed to start - check SCK/WS/SD wiring");
  }
}

// Reads ~50 ms of audio and returns its RMS level (DC removed)
float readMicChunk() {
  size_t bytesRead = mic.readBytes((char*)audioBuf, sizeof(audioBuf));
  int n = bytesRead / 4;
  if (n <= 0) return 0;
  double mean = 0;
  for (int i = 0; i < n; i++) mean += (audioBuf[i] >> 8);   // INMP441 gives 24-bit data in 32-bit frames
  mean /= n;
  double acc = 0;
  for (int i = 0; i < n; i++) {
    double s = (audioBuf[i] >> 8) - mean;
    acc += s * s;
  }
  return sqrt(acc / n);
}

float averageMic(unsigned long ms) {
  unsigned long end = millis() + ms;
  double sum = 0; int k = 0;
  while (millis() < end) { sum += readMicChunk(); k++; }
  return k ? sum / k : 1;
}

int readFlexRaw() {
  long s = 0;
  for (int i = 0; i < 16; i++) s += analogRead(PIN_FLEX);
  return s / 16;
}

void learnResting() {
  info("Learning resting sound + flex... keep quiet and flat (3 s)");
  relayWrite(PIN_RELAY_FAN, false);
  delay(300);
  averageMic(300);                       // discard start-up samples
  restRms = max(1.0f, averageMic(2000));
  restFlex = readFlexRaw();
  flexEnabled = restFlex >= 100;         // below 100 -> flex sensor not fitted
  // learn the fan's own noise so the fan turning on is never mistaken for a hiss
  relayWrite(PIN_RELAY_FAN, true);
  delay(1200);
  fanRms = max(restRms, averageMic(1500));
  relayWrite(PIN_RELAY_FAN, fanOn);
  fanDetected = fanRms >= restRms * FAN_DETECT_FACTOR ? 1 : 0;
  fanQuietSum = 0; fanQuietN = 0;
  info("Resting mic level = %.0f  with fan = %.0f  resting flex = %d", restRms, fanRms, restFlex);
  if (!flexEnabled) info("Flex sensor not fitted (resting value below 100): swelling 0, only via 'w'");
  if (fanDetected) info("Fan detected at start-up (heard by mic)");
  else info("WARNING: fan NOT detected at start-up - check 12 V adapter, relay CH2 and fan wiring");
}

int pointsRise(float cPerMin) { return cPerMin >= 5 ? 2 : (cPerMin >= 2 ? 1 : 0); }
int pointsVFall(float dv)     { return dv >= 0.15 ? 2 : (dv >= 0.05 ? 1 : 0); }
int pointsNeigh(float d)      { return d >= 6 ? 2 : (d >= 3 ? 1 : 0); }
int pointsAbs(float t)        { return t >= 55 ? 4 : (t >= 45 ? 1 : 0); }
int pointsSwell(float p)      { return p >= FLEX_CRIT ? 2 : (p >= FLEX_WARN ? 1 : 0); }
int pointsHiss(int s)         { return s >= 3 ? 2 : (s >= 1 ? 1 : 0); }

void resetAfterCritical() {
  float maxT = max(T[0], max(T[1], T[2]));
  if (maxT < T_RESET_MAX) {
    critLatched = false;
    oldAlarmLatched = false;
    info("Reset OK - back to NORMAL, pack reconnected");
  } else {
    info("Reset refused: hottest cell is %.1f C (must be below %.0f C)", maxT, T_RESET_MAX);
  }
}

void startStopwatch() {
  swRunning = true; swStart = millis();
  tSusp = tCrit = tOld = -1; resultPrinted = false;
  info("Stopwatch started");
}

void handleSerial() {
  while (Serial.available()) {
    char c = Serial.read();
    switch (c) {
      case 's': startStopwatch(); break;
      case 'f': fakeHeat = true; fakeHeatOffset = 0; fakeVDrop = 0; startStopwatch();
                info("Fake heat + voltage drop on cell 2"); break;
      case 'w': fakeSwell = !fakeSwell; info("Fake swelling %s", fakeSwell ? "ON" : "OFF"); break;
      case 'a': fakeHiss = !fakeHiss;  info("Fake hiss %s", fakeHiss ? "ON" : "OFF"); break;
      case 'x': fakeHeat = fakeSwell = fakeHiss = false; fakeHeatOffset = fakeVDrop = fakeSwellLevel = 0;
                info("All fake faults stopped"); break;
      case 'c': compareMode = !compareMode; info("Compare mode %s", compareMode ? "ON" : "OFF"); break;
      case 'k': learnResting(); break;
      case 'r': resetAfterCritical(); break;
      default: break;
    }
  }
}

// ---------------- setup ----------------
void setup() {
  Serial.begin(115200);
  delay(300);
  pinMode(PIN_RELAY_PACK, OUTPUT);
  pinMode(PIN_RELAY_FAN, OUTPUT);
  relayWrite(PIN_RELAY_PACK, true);   // pack connected
  relayWrite(PIN_RELAY_FAN, false);
  pinMode(PIN_BOOT, INPUT_PULLUP);
  analogReadResolution(12);
  analogSetAttenuation(ADC_11db);     // 0..3.3 V range

  ds.begin();
  sensorCount = min(3, (int)ds.getDeviceCount());
  info("DS18B20 sensors found: %d", sensorCount);
  for (int i = 0; i < sensorCount; i++) {
    ds.getAddress(addr[i], i);
    ds.setResolution(addr[i], 11);
  }
  if (sensorCount < 3) info("WARNING: expected 3 probes - check wiring and the 4.7k pull-up");
  ds.setWaitForConversion(false);
  ds.requestTemperatures();

  setupI2S();
  delay(500);
  learnResting();

  bootMs = millis();
  nextTick = millis() + 1000;
}

// ---------------- main loop ----------------
void loop() {
  handleSerial();
  if (digitalRead(PIN_BOOT) == LOW) { resetAfterCritical(); delay(400); }

  // between ticks: listen to the microphone in 50 ms chunks
  if ((long)(millis() - nextTick) < 0) {
    float rms = readMicChunk();
    float base = fanOn ? fanRms : restRms;
    bool loud = rms > MIC_LOUD_FACTOR * base;
    if (loud) loudChunks++;
    totalChunks++;
    // fan check: average the non-loud chunks while the fan is on, decide every ~3 s (60 chunks)
    if (!fanOn) { fanQuietSum = 0; fanQuietN = 0; }
    else if (!loud) {
      fanQuietSum += rms; fanQuietN++;
      if (fanQuietN >= 60) {
        int heard = (fanQuietSum / fanQuietN) >= restRms * FAN_DETECT_FACTOR ? 1 : 0;
        if (heard != fanDetected) {
          if (heard) info("Fan detected (heard by mic)");
          else info("WARNING: fan is switched on but NOT detected - check 12 V adapter and fan wiring");
        }
        fanDetected = heard;
        fanQuietSum = 0; fanQuietN = 0;
      }
    }
    return;
  }
  nextTick += 1000;

  // ---- 1. read sensors ----
  for (int i = 0; i < 3; i++) {
    float t = (i < sensorCount) ? ds.getTempC(addr[i]) : 25.0;
    if (t < -50 || t > 125) t = T[i];   // ignore a bad read (-127 = disconnected)
    T[i] = t;
  }
  ds.requestTemperatures();             // ready by the next tick

  for (int i = 0; i < 3; i++) {
    long s = 0;
    for (int k = 0; k < 16; k++) s += analogRead(PIN_POT[i]);
    V[i] = V_MIN + (s / 16.0) / 4095.0 * V_SPAN;
  }

  // fake faults (cell 2 = index 1)
  if (fakeHeat) {
    fakeHeatOffset += 0.12;                          // about 7 C per minute
    fakeVDrop = min(0.35f, fakeVDrop + 0.02f);
    T[1] += fakeHeatOffset;
    V[1] -= fakeVDrop;
  }
  if (fakeSwell) fakeSwellLevel = min(30.0f, fakeSwellLevel + 3.0f);
  else           fakeSwellLevel = max(0.0f, fakeSwellLevel - 5.0f);

  // swelling from the flex sensor
  float realSwell = 0;
  if (flexEnabled) {
    realSwell = fabs((float)readFlexRaw() - restFlex) / 4095.0 * 100.0 * FLEX_GAIN;
    if (realSwell < 0.5) realSwell = 0;              // ignore noise
  }
  swellPct = max(realSwell, fakeSwellLevel);

  // hiss: this second counts if >= 60 % of it was loud
  bool hissThisSecond = fakeHiss || (totalChunks > 0 && (float)loudChunks / totalChunks >= HISS_FRACTION);
  hissSeconds = hissThisSecond ? hissSeconds + 1 : 0;
  loudChunks = totalChunks = 0;

  // ---- 2. history for the speed checks ----
  for (int i = 0; i < 3; i++) {
    for (int k = HIST - 1; k > 0; k--) { tHist[i][k] = tHist[i][k - 1]; vHist[i][k] = vHist[i][k - 1]; }
    tHist[i][0] = T[i]; vHist[i][0] = V[i];
  }
  if (histFill < HIST) histFill++;
  int back = histFill - 1;                           // up to 10 s back

  // ---- 3. score each cell ----
  int S[3];
  for (int i = 0; i < 3; i++) {
    float rise = back > 0 ? (tHist[i][0] - tHist[i][back]) * (60.0 / back) : 0;   // C per minute
    float vfall = back > 0 ? (vHist[i][back] - vHist[i][0]) : 0;
    float others = 0;
    for (int j = 0; j < 3; j++) if (j != i) others += T[j];
    float neigh = T[i] - others / 2.0;
    int tempPts = (T[i] >= T_ACTIVE) ? pointsRise(rise) + pointsNeigh(neigh) : 0;   // ignore small changes at room temperature
    S[i] = tempPts + pointsVFall(vfall) + pointsAbs(T[i]);
    if (i == 1) S[i] += pointsSwell(swellPct);       // the flex sensor sits on cell 2
  }
  int worst = max(S[0], max(S[1], S[2]));
  int total = worst + pointsHiss(hissSeconds);
  float maxT = max(T[0], max(T[1], T[2]));

  // ---- 4. decide ----
  const char* status = total >= 4 ? "CRITICAL" : (total >= 2 ? "SUSPICIOUS" : "NORMAL");
  bool oldAlarm = maxT >= T_OLD_ALARM;
  if (oldAlarm) oldAlarmLatched = true;
  if (!compareMode && total >= 4) critLatched = true;
  if (critLatched) status = "CRITICAL";

  bool cut;
  if (compareMode) cut = oldAlarmLatched || maxT > T_CUT_ABS;       // old method decides the cut
  else             cut = critLatched || maxT > T_CUT_ABS;
  packOn = !cut;
  fanOn = (strcmp(status, "NORMAL") != 0) || !packOn;
  relayWrite(PIN_RELAY_PACK, packOn);
  relayWrite(PIN_RELAY_FAN, fanOn);

  // ---- 5. stopwatch / compare result ----
  if (swRunning) {
    long el = (millis() - swStart) / 1000;
    if (tSusp < 0 && total >= 2) tSusp = el;
    if (tCrit < 0 && total >= 4) tCrit = el;
    if (tOld  < 0 && oldAlarm)   tOld  = el;
    if (!resultPrinted && tOld >= 0 && tSusp >= 0) {
      Serial.printf("{\"type\":\"result\",\"suspicious_s\":%ld,\"critical_s\":%ld,\"old_alarm_s\":%ld,\"early_warning_s\":%ld}\n",
                    tSusp, tCrit, tOld, tOld - tSusp);
      resultPrinted = true;
    }
  }

  // ---- 6. JSON line ----
  Serial.printf("{\"type\":\"data\",\"t_s\":%lu,"
                "\"T\":[%.2f,%.2f,%.2f],\"V\":[%.3f,%.3f,%.3f],"
                "\"swell_pct\":%.1f,\"hiss_s\":%d,"
                "\"status\":\"%s\",\"pack_on\":%s,\"fan_on\":%s,\"fan_detected\":%s}\n",
                (millis() - bootMs) / 1000, T[0], T[1], T[2], V[0], V[1], V[2],
                swellPct, hissSeconds, status,
                packOn ? "true" : "false", fanOn ? "true" : "false",
                fanDetected < 0 ? "null" : (fanDetected ? "true" : "false"));
}
