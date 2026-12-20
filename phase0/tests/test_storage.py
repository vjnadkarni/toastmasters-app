import pytest

from coach import storage
from coach.db import Database, now_iso


@pytest.fixture
def db(tmp_path):
    return Database(tmp_path / "test.db")


def add(db, tmp_path, name, size, keep=False, recorded_at="2026-12-01T10:00:00", status="done"):
    sid = db.insert("sessions", {"title": name, "created_at": now_iso()})
    rid = db.insert("recordings", {
        "session_id": sid, "name": name, "source": "files", "media_type": "video",
        "original_size_bytes": size, "keep": int(keep), "recorded_at": recorded_at, "status": status,
    })
    folder = storage.recording_dir(tmp_path / "rec", rid)
    folder.mkdir(parents=True)
    f = folder / "original.mp4"
    f.write_bytes(b"x")
    db.update("recordings", rid, {"original_path": str(f)})
    return rid


def test_eviction_removes_oldest_unkept_first(db, tmp_path):
    add(db, tmp_path, "oldest-kept", 4, keep=True, recorded_at="2026-12-01T09:00:00")
    add(db, tmp_path, "old", 3, recorded_at="2026-12-02T09:00:00")
    add(db, tmp_path, "newer", 2, recorded_at="2026-12-03T09:00:00")
    victims = storage.plan_eviction(db, limit_bytes=10, incoming_bytes=3)
    assert [v["name"] for v in victims] == ["old"]


def test_no_eviction_when_it_fits(db, tmp_path):
    add(db, tmp_path, "a", 3)
    assert storage.plan_eviction(db, limit_bytes=10, incoming_bytes=5) == []


def test_storage_full_when_only_kept_recordings_remain(db, tmp_path):
    add(db, tmp_path, "kept", 8, keep=True)
    with pytest.raises(storage.StorageFull):
        storage.plan_eviction(db, limit_bytes=10, incoming_bytes=5)


def test_recording_being_analysed_is_not_evicted(db, tmp_path):
    add(db, tmp_path, "busy", 8, status="processing")
    with pytest.raises(storage.StorageFull):
        storage.plan_eviction(db, limit_bytes=10, incoming_bytes=5)


def test_kept_recording_cannot_be_deleted(db, tmp_path):
    rid = add(db, tmp_path, "kept", 5, keep=True)
    rec = db.recording(rid)
    with pytest.raises(storage.KeptRecording):
        storage.delete_files(db, tmp_path / "rec", rec)
    with pytest.raises(storage.KeptRecording):
        storage.delete_everything(db, tmp_path / "rec", rec)
    assert db.recording(rid)["original_path"]


def test_delete_files_keeps_derived_data(db, tmp_path):
    rid = add(db, tmp_path, "a", 5)
    db.insert("transcripts", {"recording_id": rid, "model_name": "m", "prompt_version": "v1", "raw_json": "{}", "created_at": now_iso()})
    storage.delete_files(db, tmp_path / "rec", db.recording(rid))
    rec = db.recording(rid)
    assert rec["file_deleted_at"] and rec["original_path"] is None
    assert storage.stored_bytes(rec) == 0
    assert db.latest("transcripts", rid)


def test_delete_everything_removes_derived_data(db, tmp_path):
    rid = add(db, tmp_path, "a", 5)
    db.insert("transcripts", {"recording_id": rid, "model_name": "m", "prompt_version": "v1", "raw_json": "{}", "created_at": now_iso()})
    storage.delete_everything(db, tmp_path / "rec", db.recording(rid))
    assert db.recording(rid) is None
    assert db.latest("transcripts", rid) is None
    assert not storage.recording_dir(tmp_path / "rec", rid).exists()


def test_usage_totals(db, tmp_path):
    add(db, tmp_path, "a", 3)
    add(db, tmp_path, "b", 4)
    u = storage.usage(db, 10)
    assert u["used_bytes"] == 7 and u["free_bytes"] == 3
