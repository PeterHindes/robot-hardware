// ============================================================================
// Robot Hardware Hub Firmware for Arduino UNO R4 Minima / Nano v3.0
// Supports interactive serial commands, real-time telemetry, and direct
// 74HC595 + hardware PWM drive for the HW-130 (L293D v1) motor shield.
// Note: Drives shift register directly (no AVR-only libraries) for UNO R4.
// ============================================================================

#ifndef FW_VERSION
#define FW_VERSION "2.0.0"
#endif

#ifndef DEFAULT_BLINK_MS
#define DEFAULT_BLINK_MS 500
#endif

static const uint8_t BOARD_LED_PIN = LED_BUILTIN; // Pin 13 on Nano v3.0 & UNO R4 Minima

// HW-130 (L293D Motor Shield v1) 74HC595 shift register & PWM pins
static const uint8_t MOTOR_LATCH  = 12; // 74HC595 ST_CP (latch)
static const uint8_t MOTOR_CLK    = 4;  // 74HC595 SH_CP (clock)
static const uint8_t MOTOR_ENABLE = 7;  // 74HC595 OE (active LOW)
static const uint8_t MOTOR_DATA   = 8;  // 74HC595 DS (serial data)

static const uint8_t M1_PWM = 11;
static const uint8_t M2_PWM = 3;

static const uint8_t MOTOR1_A = 2;
static const uint8_t MOTOR1_B = 3;
static const uint8_t MOTOR2_A = 1;
static const uint8_t MOTOR2_B = 4;

static const uint8_t DEFAULT_DRIVE_SPEED       = 200;
static const unsigned long DEFAULT_WATCHDOG_MS = 650;
static const unsigned long MIN_WATCHDOG_MS     = 100;
static const unsigned long MAX_WATCHDOG_MS     = 5000;
static const unsigned long REVERSE_DEADTIME_MS = 50;

enum LedMode {
  MODE_BLINK = 0,
  MODE_MANUAL = 1
};

enum MotorDirection {
  RELEASE_STOP = 0,
  FORWARD = 1,
  BACKWARD = 2
};

struct MotorChannel {
  uint8_t id;
  uint8_t bitA;
  uint8_t bitB;
  uint8_t pwmPin;
  int targetSpeed;
  MotorDirection hwDir;
  bool deadtimeActive;
  unsigned long deadtimeUntilMs;
};

static LedMode currentMode = MODE_BLINK;
static unsigned long blinkIntervalMs = DEFAULT_BLINK_MS;
static unsigned long lastBlinkMs = 0;
static bool ledState = false;

static bool streamEnabled = false;
static unsigned long streamIntervalMs = 250;
static unsigned long lastStreamMs = 0;

static uint8_t latchState = 0;
static MotorChannel motor1 = {1, MOTOR1_A, MOTOR1_B, M1_PWM, 0, RELEASE_STOP, false, 0};
static MotorChannel motor2 = {2, MOTOR2_A, MOTOR2_B, M2_PWM, 0, RELEASE_STOP, false, 0};

static bool driveActive = false;
static unsigned long lastDriveCmdMs = 0;
static unsigned long driveWatchdogMs = DEFAULT_WATCHDOG_MS;

static String inputBuffer = "";

void updateShiftRegister() {
  digitalWrite(MOTOR_LATCH, LOW);
  shiftOut(MOTOR_DATA, MOTOR_CLK, MSBFIRST, latchState);
  digitalWrite(MOTOR_LATCH, HIGH);
}

void setBit(uint8_t bit, bool high) {
  if (high) latchState |= (1 << bit);
  else      latchState &= ~(1 << bit);
}

void applyMotorHardware(const MotorChannel& ch, MotorDirection dir, uint8_t speed) {
  if (dir == RELEASE_STOP || speed == 0) {
    analogWrite(ch.pwmPin, 0);
    setBit(ch.bitA, false);
    setBit(ch.bitB, false);
    updateShiftRegister();
    return;
  }
  setBit(ch.bitA, dir == FORWARD);
  setBit(ch.bitB, dir == BACKWARD);
  updateShiftRegister();
  analogWrite(ch.pwmPin, speed);
}

