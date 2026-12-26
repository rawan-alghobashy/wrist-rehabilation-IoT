"""Adapter for an existing acquisition Hub; never opens hardware itself."""
import math
import time
from threading import Event, Thread
from iot.schemas import (IMUReading, EMGReading, CameraReading, Landmark,
                         SensorSnapshot, SensorHealth, RepetitionResult)


class IntegrationBridge:
    def __init__(self, state, sessions, source='hardware', clock=time.monotonic):
        if source not in ('hardware', 'simulation'):
            raise ValueError('Bridge requires hardware or simulation source')
        self.state, self.sessions, self.source = state, sessions, source
        self.clock = clock
        self._stop = Event()
        self._thread = None

    def snapshot(self, hub):
        now = self.clock()
        readings, health = {}, {}
        for name, key, stale in [('imu','imu',.5), ('emg','emg',.5), ('camera','cam',1.)]:
            try:
                # Copy only a bounded tail; the acquisition thread owns these lists.
                rows = hub.rows.get(key, [])[-2000:]
                if hub.error:
                    raise RuntimeError(str(hub.error))
                if not rows:
                    health[name] = SensorHealth(status='unavailable')
                    continue
                row = rows[-1]
                t = float(row[0])
                if name == 'imu':
                    reading = IMUReading(t=t, **dict(zip(('ax','ay','az','gx','gy','gz'), map(float,row[1:7]))))
                elif name == 'emg':
                    reading = EMGReading(t=t, v=float(row[1]))
                else:
                    seen = int(row[1]) == 1
                    if seen and len(row) < 65:
                        raise ValueError('Incomplete camera landmarks')
                    reading = CameraReading(t=t, seen=seen, landmarks=[Landmark(x=float(row[i]),y=float(row[i+1]),z=float(row[i+2])) for i in range(2,65,3)] if seen else [])
                def finite(value):
                    if isinstance(value, dict): return all(finite(v) for v in value.values())
                    if isinstance(value, list): return all(finite(v) for v in value)
                    return not isinstance(value, float) or math.isfinite(value)
                if not finite(reading.model_dump()):
                    raise ValueError('Non-finite sensor reading')
                recent = [float(r[0]) for r in rows if now-2 <= float(r[0]) <= now]
                rate = (len(recent)-1)/(recent[-1]-recent[0]) if len(recent)>1 and recent[-1]>recent[0] else None
                readings[name] = reading
                health[name] = SensorHealth(status='stale' if now-t>stale else 'available', sample_rate_hz=rate, last_timestamp=t)
            except Exception as exc:
                health[name] = SensorHealth(status='error', error=str(exc))
        return SensorSnapshot(source=self.source, health=health, **readings)

    def publish_once(self, hub):
        self.state.update_snapshot(self.snapshot(hub))
        return self.state.get_snapshot()

    def start_monitor(self, hub, update_hz=10):
        if not math.isfinite(update_hz) or update_hz <= 0:
            raise ValueError('Invalid update rate')
        if self._thread and self._thread.is_alive():
            raise RuntimeError('Monitor already running')
        self._stop.clear()
        def monitor():
            while not self._stop.is_set():
                self.publish_once(hub)
                self._stop.wait(1/update_hz)
        self._thread = Thread(target=monitor, name='hub-monitor', daemon=True)
        self._thread.start()

    def stop_monitor(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3)
            if self._thread.is_alive():
                raise RuntimeError('Monitor did not stop')
        self.state.update_snapshot(SensorSnapshot(source=self.source, health={k:SensorHealth(status='unavailable') for k in ('imu','emg','camera')}))

    def start_session(self, exercise):
        return self.sessions.start(exercise, source=self.source)

    def assessment(self, session_id, exercise, repetition, prediction, confidence, direction=None, t_start=None, t_end=None):
        result = RepetitionResult(source=self.source, session_id=session_id, exercise=exercise,
                                  repetition=repetition, prediction=prediction, confidence=confidence,
                                  direction=direction, t_start=t_start, t_end=t_end)
        return self.sessions.record(result)

    def finish_session(self, status='completed'):
        return self.sessions.finish(status)
