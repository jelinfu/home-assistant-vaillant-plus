"""Tests validating translation key completeness across strings, zh-Hans, and en."""
from __future__ import annotations

import json
from pathlib import Path

from custom_components.vaillant_plus.binary_sensor import BINARY_SENSOR_DESCRIPTIONS, _BURN_DERIVED_SPECS
from custom_components.vaillant_plus.number import NUMBER_DESCRIPTIONS
from custom_components.vaillant_plus.sensor import SENSOR_DESCRIPTIONS
from custom_components.vaillant_plus.switch import SWITCH_DESCRIPTIONS

COMPONENT_DIR = (
    Path(__file__).resolve().parent.parent / "custom_components" / "vaillant_plus"
)


def _load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def test_translations_cover_all_entity_keys() -> None:
    strings = _load_json(COMPONENT_DIR / "strings.json")
    zh = _load_json(COMPONENT_DIR / "translations" / "zh-Hans.json")
    en = _load_json(COMPONENT_DIR / "translations" / "en.json")

    expected_sensor_keys = {d.translation_key for d in SENSOR_DESCRIPTIONS if d.translation_key} | {
        "burn_status_text",
        "last_update",
        "reconnect_count",
    }
    expected_binary_keys = {
        d.translation_key for d in BINARY_SENSOR_DESCRIPTIONS if d.translation_key
    } | {spec[0] for spec in _BURN_DERIVED_SPECS} | {"cloud_connected"}
    expected_number_keys = {d.translation_key for d in NUMBER_DESCRIPTIONS if d.translation_key}
    expected_switch_keys = {d.translation_key for d in SWITCH_DESCRIPTIONS if d.translation_key}

    for lang_name, payload in (("strings.json", strings), ("zh-Hans.json", zh), ("en.json", en)):
        entities = payload["entity"]
        assert expected_sensor_keys.issubset(entities["sensor"].keys()), lang_name
        assert expected_binary_keys.issubset(entities["binary_sensor"].keys()), lang_name
        assert expected_number_keys.issubset(entities["number"].keys()), lang_name
        assert expected_switch_keys.issubset(entities["switch"].keys()), lang_name
        assert "central_heating" in entities["climate"], lang_name
        assert "domestic_hot_water" in entities["water_heater"], lang_name
