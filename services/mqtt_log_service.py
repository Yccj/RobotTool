import time

import paho.mqtt.client as mqtt


MQTT_PORT = 1883
MQTT_TOPIC = "hrlog/#"


def stream_controller_log(host, stop_event, emit):
    """在工作线程运行 MQTT 网络循环，只有订阅确认后才报告接收状态。"""
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                         protocol=mqtt.MQTTv311, reconnect_on_failure=False)
    client.username_pw_set("hans", "hans")
    client.connect_timeout = 5
    subscribed = False
    failure = None

    def on_connect(client, userdata, flags, reason_code, properties):
        nonlocal failure
        if reason_code.is_failure:
            failure = f"MQTT 连接被拒绝：{reason_code}"
            return
        result, _ = client.subscribe(MQTT_TOPIC, qos=0)
        if result != mqtt.MQTT_ERR_SUCCESS:
            failure = f"MQTT 订阅请求失败：{result}"

    def on_subscribe(client, userdata, mid, reason_codes, properties):
        nonlocal subscribed, failure
        if not reason_codes or any(code.is_failure for code in reason_codes):
            failure = "MQTT 服务器拒绝订阅 hrlog/#"
        else:
            subscribed = True
            emit("status", f"正在接收 {host}:{MQTT_PORT} 的 {MQTT_TOPIC} 日志")

    def on_message(client, userdata, message):
        if not stop_event.is_set() and message.payload:
            text = message.payload.decode("utf-8", errors="replace")
            # 一条 MQTT 消息可含多行；保留正文，缺少结尾换行时补齐。
            emit("text", text if text.endswith("\n") else text + "\n")

    def on_disconnect(client, userdata, flags, reason_code, properties):
        nonlocal failure
        if not stop_event.is_set():
            failure = f"MQTT 连接已断开：{reason_code}"

    client.on_connect = on_connect
    client.on_subscribe = on_subscribe
    client.on_message = on_message
    client.on_disconnect = on_disconnect
    try:
        if stop_event.is_set():
            return
        client.connect(host, MQTT_PORT, keepalive=30)
        deadline = time.monotonic() + 10
        while not stop_event.is_set():
            result = client.loop(timeout=0.2)
            if stop_event.is_set():
                break
            if failure:
                raise RuntimeError(failure)
            if result != mqtt.MQTT_ERR_SUCCESS:
                raise RuntimeError(f"MQTT 网络错误：{mqtt.error_string(result)}")
            if not subscribed and time.monotonic() > deadline:
                raise RuntimeError("MQTT 连接或订阅确认超时")
    finally:
        client.disconnect()
