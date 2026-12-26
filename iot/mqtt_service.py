import json
import logging

from threading import Event
from uuid import uuid4

import paho.mqtt.client as mqtt


logger = logging.getLogger(__name__)


class MQTTService:
    def __init__(
        self,
        host="127.0.0.1",
        port=1883,
        device_id="myocontrol-01",
        username=None,
        password=None
    ):
        self.host = host
        self.port = port
        self.device_id = device_id
        self.base_topic = f"myocontrol/{device_id}"

        self._connected = Event()
        self._started = False

        self.client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=f"{device_id}-{uuid4().hex[:8]}",
            protocol=mqtt.MQTTv311
        )

        if username is not None:
            self.client.username_pw_set(username, password)

        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect

        self.client.reconnect_delay_set(
            min_delay=1,
            max_delay=30
        )

        self.client.max_queued_messages_set(100)

        self.client.will_set(
            f"{self.base_topic}/status",
            payload=json.dumps({
                "device_id": self.device_id,
                "status": "offline"
            }),
            qos=1,
            retain=True
        )

    @property
    def connected(self):
        return self._connected.is_set()

    def _on_connect(
        self, client, userdata, flags,
        reason_code, properties
    ):
        if reason_code == 0:
            self._connected.set()
            logger.info("MQTT connected")

            self.publish(
                "status",
                {
                    "device_id": self.device_id,
                    "status": "online"
                },
                qos=1,
                retain=True
            )
        else:
            self._connected.clear()
            logger.warning(
                "MQTT connection rejected: %s",
                reason_code
            )

    def _on_disconnect(
        self, client, userdata, disconnect_flags,
        reason_code, properties
    ):
        self._connected.clear()
        logger.info("MQTT disconnected: %s", reason_code)

    def start(self):
        if self._started:
            return

        self.client.connect_async(
            self.host,
            self.port,
            keepalive=30
        )

        self.client.loop_start()
        self._started = True

    def wait_until_connected(self, timeout=10):
        return self._connected.wait(timeout)

    def publish(self, topic, data, qos=0, retain=False):
        if not self.connected:
            return None

        payload = json.dumps(data, allow_nan=False)

        result = self.client.publish(
            f"{self.base_topic}/{topic}",
            payload,
            qos=qos,
            retain=retain
        )

        if result.rc != mqtt.MQTT_ERR_SUCCESS:
            logger.warning(
                "MQTT publish failed: %s",
                result.rc
            )

        return result

    def publish_snapshot(self, snapshot):
        return self.publish(
            "sensors/snapshot",
            snapshot.model_dump(mode="json"),
            qos=0
        )

    def publish_health(self, snapshot):
        return self.publish(
            "sensors/health",
            {
                "schema_version": snapshot.schema_version,
                "timestamp": snapshot.timestamp,
                "source": snapshot.source,
                "health": {
                    name: health.model_dump(mode="json")
                    for name, health in snapshot.health.items()
                }
            },
            qos=1
        )

    def publish_repetition(self, result):
        return self.publish(
            "session/repetition",
            result.model_dump(mode="json"),
            qos=1
        )

    def publish_session(self, session):
        return self.publish(
            "session/state",
            session.model_dump(mode="json"),
            qos=1,
            retain=True
        )

    def stop(self):
        if not self._started:
            return

        try:
            if self.connected:
                result = self.publish(
                    "status",
                    {
                        "device_id": self.device_id,
                        "status": "offline"
                    },
                    qos=1,
                    retain=True
                )

                if result is not None:
                    try:
                        result.wait_for_publish(timeout=2)
                    except (RuntimeError, ValueError):
                        logger.warning(
                            "Could not confirm offline message"
                        )
        finally:
            self.client.disconnect()
            self.client.loop_stop()
            self._connected.clear()
            self._started = False
