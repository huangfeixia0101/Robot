import glob
import struct
import ctypes
import fcntl
import sherpa_onnx
import pyaudio
import numpy as np
import requests
import wave
import io
import json
import time
import sys
import os
import subprocess

sys.stdout.reconfigure(line_buffering=True)

# ============================================================
# 1. 核心配置
# ============================================================

MODEL_DIR = "/data/data/com.termux/files/home/kws_model/sherpa-onnx-kws-zipformer-wenetspeech-3.3M-2024-01-01"

WHISPER_URL = "http://localhost:8081/inference"
LLM_URL = "http://localhost:8080/v1/chat/completions"

SAMPLE_RATE = 16000
CHUNK_SIZE = 1024

# USB ESP32-S3
USB_VID = "303a"
USB_PID = "1001"

USBDEVFS_BULK = 0xC0185502
USBDEVFS_CONTROL = 0xC0185500

USBDEVFS_CLAIMINTERFACE = 0x8004550F
USBDEVFS_RELEASEINTERFACE = 0x80045510

CDC_INTERFACE = 1
CDC_CONTROL_INTERFACE = 0
CDC_BULK_OUT = 0x01

# ESP32 固件超时时间为 5 秒
# 每秒刷新一次控制指令
COMMAND_REFRESH_INTERVAL = 1.0

# 单个动作最大执行时间，防止模型返回异常时长
MAX_ACTION_DURATION = 10.0


# ============================================================
# 2. 初始化 Linux USBFS 结构体
# ============================================================

class UsbControlTransfer(ctypes.Structure):
    _fields_ = [
        ("bRequestType", ctypes.c_uint8),
        ("bRequest", ctypes.c_uint8),
        ("wValue", ctypes.c_uint16),
        ("wIndex", ctypes.c_uint16),
        ("wLength", ctypes.c_uint16),
        ("timeout", ctypes.c_uint32),
        ("data", ctypes.c_void_p),
    ]


class UsbBulkTransfer(ctypes.Structure):
    _fields_ = [
        ("ep", ctypes.c_uint32),
        ("length", ctypes.c_uint32),
        ("timeout", ctypes.c_uint32),
        ("data", ctypes.c_void_p),
    ]


libc = ctypes.CDLL(None, use_errno=True)

libc.ioctl.restype = ctypes.c_int
libc.ioctl.argtypes = [
    ctypes.c_int,
    ctypes.c_ulong,
    ctypes.c_void_p
]


def usb_ioctl(fd, command, transfer):
    """执行 Linux USBFS ioctl。"""

    ret = libc.ioctl(
        fd,
        ctypes.c_ulong(command),
        ctypes.byref(transfer)
    )

    if ret < 0:
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err))

    return ret


# ============================================================
# 3. ESP32-S3 USB 设备发现
# ============================================================

def find_esp32_usb():
    """
    通过 VID/PID 动态发现 ESP32-S3。
    不使用固定的 /dev/bus/usb/001/002。
    """

    for filename in glob.glob("/sys/bus/usb/devices/*/idVendor"):

        base = os.path.dirname(filename)

        try:
            with open(filename) as f:
                vid = f.read().strip()

            with open(base + "/idProduct") as f:
                pid = f.read().strip()

            if vid != USB_VID or pid != USB_PID:
                continue

            with open(base + "/busnum") as f:
                bus = int(f.read().strip())

            with open(base + "/devnum") as f:
                dev = int(f.read().strip())

            path = f"/dev/bus/usb/{bus:03d}/{dev:03d}"

            if os.path.exists(path):
                return path

        except OSError:
            continue

    return None


# ============================================================
# 4. ESP32-S3 USB CDC 控制传输
# ============================================================

def usb_control(fd, request, value, data=b""):
    """
    CDC 控制请求。

    request 0x20 = SET_LINE_CODING
    request 0x22 = SET_CONTROL_LINE_STATE
    """

    buf = ctypes.create_string_buffer(data) if data else None

    transfer = UsbControlTransfer(
        bRequestType=0x21,
        bRequest=request,
        wValue=value,
        wIndex=CDC_CONTROL_INTERFACE,
        wLength=len(data),
        timeout=1000,
        data=ctypes.cast(
            buf,
            ctypes.c_void_p
        ).value if buf else None
    )

    return usb_ioctl(
        fd,
        USBDEVFS_CONTROL,
        transfer
    )


