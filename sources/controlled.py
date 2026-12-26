"""Controlled replay or synthetic monitoring; never opens physical hardware."""
import math
import time
from contextlib import ExitStack
from pathlib import Path
from threading import RLock, Event, Thread
from iot.schemas import SensorSnapshot, SensorHealth, IMUReading, EMGReading, CameraReading
from sources.replay import CSVStream, parse_imu, parse_emg, parse_camera

NAMES = ('imu', 'emg', 'camera')

class ControlledSource:
    def __init__(self, state, mode, directory, speed=1):
        if mode not in ('replay', 'simulation'):
            raise ValueError('Unknown mode')
        if not math.isfinite(speed) or not .1 <= speed <= 20:
            raise ValueError('Speed must be between 0.1 and 20')
        self.state, self.mode, self.directory, self.speed = state, mode, Path(directory), speed
        self.lock, self.exit = RLock(), Event()
        self.status, self.elapsed, self.error = 'idle', 0., None
        self.faults = set()
        self.thread = None
        self.generation = 0
        self._clear()

    def _clear(self):
        self.state.update_snapshot(SensorSnapshot(source=self.mode, health={n: SensorHealth(status='unavailable') for n in NAMES}))

    def info(self):
        with self.lock:
            return dict(mode=self.mode, status=self.status, elapsed=round(self.elapsed, 2), speed=self.speed, faults=sorted(self.faults), error=self.error)

    def command(self, action, speed=None):
        with self.lock:
            if action == 'speed':
                if speed is None or not math.isfinite(speed) or not .1 <= speed <= 20:
                    raise ValueError('Speed must be between 0.1 and 20')
                self.speed = speed
            elif action in ('start', 'restart'):
                if action == 'start' and self.status in ('running','paused'):
                    raise ValueError('Already active')
                self.generation += 1
                self.elapsed, self.error, self.status = 0., None, 'running'
                self._clear()
            elif action == 'pause' and self.status == 'running':
                self.status = 'paused'
                self._clear()
            elif action == 'resume' and self.status == 'paused':
                self.status = 'running'
            elif action == 'stop':
                self.status = 'stopped'
                self._clear()
            else:
                raise ValueError('Invalid action for current state')
            return self.info()

    def fault(self, sensor, enabled):
        with self.lock:
            if self.mode != 'simulation' or sensor not in NAMES:
                raise ValueError('Fault injection is simulation-only')
            (self.faults.add if enabled else self.faults.discard)(sensor)
            return self.info()

    def start_worker(self):
        if self.thread and self.thread.is_alive():
            return
        self.exit.clear()
        self.thread = Thread(target=self._worker, daemon=True, name='controlled-source')
        self.thread.start()

    def shutdown(self):
        self.exit.set()
        if self.thread:
            self.thread.join(5)
            if self.thread.is_alive():
                raise RuntimeError('Source did not stop')
        self.command('stop')

    def _simulation(self, t):
        readings = dict(imu=IMUReading(t=t, ax=.2*math.sin(t), ay=.1*math.cos(t), az=1, gx=15*math.cos(t), gy=0, gz=0), emg=EMGReading(t=t,v=1+.2*math.sin(t*3)), camera=CameraReading(t=t,seen=False))
        health = {n: SensorHealth(status='available', last_timestamp=t, sample_rate_hz=10) for n in NAMES}
        for n in self.faults:
            readings[n] = None
            health[n] = SensorHealth(status='error', error='Injected synthetic fault')
        return SensorSnapshot(source='simulation', health=health, **readings)

    def _worker(self):
        stack = ExitStack()
        generation = -1
        streams = {}
        previous = time.monotonic()
        try:
            while not self.exit.wait(.1):
                now = time.monotonic()
                with self.lock:
                    delta = now-previous
                    previous = now
                    if self.status != 'running':
                        continue
                    try:
                        if generation != self.generation:
                            stack.close()
                            generation = self.generation
                            if self.mode == 'replay':
                                streams = {n: CSVStream(stack.enter_context(open(self.directory/f, encoding='utf-8-sig', newline='')), parser) for n,f,parser in [('imu','imu.csv',parse_imu),('emg','emg.csv',parse_emg),('camera','cam.csv',parse_camera)]}
                                origin = min(s.pending.t for s in streams.values() if s.pending is not None)
                            delta = 0
                        self.elapsed += delta*self.speed
                        if self.mode == 'simulation':
                            snapshot = self._simulation(self.elapsed)
                        else:
                            t = origin+self.elapsed
                            readings = {n:s.consume_until(t) for n,s in streams.items()}
                            snapshot = SensorSnapshot(source='replay', health={n:s.health(t,1 if n=='camera' else .5) for n,s in streams.items()}, **readings)
                        self.state.update_snapshot(snapshot)
                        if self.mode == 'replay' and all(s.pending is None for s in streams.values()):
                            self.status = 'completed'
                            stack.close()
                            self._clear()
                    except Exception as exc:
                        self.status, self.error = 'error', str(exc)
                        stack.close()
                        self._clear()
        finally:
            stack.close()