MotorDirection directionFromSpeed(int signedSpeed) {
  if (signedSpeed > 0) return FORWARD;
  if (signedSpeed < 0) return BACKWARD;
  return RELEASE_STOP;
}

void setMotorTarget(MotorChannel& ch, int signedSpeed) {
  if (signedSpeed > 255) signedSpeed = 255;
  if (signedSpeed < -255) signedSpeed = -255;

  ch.targetSpeed = signedSpeed;
  MotorDirection desiredDir = directionFromSpeed(signedSpeed);
  uint8_t speedMag = (uint8_t)(signedSpeed < 0 ? -signedSpeed : signedSpeed);

  if (desiredDir == RELEASE_STOP) {
    ch.deadtimeActive = false;
    ch.hwDir = RELEASE_STOP;
    applyMotorHardware(ch, RELEASE_STOP, 0);
    return;
  }

  bool isInstantReverse = (ch.hwDir == FORWARD && desiredDir == BACKWARD) ||
                          (ch.hwDir == BACKWARD && desiredDir == FORWARD);
  if (isInstantReverse) {
    applyMotorHardware(ch, RELEASE_STOP, 0);
    ch.hwDir = RELEASE_STOP;
    ch.deadtimeActive = true;
    ch.deadtimeUntilMs = millis() + REVERSE_DEADTIME_MS;
    return;
  }

  if (ch.deadtimeActive) {
    // Wait until reverse dead-time elapses; serviceMotors() will apply targetSpeed.
    return;
  }

  ch.hwDir = desiredDir;
  applyMotorHardware(ch, desiredDir, speedMag);
}

void serviceMotors(unsigned long now) {
  MotorChannel* channels[2] = {&motor1, &motor2};
  for (uint8_t i = 0; i < 2; i++) {
    MotorChannel& ch = *channels[i];
    if (ch.deadtimeActive && (long)(now - ch.deadtimeUntilMs) >= 0) {
      ch.deadtimeActive = false;
      MotorDirection desiredDir = directionFromSpeed(ch.targetSpeed);
      uint8_t speedMag = (uint8_t)(ch.targetSpeed < 0 ? -ch.targetSpeed : ch.targetSpeed);
      ch.hwDir = desiredDir;
      applyMotorHardware(ch, desiredDir, speedMag);
    }
  }
}

void printDriveJson(int m1, int m2, unsigned long ttl, const char* reason) {
  Serial.print(F("{\"type\":\"drive\",\"m1\":"));
  Serial.print(m1);
  Serial.print(F(",\"m2\":"));
  Serial.print(m2);
  if (reason != nullptr) {
    Serial.print(F(",\"reason\":\""));
    Serial.print(reason);
    Serial.print(F("\""));
  } else {
    Serial.print(F(",\"ttl\":"));
    Serial.print(ttl);
  }
  Serial.println(F("}"));
}

unsigned long clampWatchdogMs(long rawMs) {
  if (rawMs <= 0) return DEFAULT_WATCHDOG_MS;
  if ((unsigned long)rawMs < MIN_WATCHDOG_MS) return MIN_WATCHDOG_MS;
  if ((unsigned long)rawMs > MAX_WATCHDOG_MS) return MAX_WATCHDOG_MS;
  return (unsigned long)rawMs;
}

void setDriveTargets(int m1, int m2, long ttlRaw, const char* explicitStopReason) {
  if (m1 > 255) m1 = 255;
  if (m1 < -255) m1 = -255;
  if (m2 > 255) m2 = 255;
  if (m2 < -255) m2 = -255;

  bool changed = (m1 != motor1.targetSpeed) || (m2 != motor2.targetSpeed);
  setMotorTarget(motor1, m1);
  setMotorTarget(motor2, m2);

  if (m1 == 0 && m2 == 0) {
    driveActive = false;
    if (changed || explicitStopReason != nullptr) {
      printDriveJson(0, 0, 0, explicitStopReason != nullptr ? explicitStopReason : "stop");
    }
    return;
  }

  unsigned long ttl = clampWatchdogMs(ttlRaw);
  driveActive = true;
  lastDriveCmdMs = millis();
  driveWatchdogMs = ttl;
  if (changed) {
    printDriveJson(m1, m2, ttl, nullptr);
  }
}