def usb_send_byte(fd, command):
    """
    通过 CDC Bulk OUT 端点 0x01 发送单字符。
    """

    if command not in ("L", "R", "F", "B", "G", "H", "S"):
        raise ValueError(f"非法 ESP32 指令: {command}")

    buf = ctypes.create_string_buffer(
        command.encode("ascii")
    )

    transfer = UsbBulkTransfer(
        ep=CDC_BULK_OUT,
        length=1,
        timeout=2000,
        data=ctypes.cast(
            buf,
            ctypes.c_void_p
        ).value
    )

    result = usb_ioctl(
        fd,
        USBDEVFS_BULK,
        transfer
    )

    if result != 1:
        raise IOError(
            f"USB 发送长度异常，预期 1，实际 {result}"
        )

    print(f"📤 ESP32 USB -> {command}")


# ============================================================
# 5. ESP32-S3 USB 连接管理
# ============================================================

def open_esp32_usb():

    dev_path = find_esp32_usb()

    if not dev_path:
        raise RuntimeError(
            "没有找到 ESP32-S3，请检查手机 OTG 连接"
        )

    print(f"🔌 找到 ESP32-S3: {dev_path}")

    fd = os.open(
        dev_path,
        os.O_RDWR
    )

    claimed = False

    try:

        # Claim CDC Data Interface 1
        fcntl.ioctl(
            fd,
            USBDEVFS_CLAIMINTERFACE,
            struct.pack("I", CDC_INTERFACE)
        )

        claimed = True

        print("✅ Claim Interface 1 成功")

        # 115200 / 8N1
        line_coding = struct.pack(
            "<IBBB",
            115200,
            0,
            0,
            8
        )

        usb_control(
            fd,
            0x20,
            0,
            line_coding
        )

        print("✅ CDC 115200 8N1 设置成功")

        # DTR = 1
        usb_control(
            fd,
            0x22,
            1
        )

        print("✅ DTR 已启用")

        time.sleep(0.2)

        return fd

    except Exception:

        if claimed:
            try:
                fcntl.ioctl(
                    fd,
                    USBDEVFS_RELEASEINTERFACE,
                    struct.pack("I", CDC_INTERFACE)
                )
            except Exception:
                pass

        os.close(fd)
        raise


def close_esp32_usb(fd):

    if fd is None:
        return

    # 释放 DTR
    try:
        usb_control(
            fd,
            0x22,
            0
        )
    except Exception:
        pass

    # 释放接口
    try:
        fcntl.ioctl(
            fd,
            USBDEVFS_RELEASEINTERFACE,
            struct.pack("I", CDC_INTERFACE)
        )

        print("🔓 USB Interface 已释放")

    except Exception as e:
        print(f"⚠️ USB Interface 释放失败: {e}")

    os.close(fd)

    print("🔌 USB 已关闭")


# ============================================================
# 6. ESP32-S3 动作执行
# ============================================================

def execute_action(fd, steering, throttle, duration):
    """
    把一个同时包含 steering + throttle 的动作映射成 ESP32 固件单字符协议。

    Python 与 ESP32 固件约定的单字符协议：
      L = 左转并前进
      R = 右转并前进
      F = 直行前进
      B = 直行后退
      G = 左转并后退
      H = 右转并后退
      S = 停车 / 舵机回中

    注意：ESP32 固件必须同步实现 G、H；仅修改本 Python 脚本
    不会让旧固件自动获得左转倒车、右转倒车能力。
    """

    steering = str(steering).lower().strip()
    throttle = str(throttle).lower().strip()

    try:
        duration = float(duration)
    except (ValueError, TypeError):
        duration = 1.5

    duration = max(0.0, min(duration, MAX_ACTION_DURATION))

    # 组合动作 -> 现有 ESP32 单字符协议
    combo_map = {
        ("left", "forward"): "L",
        ("right", "forward"): "R",
        ("center", "forward"): "F",
        ("center", "backward"): "B",
        ("left", "backward"): "G",
        ("right", "backward"): "H",
        ("center", "stop"): "S",
    }

    code = combo_map.get((steering, throttle))

    if code is None:
        print(
            f"⚠️ 当前 ESP32 固件不支持组合动作："
            f"steering={steering}, throttle={throttle}；"
            f"为安全起见发送 S"
        )
        usb_send_byte(fd, "S")
        return

    if code == "S" or duration <= 0:
        usb_send_byte(fd, "S")
        print("🛑 停车指令已发送")
        return

    print(
        f"⚡ 同时执行：steering={steering}, throttle={throttle} "
        f"-> ESP32 {code}，持续 {duration:.1f}s"
    )

    deadline = time.monotonic() + duration

    while True:
        remaining = deadline - time.monotonic()

        if remaining <= 0:
            break

        # 固件有 5 秒超时；每秒刷新一次，避免固件自动超时
        usb_send_byte(fd, code)

        time.sleep(
            min(
                COMMAND_REFRESH_INTERVAL,
                remaining
            )
        )


