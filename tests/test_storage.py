"""Tests for core.storage — JSON files that survive crashes and damage."""

from __future__ import annotations

import pytest

from stock_video_tool.core import storage


def test_load_returns_empty_dict_when_missing(tmp_path):
    assert storage.load_json(tmp_path / "data.json") == ({}, None)


def test_write_then_load_round_trips(tmp_path):
    path = tmp_path / "nested" / "data.json"
    storage.write_json(path, {"a": 1})
    assert storage.load_json(path) == ({"a": 1}, None)


def test_damaged_file_is_kept_as_a_backup(tmp_path):
    path = tmp_path / "data.json"
    path.write_text('{"clip.mp4": {"title"')
    _, backup = storage.load_json(path)
    assert backup.read_text() == '{"clip.mp4": {"title"'


def test_non_object_json_counts_as_damaged(tmp_path):
    path = tmp_path / "data.json"
    path.write_text("[]")
    assert storage.load_json(path)[1] is not None


def test_failed_write_leaves_the_previous_file_intact(tmp_path):
    path = tmp_path / "data.json"
    storage.write_json(path, {"a": 1})
    with pytest.raises(TypeError):
        storage.write_json(path, {"a": object()})
    assert storage.load_json(path) == ({"a": 1}, None)


def test_write_keeps_the_file_permissions(tmp_path):
    path = tmp_path / "data.json"
    storage.write_json(path, {})
    path.chmod(0o600)
    storage.write_json(path, {"a": 1})
    assert path.stat().st_mode & 0o777 == 0o600
