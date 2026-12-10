"""Private per-product signed PTB storage and irreversible child submission claims."""
import json
import os
import re
import sqlite3
import tempfile
from datetime import datetime, timezone
from pathlib import Path


def _component(value):
    name = str(value or '').strip()
    if name in {'', '.', '..'} or not re.fullmatch(r'[a-zA-Z0-9._-]+', name):
        raise ValueError('invalid signed transaction storage identifier')
    return name


class SignedTransactions:
    def __init__(self, directory):
        self.directory = directory

    def _path(self, execution, digest):
        return self.directory() / _component(execution) / (_component(digest) + '.json')

    def persist(self, record):
        path = self._path(record.get('execution_id') or 'unscoped', record.get('transaction_digest'))
        path.parent.mkdir(mode=0o700, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False) as target:
            try:
                json.dump(dict(record, utc_timestamp=datetime.now(timezone.utc).isoformat()), target)
                target.flush()
                os.fsync(target.fileno())
                os.replace(target.name, path)
            finally:
                Path(target.name).unlink(missing_ok=True)
        return path

    def load(self, execution_id, transaction_digest):
        path = self._path(execution_id, transaction_digest)
        if not path.is_file():
            return None
        record = json.loads(path.read_text())
        return record if isinstance(record, dict) else None

    def assert_available(self, execution, children):
        # Fail before re-building or signing on a later recovery attempt. The
        # unique INSERT in reserve() is still needed against concurrent owners.
        root = self.directory()
        # Before the claim ledger existed, a private signed artifact was the
        # durable evidence that a PTB *might* have been transmitted. Never
        # interpret a missing receipt or missing new ledger as non-submission.
        folder = root / _component(execution)
        if folder.exists():
            wanted = set(children)
            for artifact in folder.iterdir():
                if artifact.suffix != '.json':
                    continue
                record = json.loads(artifact.read_text())
                indices = record.get('child_indices')
                if record.get('execution_id') != execution or not isinstance(indices, list) or not indices or wanted.intersection(indices):
                    raise RuntimeError('PTB child already reserved by signed record; reconcile status without resubmitting')
        path = root / 'submission-claims.sqlite3'
        if not path.exists():
            return
        db = sqlite3.connect(path)
        try:
            for child in children:
                if db.execute('SELECT 1 FROM claims WHERE execution=? AND child=?',
                              (_component(execution), str(child))).fetchone():
                    raise RuntimeError('PTB child already reserved; reconcile status without resubmitting')
        finally:
            db.close()

    def reserve(self, record):
        # Persist *before* a possible send. Lost receipts and restarts do not
        # make a child eligible, even if a new build changes the PTB digest.
        root = self.directory()
        db = sqlite3.connect(root / 'submission-claims.sqlite3')
        try:
            with db:
                db.execute('CREATE TABLE IF NOT EXISTS claims (execution TEXT, child TEXT, digest TEXT NOT NULL, PRIMARY KEY (execution, child))')
                children = record['child_indices']
                if not children or any(not ((type(i) is int and i >= 0) or (isinstance(i, str) and i.startswith("order:") and len(i) > 6)) for i in children):
                    raise ValueError('missing or invalid PTB child indices')
                db.executemany('INSERT INTO claims VALUES (?,?,?)', [(_component(record['execution_id']), i, record['transaction_digest']) for i in children])
        except sqlite3.IntegrityError as exc:
            raise RuntimeError('PTB child already reserved; reconcile status without resubmitting') from exc
        finally:
            db.close()