def send_commands_to_esp32(commands):

    if not commands:
        print("⚠️ 没有可执行的动作")
        return

    fd = None

    try:
        fd = open_esp32_usb()

        # 每次控制前先发送停止，建立安全初始状态
        usb_send_byte(fd, "S")

        for item in commands:
            if not isinstance(item, dict):
                continue

            steering = item.get("steering", "center")
            throttle = item.get("throttle", "stop")
            duration = item.get("duration", 1.5)

            execute_action(
                fd,
                steering,
                throttle,
                duration
            )

        # 所有动作执行完成后停车并回中
        usb_send_byte(fd, "S")
        print("🛑 所有动作执行完成，已发送停车/回中指令")

    except Exception as e:
        print(f"❌ ESP32 USB 控制失败: {repr(e)}")

        # 尽可能发送停止指令
        if fd is not None:
            try:
                usb_send_byte(fd, "S")
            except Exception:
                pass

    finally:
        if fd is not None:
            close_esp32_usb(fd)


# ============================================================
# 7. 初始化唤醒引擎
# ============================================================

print("⏳ 正在加载本地唤醒哨兵...")

kws = sherpa_onnx.KeywordSpotter(
    tokens=f"{MODEL_DIR}/tokens.txt",

    encoder=f"{MODEL_DIR}/encoder-epoch-99-avg-1-chunk-16-left-64.int8.onnx",

    decoder=f"{MODEL_DIR}/decoder-epoch-99-avg-1-chunk-16-left-64.int8.onnx",

    joiner=f"{MODEL_DIR}/joiner-epoch-99-avg-1-chunk-16-left-64.int8.onnx",

    num_threads=2,

    keywords_file=f"{MODEL_DIR}/keywords.txt",

    keywords_score=1.0,

    keywords_threshold=0.25,

    provider="cpu"
)

kws_stream = kws.create_stream()


# ============================================================
# 8. 辅助功能：唤醒提示音
# ============================================================

def notify_awake():

    subprocess.Popen(
        ["termux-vibrate", "-d", "150"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL
    )


# ============================================================
# 9. 自动断句录音
# ============================================================

def record_command_auto_stop(audio_stream):

    print("🎙️ 请说出动作指令（说完自动停止）...")

    frames = []

    silence_chunks = 0
    has_spoken = False

    max_wait_chunks = int(
        3.5 * SAMPLE_RATE / CHUNK_SIZE
    )

    max_record_chunks = int(
        6.0 * SAMPLE_RATE / CHUNK_SIZE
    )

    silence_limit = int(
        0.6 * SAMPLE_RATE / CHUNK_SIZE
    )

    energy_threshold = 0.015

    for i in range(max_record_chunks):

        raw_data = audio_stream.read(
            CHUNK_SIZE,
            exception_on_overflow=False
        )

        samples = np.frombuffer(
            raw_data,
            dtype=np.float32
        )

        pcm16 = (
            np.clip(samples, -1.0, 1.0) * 32767
        ).astype(np.int16)

        frames.append(
            pcm16.tobytes()
        )

        rms = np.sqrt(
            np.mean(samples ** 2)
        )

        if rms > energy_threshold:

            has_spoken = True
            silence_chunks = 0

        else:

            if has_spoken:

                silence_chunks += 1

                if silence_chunks >= silence_limit:

                    print(
                        "✂️ 检测到说话结束，开始识别..."
                    )

                    break

            elif i >= max_wait_chunks:

                print(
                    "⌛ 超时未说话，返回待机"
                )

                return None

    if not has_spoken:
        return None

    wav_buffer = io.BytesIO()

    with wave.open(
        wav_buffer,
        "wb"
    ) as wf:

        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)

        wf.writeframes(
            b"".join(frames)
        )

    wav_buffer.seek(0)

    return wav_buffer


