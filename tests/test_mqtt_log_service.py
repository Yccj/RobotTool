import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from services.mqtt_log_service import stream_controller_log


class MqttLogTests(unittest.TestCase):
    def run_stream(self, mode="ok"):
        client = Mock()
        client.subscribe.return_value = (0, 1)
        stop = threading.Event()
        emit = Mock()
        success = SimpleNamespace(is_failure=False)
        rejected = SimpleNamespace(is_failure=True)

        def loop(timeout):
            if mode == "auth":
                client.on_connect(client, None, None, rejected, None)
            else:
                client.on_connect(client, None, None, success, None)
                client.on_subscribe(client, None, 1,
                                    [rejected if mode == "subscription" else success], None)
                if mode == "ok":
                    client.on_message(client, None, SimpleNamespace(payload="[Info] 中文日志".encode()))
                    stop.set()
                elif mode == "disconnect":
                    client.on_disconnect(client, None, None, "lost", None)
            return 0

        client.loop.side_effect = loop
        with patch("services.mqtt_log_service.mqtt.Client", return_value=client):
            try:
                stream_controller_log("192.0.2.10", stop, emit)
            finally:
                client.disconnect.assert_called_once()
        return client, emit

    def test_auth_subscribe_decode_and_stop(self):
        client, emit = self.run_stream()
        client.username_pw_set.assert_called_once_with("hans", "hans")
        client.connect.assert_called_once_with("192.0.2.10", 1883, keepalive=30)
        client.subscribe.assert_called_once_with("hrlog/#", qos=0)
        emit.assert_any_call("text", "[Info] 中文日志\n")
        self.assertEqual(emit.call_args_list[0].args[0], "status")

    def test_auth_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "连接被拒绝"):
            self.run_stream("auth")

    def test_subscription_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "拒绝订阅"):
            self.run_stream("subscription")

    def test_disconnected(self):
        with self.assertRaisesRegex(RuntimeError, "连接已断开"):
            self.run_stream("disconnect")


if __name__ == "__main__":
    unittest.main()
