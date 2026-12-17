import json

import worker
from server.models import AppDefinition, Job
from tests.conftest import make_media_item


def _make_job(db_session, test_user, items):
    app = AppDefinition(
        name="sparagmos",
        display_name="Sparagmos",
        image="ghcr.io/a-u-supply/sparagmos:latest",
        manifest="",
    )
    db_session.add(app)
    db_session.flush()

    job = Job(
        id="job-1",
        app_name="sparagmos",
        status="pending",
        input_items=json.dumps([item.id for item in items]),
        params=json.dumps({"processing_mode": "recipe", "recipe": "glim-hybrid"}),
        created_by=test_user.id,
    )
    db_session.add(job)
    db_session.commit()
    db_session.refresh(job)
    return job


def test_prepare_input_clears_stale_files_from_previous_attempt(
    db_session, test_user, tmp_path, monkeypatch
):
    monkeypatch.setattr(worker, "JOB_DATA_DIR", tmp_path / "jobs")
    monkeypatch.setattr(worker, "SEARCH_MEDIA_DIR", tmp_path / "search")

    media_dir = tmp_path / "search" / "image"
    media_dir.mkdir(parents=True)
    (media_dir / "image.png").write_bytes(b"one")
    (media_dir / "Image from iOS.jpg").write_bytes(b"two")

    first = make_media_item(
        db_session, filename="image.png", file_path="image/image.png"
    )
    second = make_media_item(
        db_session, filename="Image from iOS.jpg", file_path="image/Image from iOS.jpg"
    )
    job = _make_job(db_session, test_user, [first, second])

    stale_input = worker.JOB_DATA_DIR / job.id / "input"
    stale_input.mkdir(parents=True)
    (stale_input / "image.png").write_bytes(b"old")
    (stale_input / "image_1.png").write_bytes(b"old")
    (stale_input / "Image from iOS.jpg").write_bytes(b"old")
    (stale_input / "Image from iOS_1.jpg").write_bytes(b"old")

    worker._prepare_input(job, {}, db_session)

    input_dir = worker.JOB_DATA_DIR / job.id / "input"
    assert sorted(p.name for p in input_dir.iterdir()) == [
        "Image from iOS.jpg",
        "image.png",
    ]
    assert (input_dir / "image.png").read_bytes() == b"one"
    assert (input_dir / "Image from iOS.jpg").read_bytes() == b"two"

    manifest = json.loads((worker.JOB_DATA_DIR / job.id / "job.json").read_text())
    assert len(manifest["input_files"]) == 2


def test_prepare_input_dedupes_filenames_within_one_attempt(
    db_session, test_user, tmp_path, monkeypatch
):
    monkeypatch.setattr(worker, "JOB_DATA_DIR", tmp_path / "jobs")
    monkeypatch.setattr(worker, "SEARCH_MEDIA_DIR", tmp_path / "search")

    media_dir = tmp_path / "search" / "image"
    media_dir.mkdir(parents=True)
    (media_dir / "a.png").write_bytes(b"a")
    (media_dir / "b.png").write_bytes(b"b")

    first = make_media_item(db_session, filename="image.png", file_path="image/a.png")
    second = make_media_item(db_session, filename="image.png", file_path="image/b.png")
    job = _make_job(db_session, test_user, [first, second])

    worker._prepare_input(job, {}, db_session)

    input_dir = worker.JOB_DATA_DIR / job.id / "input"
    assert sorted(p.name for p in input_dir.iterdir()) == ["image.png", "image_1.png"]
    assert (input_dir / "image.png").read_bytes() == b"a"
    assert (input_dir / "image_1.png").read_bytes() == b"b"
