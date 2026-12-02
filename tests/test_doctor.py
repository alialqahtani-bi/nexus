"""Tests for the doctor's .env handling (no database needed)."""
import importlib.util
from pathlib import Path

SPEC = importlib.util.spec_from_file_location(
    "doctor", Path(__file__).resolve().parents[1] / "scripts" / "doctor.py")
doctor = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(doctor)

FULL = {k: "x" for k in doctor.REQUIRED_KEYS + doctor.OPTIONAL_KEYS}


def test_read_env_file_ignores_comments_and_bom(tmp_path):
    f = tmp_path / ".env"
    f.write_text("﻿A=1\n# comment\n\nB = two\nbroken line\n", encoding="utf-8")
    assert doctor.read_env_file(f) == {"A": "1", "B": "two"}


def test_missing_env_file_gives_empty_dict(tmp_path):
    assert doctor.read_env_file(tmp_path / "nope.env") == {}


def test_all_keys_present_passes():
    statuses = [r[1] for r in doctor.check_env_keys(FULL)]
    assert statuses == ["PASS", "PASS"]


def test_missing_required_key_fails_and_names_it():
    values = dict(FULL, NEXUS_DB_NAME="")
    name, status, detail = doctor.check_env_keys(values)[0]
    assert status == "FAIL" and "NEXUS_DB_NAME" in detail


def test_missing_ai_key_is_only_a_warning():
    values = {k: v for k, v in FULL.items() if k != "GEMINI_API_KEY"}
    assert doctor.check_env_keys(values)[1][1] == "WARN"


def test_secret_values_never_appear_in_output():
    values = dict(FULL, NEXUS_APP_PASSWORD="s3cret-value", GEMINI_API_KEY="AIzaSECRET")
    text = " ".join(" ".join(r) for r in doctor.check_env_keys(values))
    assert "s3cret-value" not in text and "AIzaSECRET" not in text


def test_env_example_lists_every_required_key():
    example = Path(__file__).resolve().parents[1] / ".env.example"
    values = doctor.read_env_file(example)
    assert set(doctor.REQUIRED_KEYS) <= set(values)
