#include <ESP32Servo.h>

// ================= 1. 引脚定义 =================
const int SERVO_PIN = 6;   // 17G 转向舵机 -> GPIO 6
const int ESC_PIN   = 7;   // 40A 无刷电调 -> GPIO 7
const int LED_PIN   = 48;  // 板载 WS2812 彩灯 -> GPIO 48

// ================= 2. 独立校准与安全参数 =================
const int STEERING_CENTER = 1500; // 转向舵机机械中位（微调跑偏只改这里）
const int STEERING_LEFT   = 2000; // 左转极限
const int STEERING_RIGHT  = 1000; // 右转极限

const int ESC_NEUTRAL     = 1500; // 电调停止中位（严禁与舵机中位混用）
const int ESC_FWD_MAX     = 1600; // 直行前进上限（2847电机室内安全限速）
const int ESC_FWD_TURN    = 1575; // 转弯前进时的低速油门（更稳防侧翻）
const int ESC_REV_MAX     = 1380; // 直行后退上限
const int ESC_REV_TURN    = 1400; // 转弯后退时的低速油门

// 电调倒车模式开关（根据你的 40A 电调说明书调整）
// true  = 前进/刹车/后退 模式（需触发一次刹车并回中后再倒车）
// false = 前进/后退 直切模式
const bool ESC_DOUBLE_TAP_REVERSE = true;  

// 斜坡渐变与超时参数
const int RAMP_STEP_US            = 5;     // 每次步进 5us
const unsigned long RAMP_INTERVAL = 20;    // 每 20ms 更新一次（平滑加速）
const unsigned long AI_TIMEOUT    = 5000;  // 5 秒通信超时保护

// ================= 3. 状态机与外设对象 =================
Servo steerServo;
Servo throttleESC;

enum ReversePhase {
  REV_IDLE,
  REV_BRAKE_PULSE,
  REV_NEUTRAL_WAIT,
  REV_ACTIVE
};

char currentCmd = 'S';
unsigned long lastCmdTime = 0;

int currentEscPwm  = ESC_NEUTRAL;
int targetEscPwm   = ESC_NEUTRAL;
int targetSteerPwm = STEERING_CENTER;

ReversePhase revPhase = REV_IDLE;
unsigned long revPhaseStartTime = 0;
unsigned long lastRampTime = 0;

// 判断是否为倒车类指令
bool isReverseCmd(char c) {
  return (c == 'B' || c == 'G' || c == 'H');
}

// ================= 4. 初始化 =================
void setup() {
  Serial.begin(115200);   // 监听手机原生 USB 口
  Serial0.begin(115200);  // 监听电脑 COM 调试口

  steerServo.attach(SERVO_PIN, 1000, 2000);
  throttleESC.attach(ESC_PIN, 1000, 2000);

  // 发送安全中位并等待 2 秒让 40A 电调完成自检解锁
  steerServo.writeMicroseconds(STEERING_CENTER);
  throttleESC.writeMicroseconds(ESC_NEUTRAL);
  rgbLedWrite(LED_PIN, 50, 50, 0); // 黄灯：电调初始化中
  delay(2000);

  // 仅自检转向舵机（绝不动油门）
  rgbLedWrite(LED_PIN, 50, 0, 0);
  steerServo.writeMicroseconds(STEERING_RIGHT);
  delay(350);
  rgbLedWrite(LED_PIN, 0, 50, 0);
  steerServo.writeMicroseconds(STEERING_LEFT);
  delay(350);
  rgbLedWrite(LED_PIN, 0, 0, 0);
  steerServo.writeMicroseconds(STEERING_CENTER);

  Serial0.println("\n✅ 7字符全向状态机固件已就绪！(F/B/L/R/G/H/S)");
}