int splitTokens(const String& str, String out[], int maxTokens) {
  int count = 0;
  int len = str.length();
  int i = 0;
  while (i < len && count < maxTokens) {
    while (i < len && str.charAt(i) == ' ') i++;
    if (i >= len) break;
    int start = i;
    while (i < len && str.charAt(i) != ' ') i++;
    out[count++] = str.substring(start, i);
  }
  return count;
}

void printStatusJson() {
  Serial.print(F("{\"type\":\"status\",\"fw\":\""));
  Serial.print(F(FW_VERSION));
#ifdef ARDUINO_UNOR4_MINIMA
  Serial.print(F("\",\"board\":\"Arduino UNO R4 Minima\",\"mode\":\""));
#else
  Serial.print(F("\",\"board\":\"Arduino Nano v3.0\",\"mode\":\""));
#endif
  Serial.print(currentMode == MODE_BLINK ? F("BLINK") : F("MANUAL"));
  Serial.print(F("\",\"led\":"));
  Serial.print(ledState ? 1 : 0);
  Serial.print(F(",\"blinkMs\":"));
  Serial.print(blinkIntervalMs);
  Serial.print(F(",\"stream\":"));
  Serial.print(streamEnabled ? 1 : 0);
  Serial.print(F(",\"uptimeMs\":"));
  Serial.print(millis());
  Serial.print(F(",\"a0\":"));
  Serial.print(analogRead(A0));
  Serial.print(F(",\"a1\":"));
  Serial.print(analogRead(A1));
  Serial.print(F(",\"a2\":"));
  Serial.print(analogRead(A2));
  Serial.print(F(",\"a3\":"));
  Serial.print(analogRead(A3));
  Serial.print(F(",\"m1\":"));
  Serial.print(motor1.targetSpeed);
  Serial.print(F(",\"m2\":"));
  Serial.print(motor2.targetSpeed);
  Serial.println(F("}"));
}

