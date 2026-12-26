import json
from pathlib import Path

def test_meesho_profile_exists():
    rules_path = Path("config/rules.json")
    rules = json.loads(rules_path.read_text(encoding="utf-8"))

    assert "profiles" in rules
    assert "meesho" in rules["profiles"]