# ============================================================
# 10. Whisper 语音识别 + Qwen 意图解析
# ============================================================

def process_voice_command(wav_buffer):

    t0 = time.time()

    try:

        # ---------------- Whisper ----------------

        t_w = time.time()

        files = {
            "file": (
                "cmd.wav",
                wav_buffer,
                "audio/wav"
            )
        }

        res_w = requests.post(
            WHISPER_URL,
            files=files,
            data={
                "response_format": "json"
            },
            timeout=30
        ).json()

        text = res_w.get(
            "text",
            ""
        ).strip()

        print(
            f"👂 识别结果: {text} "
            f"(Whisper耗时: {time.time() - t_w:.2f}s)"
        )

        if not text:
            return

        # ---------------- Qwen ----------------

        t_l = time.time()

        system_prompt = """
你是智能遥控车的自然语言理解与运动控制中枢。

理解用户意图把用户自然语言转换成 JSON。只能输出合法 JSON，不得输出解释、Markdown 或代码围栏。

一、动作字段
每个动作必须包含：
- steering：left / right / center
- throttle：forward / backward / stop
- duration：数字，单位秒

同一个对象中的 steering 和 throttle 必须同时执行。
commands 数组中的多个对象按顺序执行。

二、支持的七种运动组合
1. left + forward：左转并前进。
2. right + forward：右转并前进。
3. center + forward：直线前进。
4. left + backward：左转并倒车。
5. right + backward：右转并倒车。
6. center + backward：直线倒车。
7. center + stop：停车并回正方向。

三、自然语言理解
- “左转、向左拐、往左开”：left + forward。
- “右转、向右拐、往右开”：right + forward。
- “左转倒车、倒车时向左、向左后退”：left + backward。
- “右转倒车、倒车时向右、向右后退”：right + backward。
- “前进、向前走、直走”：center + forward。
- “后退、倒车”：center + backward。
- “停止、停车、停下来”：center + stop，duration=0。
- 如果用户明确说“倒车时左转”，必须输出 left + backward，不能输出 left + forward。
- 如果用户明确说“倒车时右转”，必须输出 right + backward，不能输出 right + forward。

四、位置描述与召唤
- “我在左边，过来找我”：left + forward。
- “我在右边，来找我”：right + forward。
- “我在前面，过来找我”：center + forward。
- “我在后面，来找我”：center + backward。

五、原地转向
当前执行协议不支持原地只转舵机。用户要求“原地左打方向”或“只转方向不前进”时，输出 ignore，不要伪造支持的动作。

六、连续动作
“先直行一秒，再左转倒车两秒”应输出两个按顺序执行的动作：
{"commands":[
  {"steering":"center","throttle":"forward","duration":1.0},
  {"steering":"left","throttle":"backward","duration":2.0}
]}

七、时间
- 用户明确说出时间，使用指定秒数。
- “一点、稍微、一下”：0.5 秒。
- “一会儿”：2 秒。
- 没有指定时间：1.5 秒。
- duration 最大 10 秒。
- stop 和 ignore 的 duration 固定为 0。

八、安全规则
- 用户明确要求停止时，只输出一个 stop 动作，不得在 stop 后追加运动动作。
- 闲聊、提问、与小车控制无关、方向不明确的召唤，输出 ignore。
- 不允许猜测用户位置或方向。

九、输出格式
普通动作：
{"commands":[{"steering":"left","throttle":"forward","duration":1.5}]}

左转倒车：
{"commands":[{"steering":"left","throttle":"backward","duration":1.5}]}

右转倒车：
{"commands":[{"steering":"right","throttle":"backward","duration":1.5}]}

忽略：
{"intent":"ignore","commands":[{"steering":"center","throttle":"stop","duration":0}]}

停车：
{"commands":[{"steering":"center","throttle":"stop","duration":0}]}
"""

        payload = {

            "messages": [

                {
                    "role": "system",
                    "content": system_prompt
                },

                {
                    "role": "user",
                    "content": text
                }

            ],

            "temperature": 0.1,

            "response_format": {
                "type": "json_object"
            }
        }

        res_l = requests.post(
            LLM_URL,
            json=payload,
            timeout=30
        ).json()

        raw_json = res_l[
            "choices"
        ][0][
            "message"
        ][
            "content"
        ]

        parsed = json.loads(raw_json)

        cmds = parsed.get("commands", [])

        if not isinstance(cmds, list) or not cmds:
            print("⚠️ Qwen 没有返回有效动作")
            return

        # ---------------- 安全过滤 ----------------

        if str(parsed.get("intent", "")).lower() == "ignore":
            print(
                f"🛡️ 判定为非控制指令，安全忽略 "
                f"(Qwen耗时: {time.time() - t_l:.2f}s "
                f"| 总耗时: {time.time() - t0:.2f}s)"
            )
            return

        # 只保留结构完整、动作值合法的命令
        valid_cmds = []

        for item in cmds:
            if not isinstance(item, dict):
                continue

            steering = str(item.get("steering", "")).lower()
            throttle = str(item.get("throttle", "")).lower()

            if steering not in ("left", "right", "center"):
                print(f"⚠️ 非法 steering，忽略该动作：{steering}")
                continue

            if throttle not in ("forward", "backward", "stop"):
                print(f"⚠️ 非法 throttle，忽略该动作：{throttle}")
                continue

            try:
                duration = float(item.get("duration", 1.5))
            except (TypeError, ValueError):
                duration = 1.5

            duration = max(0.0, min(duration, MAX_ACTION_DURATION))

            if throttle == "stop":
                # Stop is terminal: never execute later movement commands.
                valid_cmds = [{
                    "steering": "center",
                    "throttle": "stop",
                    "duration": 0.0
                }]
                break

            valid_cmds.append({
                "steering": steering,
                "throttle": throttle,
                "duration": duration
            })

        if not valid_cmds:
            print("🛡️ 没有通过安全校验的动作，不发送给 ESP32")
            return

        print(
            f"🚀 最终执行 JSON "
            f"(Qwen耗时: {time.time() - t_l:.2f}s "
            f"| 总耗时: {time.time() - t0:.2f}s):\\n"
            f"{json.dumps({'commands': valid_cmds}, indent=2, ensure_ascii=False)}"
        )

        send_commands_to_esp32(valid_cmds)

    except Exception as e:

        print(
            f"❌ 处理请求失败: {repr(e)}"
        )