void handleCommand(String cmd) {
  cmd.trim();
  if (cmd.length() == 0) return;

  String upper = cmd;
  upper.toUpperCase();

  if (upper == "PING") {
    Serial.print(F("PONG fw="));
    Serial.print(F(FW_VERSION));
    Serial.print(F(" uptime="));
    Serial.println(millis());
  } else if (upper == "INFO" || upper == "STATUS") {
    printStatusJson();
  } else if (upper == "STOP") {
    setDriveTargets(0, 0, 0, "stop");
  } else if (upper.startsWith("DRIVE ")) {
    String tok[4];
    int n = splitTokens(upper, tok, 4);
    if (n >= 3) {
      int m1 = tok[1].toInt();
      int m2 = tok[2].toInt();
      long ttl = (n >= 4) ? tok[3].toInt() : (long)DEFAULT_WATCHDOG_MS;
      setDriveTargets(m1, m2, ttl, nullptr);
    } else {
      Serial.println(F("{\"type\":\"error\",\"msg\":\"Usage: DRIVE <m1> <m2> [ttl_ms]\"}"));
    }
  } else if (upper == "FWD" || upper.startsWith("FWD ")) {
    String tok[3];
    int n = splitTokens(upper, tok, 3);
    int spd = (n >= 2) ? tok[1].toInt() : DEFAULT_DRIVE_SPEED;
    if (spd < 0) spd = -spd;
    long ttl = (n >= 3) ? tok[2].toInt() : (long)DEFAULT_WATCHDOG_MS;
    setDriveTargets(spd, spd, ttl, nullptr);
  } else if (upper == "BACK" || upper.startsWith("BACK ")) {
    String tok[3];
    int n = splitTokens(upper, tok, 3);
    int spd = (n >= 2) ? tok[1].toInt() : DEFAULT_DRIVE_SPEED;
    if (spd < 0) spd = -spd;
    long ttl = (n >= 3) ? tok[2].toInt() : (long)DEFAULT_WATCHDOG_MS;
    setDriveTargets(-spd, -spd, ttl, nullptr);
  } else if (upper == "LEFT" || upper.startsWith("LEFT ")) {
    String tok[3];
    int n = splitTokens(upper, tok, 3);
    int spd = (n >= 2) ? tok[1].toInt() : DEFAULT_DRIVE_SPEED;
    if (spd < 0) spd = -spd;
    long ttl = (n >= 3) ? tok[2].toInt() : (long)DEFAULT_WATCHDOG_MS;
    setDriveTargets(-spd, spd, ttl, nullptr);
  } else if (upper == "RIGHT" || upper.startsWith("RIGHT ")) {
    String tok[3];
    int n = splitTokens(upper, tok, 3);
    int spd = (n >= 2) ? tok[1].toInt() : DEFAULT_DRIVE_SPEED;
    if (spd < 0) spd = -spd;
    long ttl = (n >= 3) ? tok[2].toInt() : (long)DEFAULT_WATCHDOG_MS;
    setDriveTargets(spd, -spd, ttl, nullptr);
  } else if (upper.startsWith("MOTOR ")) {
    String tok[4];
    int n = splitTokens(upper, tok, 4);
    if (n >= 3) {
      int ch = tok[1].toInt();
      int spd = tok[2].toInt();
      long ttl = (n >= 4) ? tok[3].toInt() : (long)DEFAULT_WATCHDOG_MS;
      if (ch == 1) {
        setDriveTargets(spd, motor2.targetSpeed, ttl, nullptr);
      } else if (ch == 2) {
        setDriveTargets(motor1.targetSpeed, spd, ttl, nullptr);
      } else {
        Serial.println(F("{\"type\":\"error\",\"msg\":\"MOTOR channel must be 1 or 2\"}"));
      }
    } else {
      Serial.println(F("{\"type\":\"error\",\"msg\":\"Usage: MOTOR <1|2> <signed_speed> [ttl_ms]\"}"));
    }
  } else if (upper == "LED ON") {
    currentMode = MODE_MANUAL;
    ledState = true;
    digitalWrite(BOARD_LED_PIN, HIGH);
    printStatusJson();
  } else if (upper == "LED OFF") {
    currentMode = MODE_MANUAL;
    ledState = false;
    digitalWrite(BOARD_LED_PIN, LOW);
    printStatusJson();
  } else if (upper == "LED TOGGLE") {
    currentMode = MODE_MANUAL;
    ledState = !ledState;
    digitalWrite(BOARD_LED_PIN, ledState ? HIGH : LOW);
    printStatusJson();
  } else if (upper.startsWith("BLINK ")) {
    long ms = upper.substring(6).toInt();
    if (ms >= 25 && ms <= 10000) {
      blinkIntervalMs = (unsigned long)ms;
      currentMode = MODE_BLINK;
      printStatusJson();
    } else {
      Serial.println(F("{\"type\":\"error\",\"msg\":\"BLINK interval must be 25..10000 ms\"}"));
    }
  } else if (upper == "STREAM ON") {
    streamEnabled = true;
    printStatusJson();
  } else if (upper == "STREAM OFF") {
    streamEnabled = false;
    printStatusJson();
  } else if (upper.startsWith("PWM ")) {
    int firstSpace = upper.indexOf(' ', 4);
    if (firstSpace > 4) {
      int pin = upper.substring(4, firstSpace).toInt();
      int val = upper.substring(firstSpace + 1).toInt();
      if (pin >= 2 && pin <= 13 && val >= 0 && val <= 255) {
        if (pin == BOARD_LED_PIN) currentMode = MODE_MANUAL;
        pinMode(pin, OUTPUT);
        analogWrite(pin, val);
        Serial.print(F("{\"type\":\"ack\",\"cmd\":\"PWM\",\"pin\":"));
        Serial.print(pin);
        Serial.print(F(",\"val\":"));
        Serial.print(val);
        Serial.println(F("}"));
      }
    }
  } else if (upper.startsWith("PIN ")) {
    int firstSpace = upper.indexOf(' ', 4);
    if (firstSpace > 4) {
      int pin = upper.substring(4, firstSpace).toInt();
      String action = upper.substring(firstSpace + 1);
      action.trim();
      if (pin >= 2 && pin <= 13) {
        if (action == "HIGH" || action == "1") {
          if (pin == BOARD_LED_PIN) {
            currentMode = MODE_MANUAL;
            ledState = true;
          }
          pinMode(pin, OUTPUT);
          digitalWrite(pin, HIGH);
          printStatusJson();
        } else if (action == "LOW" || action == "0") {
          if (pin == BOARD_LED_PIN) {
            currentMode = MODE_MANUAL;
            ledState = false;
          }
          pinMode(pin, OUTPUT);
          digitalWrite(pin, LOW);
          printStatusJson();
        } else if (action == "READ") {
          pinMode(pin, INPUT_PULLUP);
          int v = digitalRead(pin);
          Serial.print(F("{\"type\":\"pin\",\"pin\":"));
          Serial.print(pin);
          Serial.print(F(",\"val\":"));
          Serial.print(v);
          Serial.println(F("}"));
        }
      }
    }
  } else if (upper == "HELP") {
    Serial.println(F("Commands: PING | INFO | STOP | DRIVE <m1> <m2> [ttl_ms] | FWD/BACK/LEFT/RIGHT [speed] [ttl] | MOTOR <1|2> <speed> [ttl] | LED ON/OFF/TOGGLE | BLINK <ms> | STREAM ON/OFF | PIN <2-13> <HIGH|LOW|READ> | PWM <pin> <0-255>"));
  } else {
    Serial.print(F("{\"type\":\"echo\",\"cmd\":\""));
    Serial.print(cmd);
    Serial.println(F("\"}"));
  }
}

