"""Import accepted recorded annotations as historical ground truth, not predictions."""
import argparse
import csv
import hashlib
from collections import defaultdict
from pathlib import Path

from iot.database import Database
from iot.schemas import EXERCISES, SessionState, RepetitionResult

ROOT = Path(__file__).resolve().parent
LABELS = {'CORRECT', 'TOO_SMALL', 'TOO_FAST', 'COMPENSATION'}


def import_recording(database, session_dir):
    path = Path(session_dir) / 'reps.csv'
    digest = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
    groups = defaultdict(list)
    with path.open(encoding='utf-8-sig', newline='') as file:
        for row in csv.DictReader(file):
            if row['ok'].strip() != '1' or row['motion'] not in EXERCISES:
                continue
            if row['label'] not in LABELS:
                raise ValueError(f"Unexpected annotation: {row['label']}")
            groups[row['motion']].append(row)
    # Validate every result before writing anything.
    batches = []
    for exercise, rows in groups.items():
        sid = f'recorded-{digest}-{exercise}'
        results = [RepetitionResult(source='replay', session_id=sid,
                   exercise=exercise, repetition=i, direction=row['dir'],
                   ground_truth=row['label'], t_start=float(row['t_start']),
                   t_end=float(row['t_end'])) for i, row in enumerate(rows, 1)]
        batches.append((sid, exercise, results))
    inserted = 0
    for sid, exercise, results in batches:
        if database.get_session(sid) is None:
            database.save_session(SessionState(session_id=sid, exercise=exercise,
                                  status='running'), source='replay')
        for result in results:
            inserted += int(database.save_repetition(result))
        stored = database.get_repetitions(sid)
        # Recording timestamps are relative, not UTC; leave session dates unknown.
        database.save_session(SessionState(session_id=sid, exercise=exercise,
                              status='completed', repetitions=len(stored),
                              correct_repetitions=sum(r['prediction'] == 'CORRECT' for r in stored)),
                              source='replay')
    return {'exercise_groups': len(batches), 'accepted_annotations': sum(len(b[2]) for b in batches),
            'new_repetitions': inserted}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--session', default=ROOT / 'data' / 'P01_S1', type=Path)
    parser.add_argument('--database', default=ROOT / 'runtime' / 'myocontrol.db', type=Path)
    args = parser.parse_args()
    print(import_recording(Database(args.database), args.session))


if __name__ == '__main__':
    main()