// ================= 5. 指令解析与状态切换 =================
void applyCommand(char c, const char* source) {
  if (c != 'F' && c != 'B' && c != 'L' && c != 'R' && c != 'G' && c != 'H' && c != 'S') {
    return;
  }

  lastCmdTime = millis();
  if (currentCmd != c) {
    Serial0.printf("📩 [%s] 切换动作: %c -> %c\n", source, currentCmd, c);
  }

  bool wasReverse = isReverseCmd(currentCmd);
  bool nowReverse = isReverseCmd(c);
  currentCmd = c;

  // 若从前进/停止切换为任意倒车动作（B/G/H），触发倒车解锁状态机
  if (nowReverse) {
    if (!ESC_DOUBLE_TAP_REVERSE) {
      revPhase = REV_ACTIVE;
    } else if (!wasReverse && revPhase == REV_IDLE) {
      revPhase = REV_BRAKE_PULSE;
      revPhaseStartTime = millis();
    }
  } else {
    revPhase = REV_IDLE;
  }

  // 映射 7 种组合动作的目标舵机与油门值
  switch (c) {
    case 'F': // 直行前进
      targetSteerPwm = STEERING_CENTER;
      targetEscPwm   = ESC_FWD_MAX;
      rgbLedWrite(LED_PIN, 0, 60, 60);  // 青灯
      break;

    case 'L': // 左转并前进
      targetSteerPwm = STEERING_LEFT;
      targetEscPwm   = ESC_FWD_TURN;
      rgbLedWrite(LED_PIN, 0, 0, 60);   // 蓝灯
      break;

    case 'R': // 右转并前进
      targetSteerPwm = STEERING_RIGHT;
      targetEscPwm   = ESC_FWD_TURN;
      rgbLedWrite(LED_PIN, 0, 60, 0);   // 绿灯
      break;

    case 'B': // 直行后退
      targetSteerPwm = STEERING_CENTER;
      targetEscPwm   = ESC_REV_MAX;
      rgbLedWrite(LED_PIN, 60, 0, 60);  // 紫灯
      break;

    case 'G': // 左转并后退
      targetSteerPwm = STEERING_LEFT;
      targetEscPwm   = ESC_REV_TURN;
      rgbLedWrite(LED_PIN, 40, 0, 80);  // 蓝紫灯
      break;

    case 'H': // 右转并后退
      targetSteerPwm = STEERING_RIGHT;
      targetEscPwm   = ESC_REV_TURN;
      rgbLedWrite(LED_PIN, 60, 20, 40); // 粉紫灯
      break;

    case 'S':
    default:  // 停车 + 舵机回中
      targetSteerPwm = STEERING_CENTER;
      targetEscPwm   = ESC_NEUTRAL;
      currentEscPwm  = ESC_NEUTRAL;     // 刹车零延迟瞬间归中
      rgbLedWrite(LED_PIN, 0, 0, 0);    // 灭灯
      break;
  }
}

// ================= 6. 非阻塞主循环 =================
void loop() {
  unsigned long now = millis();

  // 1. 双通道串口监听
  while (Serial.available() > 0)  applyCommand(Serial.read(), "手机USB口");
  while (Serial0.available() > 0) applyCommand(Serial0.read(), "电脑COM口");

  // 2. 5 秒看门狗超时自动刹车（Python端每秒刷新一次，断连即停）
  if (currentCmd != 'S' && (now - lastCmdTime > AI_TIMEOUT)) {
    Serial0.println("⚠️ 通信超时 5 秒，触发自动刹车！");
    applyCommand('S', "看门狗保护");
  }

  // 3. 计算最终期望油门（叠加非阻塞倒车解锁序列）
  int effectiveTargetEsc = targetEscPwm;

  if (isReverseCmd(currentCmd) && ESC_DOUBLE_TAP_REVERSE) {
    unsigned long elapsed = now - revPhaseStartTime;
    if (revPhase == REV_BRAKE_PULSE) {
      effectiveTargetEsc = ESC_REV_MAX; // 第一段：发送刹车脉冲 200ms
      if (elapsed >= 200) {
        revPhase = REV_NEUTRAL_WAIT;
        revPhaseStartTime = now;
      }
    } else if (revPhase == REV_NEUTRAL_WAIT) {
      effectiveTargetEsc = ESC_NEUTRAL; // 第二段：回中等待 250ms 释放刹车锁
      currentEscPwm = ESC_NEUTRAL;
      if (elapsed >= 250) {
        revPhase = REV_ACTIVE;
      }
    }
  }

  // 4. 非阻塞油门斜坡渐变（停止时瞬间归中，加速时平滑步进）
  if (effectiveTargetEsc == ESC_NEUTRAL) {
    currentEscPwm = ESC_NEUTRAL;
  } else if (now - lastRampTime >= RAMP_INTERVAL) {
    lastRampTime = now;
    if (currentEscPwm < effectiveTargetEsc) {
      currentEscPwm = min(currentEscPwm + RAMP_STEP_US, effectiveTargetEsc);
    } else if (currentEscPwm > effectiveTargetEsc) {
      currentEscPwm = max(currentEscPwm - RAMP_STEP_US, effectiveTargetEsc);
    }
  }

  // 5. 同步输出舵机与电调信号
  steerServo.writeMicroseconds(targetSteerPwm);
  throttleESC.writeMicroseconds(currentEscPwm);
}
