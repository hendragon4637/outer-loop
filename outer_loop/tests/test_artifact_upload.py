from pathlib import Path
import pytest
from outer_loop.artifact_upload import resolve_upload_file


def test_accepts_file_inside_upload_root(tmp_path, monkeypatch):
    root = tmp_path / "uploads"
    root.mkdir()
    (root / "image.png").write_bytes(b"png")
    monkeypatch.setenv("OUTER_LOOP_ARTIFACT_UPLOAD_DIR", str(root))
    assert resolve_upload_file("image.png", base_dir=tmp_path) == root / "image.png"


def test_rejects_path_traversal(tmp_path, monkeypatch):
    root = tmp_path / "uploads"
    root.mkdir()
    outside = tmp_path / "secret.txt"
    outside.write_text("secret")
    monkeypatch.setenv("OUTER_LOOP_ARTIFACT_UPLOAD_DIR", str(root))
    with pytest.raises(ValueError):
        resolve_upload_file(str(outside), base_dir=tmp_path)


def test_rejects_symlink_escape(tmp_path, monkeypatch):
    root = tmp_path / "uploads"
    root.mkdir()
    outside = tmp_path / "secret.txt"
    outside.write_text("secret")
    (root / "link.txt").symlink_to(outside)
    monkeypatch.setenv("OUTER_LOOP_ARTIFACT_UPLOAD_DIR", str(root))
    with pytest.raises(ValueError):
        resolve_upload_file("link.txt", base_dir=tmp_path)
