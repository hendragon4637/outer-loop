import hashlib
import sqlite3

import pytest

from outer_loop.raib_staging_spool import enqueue, validate, verified_bytes


def item():
    return dict(title="Chart", publisher="Test", revision="1", source_url="https://example.org/chart",
                rights_url="https://example.org/license", rights_receipt="test right",
                rights_confirmed=True, license="CC0-1.0", sha256="0" * 64, domain="charts")


def test_queue_replay_and_conflict():
    with sqlite3.connect(":memory:") as db:
        db.execute("create table jobs(key primary key,body,status,attempts,receipt)")
        enqueue(db, item())
        enqueue(db, item())
        assert db.execute("select status,attempts from jobs").fetchall() == [("QUEUED", 0)]
        with pytest.raises(ValueError, match="conflicting"):
            enqueue(db, item() | {"revision": "2"})


def test_rights_hold():
    with pytest.raises(ValueError, match="rights hold"):
        validate(item() | {"rights_confirmed": False})


def test_source_integrity_and_links(tmp_path):
    f = tmp_path / "source.json"
    f.write_bytes(b'{"$schema":"https://vega.github.io/schema/vega-lite/v6.json"}')
    h = hashlib.sha256(f.read_bytes()).hexdigest()
    assert verified_bytes(f, h) == f.read_bytes()
    with pytest.raises(ValueError, match="SHA-256"):
        verified_bytes(f, "0" * 64)
    link = tmp_path / "link.json"
    link.symlink_to(f)
    with pytest.raises(OSError):
        verified_bytes(link, h)
