"""Single-process session coordinator for the future AI adapter."""
import logging
from threading import RLock
from uuid import uuid4

from iot.schemas import EXERCISES, SessionState, RepetitionResult, utc_now

logger = logging.getLogger(__name__)


class SessionManager:
    def __init__(self, state, database, mqtt_service=None):
        self.state = state
        self.database = database
        self.mqtt = mqtt_service
        self._lock = RLock()
        self._source = None

    def _publish(self, method, value):
        if self.mqtt is not None:
            try:
                getattr(self.mqtt, method)(value)
            except Exception:
                logger.exception('Session MQTT publication failed')

    def start(self, exercise, source='hardware'):
        with self._lock:
            if exercise not in EXERCISES:
                raise ValueError('Unknown exercise')
            if source not in ('hardware', 'replay', 'simulation'):
                raise ValueError('Unknown source')
            if self.state.get_session().status in ('running', 'calibrating'):
                raise ValueError('Session already active')
            session = SessionState(session_id=uuid4().hex, exercise=exercise,
                                   status='running', started_at=utc_now())
            self.database.save_session(session, source=source)
            self.state.update_session(session)
            self._source = source
            self._publish('publish_session', session)
            return session.model_copy(deep=True)

    def record(self, result: RepetitionResult):
        with self._lock:
            session = self.state.get_session()
            if (session.status != 'running' or result.session_id != session.session_id
                    or result.exercise != session.exercise or result.source != self._source):
                raise ValueError('Result does not match active session')
            if result.repetition != session.repetitions + 1:
                raise ValueError('Unexpected repetition number')
            if not self.database.save_repetition(result):
                raise ValueError('Repetition already stored')
            self.state.record_repetition(result)
            self._publish('publish_repetition', result)
            self._publish('publish_session', self.state.get_session())
            return self.state.get_session()

    def finish(self, status='completed'):
        with self._lock:
            if status not in ('completed', 'stopped', 'error'):
                raise ValueError('Invalid final status')
            session = self.state.get_session()
            if session.status != 'running':
                raise ValueError('No running session')
            session.status = status
            session.ended_at = utc_now()
            self.database.save_session(session, source=self._source)
            self.state.update_session(session)
            self._publish('publish_session', session)
            return session
