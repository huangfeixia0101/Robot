#!/data/data/com.termux/files/usr/bin/bash

# 配置变量
LLAMA_DIR="$HOME/llama.cpp"
WHISPER_DIR="$HOME/whisper.cpp"
LLAMA_MODEL="models/qwen2.5-0.5b-instruct-q4_k_m.gguf"
WHISPER_MODEL="models/ggml-base.bin"
LLAMA_PORT=8080
WHISPER_PORT=8081
THREADS=4
CONTEXT_SIZE=1024
LOG_DIR="$HOME/ai_logs"

# 创建日志目录
mkdir -p "$LOG_DIR"

echo "🚀 正在启动智能遥控车 AI 服务..."

# 1. 清理旧进程（新增：清理旧的 Python 语音控制主程序）
echo "🛑 正在清理旧的后台服务..."
pkill -f "llama-server" || true
pkill -f "whisper-server" || true
pkill -f "auto_car_brain.py" || true
sleep 2

echo "🔒 开启 Termux 防休眠唤醒锁与麦克风音频流..."
if command -v termux-wake-lock &> /dev/null; then
    termux-wake-lock
fi
export XDG_RUNTIME_DIR=/data/data/com.termux/files/usr/var/run
mkdir -p $XDG_RUNTIME_DIR
pulseaudio --kill 2>/dev/null || true
sleep 1
pulseaudio --start --exit-idle-time=-1
pactl load-module module-sles-source
pactl set-default-source OpenSL_ES_source


# 3. 启动 Llama Server (大脑)
echo "🧠 启动大脑服务 (Qwen2.5, $THREADS 线程, 端口 $LLAMA_PORT)..."
cd "$LLAMA_DIR" || exit 1

if [ ! -f "$LLAMA_MODEL" ]; then
    echo "❌ 错误: 找不到 Llama 模型文件 $LLAMA_MODEL"
    exit 1
fi

nohup ./build/bin/llama-server \
  -m "$LLAMA_MODEL" \
  --port "$LLAMA_PORT" \
  -c "$CONTEXT_SIZE" \
  -t "$THREADS" \
  > "$LOG_DIR/llama.log" 2>&1 &

echo "   -> Llama PID: $!"

# 4. 启动 Whisper Server (耳朵)
echo "👂 启动耳朵服务 (Whisper, $THREADS 线程, 端口 $WHISPER_PORT)..."
cd "$WHISPER_DIR" || exit 1

if [ ! -f "$WHISPER_MODEL" ]; then
    echo "❌ 错误: 找不到 Whisper 模型文件 $WHISPER_MODEL"
    exit 1
fi

PROMPT_TEXT="以下是智能遥控车的中文语音控制指令：往前走，往后退，左转，右转，前进，后退，加速，减速，刹车，停止，掉头，两秒，三秒。"

nohup ./build/bin/whisper-server \
  -m "$WHISPER_MODEL" \
  -l zh \
  --port "$WHISPER_PORT" -bs 1 -bo 1 \
  -t "$THREADS" \
  --prompt "$PROMPT_TEXT" \
  > "$LOG_DIR/whisper.log" 2>&1 &

echo "   -> Whisper PID: $!"

# 5. 健康检查
echo "⏳ 等待服务初始化..."
sleep 4

check_service() {
    local port=$1
    local name=$2
    if curl -s --max-time 2 http://127.0.0.1:$port > /dev/null; then
        echo "✅ $name (端口 $port) 运行正常"
        return 0
    else
        echo "❌ $name (端口 $port) 启动失败，请查看日志: $LOG_DIR"
        return 1
    fi
}

check_service $LLAMA_PORT "Llama Server"
LLAMA_OK=$?
check_service $WHISPER_PORT "Whisper Server"
WHISPER_OK=$?

# 6. 两个服务都就绪后，自动在后台拉起全自动唤醒主程序
if [ $LLAMA_OK -eq 0 ] && [ $WHISPER_OK -eq 0 ]; then
    echo "🤖 启动全自动语音控制主程序 (auto_car_brain.py)..."
    cd "$HOME" || exit 1
    nohup python -u "$HOME/auto_car_brain.py" > "$LOG_DIR/car_brain.log" 2>&1 &
    echo "   -> Car Brain PID: $!"
    echo "🎉 全部服务已后台启动！随时喊【小车小车】即可唤醒。"
else
    echo "⚠️ 后端模型服务未完全就绪，已跳过启动主程序。"
fi