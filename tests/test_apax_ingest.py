"""Tests for apax_ingest: SIMATIC-AX package manifest (apax.yml / apax-lock.json)."""
from __future__ import annotations
from pathlib import Path

from graphify.apax_ingest import extract_apax_manifest, is_apax_manifest_path

FIXTURES = Path(__file__).parent / "fixtures"


def _labels(r):
    return [n["label"] for n in r["nodes"]]


def _depends_on(r):
    by_id = {n["id"]: n["label"] for n in r["nodes"]}
    return {
        (by_id.get(e["source"], e["source"]), by_id.get(e["target"], e["target"]))
        for e in r["edges"] if e["relation"] == "depends_on"
    }


def test_apax_yaml_no_error():
    r = extract_apax_manifest(FIXTURES / "apax.yml")
    assert "error" not in r


def test_apax_yaml_finds_self_package():
    r = extract_apax_manifest(FIXTURES / "apax.yml")
    assert any("@inxton/ax.axopen.app" in l for l in _labels(r))


def test_apax_yaml_finds_dependencies():
    r = extract_apax_manifest(FIXTURES / "apax.yml")
    assert any("@ax/simatic-clocks" in l for l in _labels(r))
    assert ("@inxton/ax.axopen.app", "@ax/simatic-clocks") in _depends_on(r)
    assert ("@inxton/ax.axopen.app", "@ax/system-math") in _depends_on(r)


def test_apax_yaml_dev_and_catalog():
    r = extract_apax_manifest(FIXTURES / "apax.yml")
    labels = " ".join(_labels(r))
    assert "@inxton/ax-sdk" in labels
    assert "@inxton/ax.catalog" in labels
    contexts = {e.get("context") for e in r["edges"] if e["relation"] == "depends_on"}
    assert "devDependencies" in contexts
    assert "catalogs" in contexts


def test_apax_lock_json_finds_dependencies():
    r = extract_apax_manifest(FIXTURES / "apax-lock.json")
    assert "error" not in r
    assert any("@inxton/ax.axopen.app" in l for l in _labels(r))
    assert ("@inxton/ax.axopen.app", "@ax/simatic-clocks") in _depends_on(r)


def test_apax_is_manifest_path():
    assert is_apax_manifest_path(Path("apax.yml"))
    assert is_apax_manifest_path(Path("apax-lock.json"))
    assert not is_apax_manifest_path(Path("other.yml"))


def test_apax_routed_by_get_extractor():
    from graphify.extract import _get_extractor
    assert _get_extractor(Path("/x/apax.yml")) is extract_apax_manifest
    assert _get_extractor(Path("/x/apax-lock.json")) is extract_apax_manifest


def test_apax_yaml_classified_as_code():
    from graphify.detect import classify_file, FileType
    assert classify_file(FIXTURES / "apax.yml") == FileType.CODE


def test_apax_malformed_returns_error():
    r = extract_apax_manifest(FIXTURES / "apax_does_not_exist.json")
    assert "error" in r
    assert r["nodes"] == [] and r["edges"] == []


def test_apax_no_dangling_edges():
    for fixture in ("apax.yml", "apax-lock.json"):
        r = extract_apax_manifest(FIXTURES / fixture)
        node_ids = {n["id"] for n in r["nodes"]}
        for e in r["edges"]:
            assert e["source"] in node_ids
            assert e["target"] in node_ids