void setup() {
  pinMode(BOARD_LED_PIN, OUTPUT);
  digitalWrite(BOARD_LED_PIN, LOW);

  pinMode(MOTOR_LATCH, OUTPUT);
  pinMode(MOTOR_CLK, OUTPUT);
  pinMode(MOTOR_ENABLE, OUTPUT);
  pinMode(MOTOR_DATA, OUTPUT);
  pinMode(M1_PWM, OUTPUT);
  pinMode(M2_PWM, OUTPUT);

  digitalWrite(MOTOR_ENABLE, HIGH);
  analogWrite(M1_PWM, 0);
  analogWrite(M2_PWM, 0);
  latchState = 0;
  updateShiftRegister();
  digitalWrite(MOTOR_ENABLE, LOW);

  Serial.begin(115200);
  inputBuffer.reserve(64);
  delay(50);
  printStatusJson();
}

void loop() {
  unsigned long now = millis();

  serviceMotors(now);

  if (driveActive && (now - lastDriveCmdMs >= driveWatchdogMs)) {
    setDriveTargets(0, 0, 0, "watchdog");
  }

  if (currentMode == MODE_BLINK && (now - lastBlinkMs >= blinkIntervalMs)) {
    lastBlinkMs = now;
    ledState = !ledState;
    digitalWrite(BOARD_LED_PIN, ledState ? HIGH : LOW);
  }

  if (streamEnabled && (now - lastStreamMs >= streamIntervalMs)) {
    lastStreamMs = now;
    printStatusJson();
  }

  while (Serial.available() > 0) {
    char c = (char)Serial.read();
    if (c == '\n' || c == '\r') {
      if (inputBuffer.length() > 0) {
        handleCommand(inputBuffer);
        inputBuffer = "";
      }
    } else if (inputBuffer.length() < 60) {
      inputBuffer += c;
    }
  }
}
