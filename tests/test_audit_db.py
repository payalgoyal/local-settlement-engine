from src.audit_db import AuditDB

def test_audit_db_returns_run_id(tmp_path):
    db = AuditDB(tmp_path / "test.db")

    run_id = db.record_run("hash_1", 1.0, {"matched": 2}, {}, {})

    assert run_id == 1

def test_duplicate_run_is_detected(tmp_path):
    db = AuditDB(tmp_path / "test.db")
    db.record_run("hash_1", 1.0, {"matched": 2}, {}, {})

    assert db.already_processed("hash_1") is True