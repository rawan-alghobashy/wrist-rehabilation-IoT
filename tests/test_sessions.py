import pytest
from iot.database import Database
from iot.state import SharedState
from iot.schemas import RepetitionResult
from iot.session_manager import SessionManager
from import_recorded_sessions import import_recording

@pytest.fixture
def setup(tmp_path):
    db = Database(tmp_path / 'test.db')
    state = SharedState(source='simulation')
    return db, state, SessionManager(state, db)


def result(session, **kwargs):
    data = dict(source='simulation', session_id=session.session_id,
                exercise='M1', repetition=1, prediction='CORRECT', confidence=.9)
    data.update(kwargs)
    return RepetitionResult(**data)


def test_session_lifecycle(setup):
    db, state, manager = setup
    session = manager.start('M1', 'simulation')
    manager.record(result(session))
    ended = manager.finish()
    assert ended.status == 'completed'
    assert ended.correct_repetitions == 1
    assert db.get_session(session.session_id)['repetitions'] == 1
    assert state.get_latest_result().prediction == 'CORRECT'


def test_duplicate_rejected(setup):
    db, state, manager = setup
    session = manager.start('M1', 'simulation')
    manager.record(result(session))
    with pytest.raises(ValueError):
        manager.record(result(session))
    assert db.get_session(session.session_id)['repetitions'] == 1


def test_wrong_exercise_rejected(setup):
    db, state, manager = setup
    session = manager.start('M1', 'simulation')
    with pytest.raises(ValueError):
        manager.record(result(session, exercise='M2'))
    assert not db.get_repetitions(session.session_id)


def test_second_session_rejected(setup):
    _, _, manager = setup
    manager.start('M1', 'simulation')
    with pytest.raises(ValueError):
        manager.start('M2', 'simulation')


def test_record_after_finish_rejected(setup):
    _, _, manager = setup
    session = manager.start('M1', 'simulation')
    manager.finish('stopped')
    with pytest.raises(ValueError):
        manager.record(result(session))


def test_annotation_import(setup, tmp_path):
    db, _, _ = setup
    (tmp_path / 'reps.csv').write_text(
        'rep,motion,label,dir,t_start,t_go,t_end,ok\n'
        '1,MAP,,0,1,2,3,1\n'
        '2,M1,CORRECT,0,3,4,5,0\n'
        '3,M1,CORRECT,0,5,6,7,1\n'
        '4,M2,TOO_FAST,1,7,8,9,1\n', encoding='utf-8')
    first = import_recording(db, tmp_path)
    second = import_recording(db, tmp_path)
    assert first['new_repetitions'] == 2
    assert second['new_repetitions'] == 0
    assert db.get_statistics()['repetitions'] == 2
    for session in db.get_sessions():
        assert session['correct_repetitions'] == 0
        assert session['source'] == 'replay'
        for row in db.get_repetitions(session['session_id']):
            assert row['prediction'] is None
            assert row['confidence'] is None
            assert row['ground_truth'] is not None
