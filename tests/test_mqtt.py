import json
import socket

from threading import Event
from uuid import uuid4

import pytest
import paho.mqtt.client as mqtt

from iot.mqtt_service import MQTTService
from iot.schemas import SensorSnapshot, EMGReading


def broker_available():
    try:
        with socket.create_connection(
            ("127.0.0.1", 1883),
            timeout=2
        ):
            return True

    except OSError:
        return False


def test_disconnected_publish():
    service = MQTTService()

    result = service.publish(
        "test",
        {"value": 1}
    )

    assert result is None


def test_topic_structure():
    service = MQTTService(
        device_id="test-device"
    )

    assert service.base_topic == (
        "myocontrol/test-device"
    )


@pytest.mark.skipif(
    not broker_available(),
    reason="Local Mosquitto broker not running"
)
def test_real_mqtt_communication():
    received = Event()
    subscribed = Event()
    messages = []

    device_id = f"test-{uuid4().hex[:8]}"

    topic = (
        f"myocontrol/{device_id}"
        "/sensors/snapshot"
    )

    subscriber = mqtt.Client(
        callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
        client_id=f"subscriber-{uuid4().hex[:8]}"
    )

    def on_connect(
        client, userdata, flags,
        reason_code, properties
    ):
        if reason_code == 0:
            client.subscribe(topic, qos=1)

    def on_subscribe(
        client, userdata, mid,
        reason_code_list, properties
    ):
        if all(
            not code.is_failure
            for code in reason_code_list
        ):
            subscribed.set()

    def on_message(client, userdata, message):
        messages.append(
            json.loads(message.payload.decode())
        )
        received.set()

    subscriber.on_connect = on_connect
    subscriber.on_subscribe = on_subscribe
    subscriber.on_message = on_message

    service = MQTTService(device_id=device_id)

    try:
        subscriber.connect(
            "127.0.0.1",
            1883,
            30
        )

        subscriber.loop_start()

        assert subscribed.wait(5), (
            "Subscriber was not ready"
        )

        service.start()

        assert service.wait_until_connected(5), (
            "Publisher could not connect"
        )

        snapshot = SensorSnapshot(
            source="replay",
            emg=EMGReading(
                t=339.167,
                v=1.242
            )
        )

        result = service.publish_snapshot(snapshot)

        assert result is not None
        assert result.rc == mqtt.MQTT_ERR_SUCCESS

        assert received.wait(5), (
            "Subscriber received no message"
        )

        assert messages[0]["source"] == "replay"
        assert messages[0]["emg"]["v"] == 1.242

    finally:
        service.stop()
        subscriber.disconnect()
        subscriber.loop_stop()