# ============================================================
# 11. 主循环：唤醒词监听
# ============================================================

if __name__ == "__main__":

    p = pyaudio.PyAudio()

    mic_index = None

    for i in range(
        p.get_device_count()
    ):

        dev = p.get_device_info_by_index(i)

        if (
            dev.get("maxInputChannels", 0) > 0
            and "OpenSL" in dev.get("name", "")
        ):

            mic_index = i

            print(
                f"🎤 已锁定硬件麦克风: "
                f"[{i}] {dev['name']}"
            )

            break

    audio_stream = p.open(

        format=pyaudio.paFloat32,

        channels=1,

        rate=SAMPLE_RATE,

        input=True,

        input_device_index=mic_index,

        frames_per_buffer=CHUNK_SIZE
    )

    print("\n" + "=" * 45)

    print(
        "💤 小车大脑已进入全自动待机模式"
    )

    print(
        "🔌 ESP32-S3 原生 USB CDC 控制已接入"
    )

    print(
        "👉 请随时喊出唤醒词：【小车小车】"
    )

    print("=" * 45 + "\n")

    try:

        while True:

            raw_data = audio_stream.read(
                CHUNK_SIZE,
                exception_on_overflow=False
            )

            samples = np.frombuffer(
                raw_data,
                dtype=np.float32
            )

            kws_stream.accept_waveform(
                SAMPLE_RATE,
                samples
            )

            while kws.is_ready(kws_stream):

                kws.decode_stream(
                    kws_stream
                )

                result = kws.get_result(
                    kws_stream
                )

                if result:

                    print(
                        f"\n🔥 唤醒成功: [{result}]！"
                    )

                    notify_awake()

                    wav_buf = record_command_auto_stop(
                        audio_stream
                    )

                    if wav_buf:
                        process_voice_command(
                            wav_buf
                        )

                    kws.reset_stream(
                        kws_stream
                    )

                    print(
                        "\n💤 重新进入待机，"
                        "随时喊【小车小车】..."
                    )

    except KeyboardInterrupt:

        print("\n🛑 程序已停止")

    finally:

        audio_stream.stop_stream()
        audio_stream.close()
        p.terminate()

        print("🎤 音频设备已释放")