import json
from pathlib import Path

PACKAGE = Path(__file__).parent.parent / "custom_components" / "energy_prices"


def test_manifest_domain_matches_package_directory() -> None:
    manifest = json.loads((PACKAGE / "manifest.json").read_text(encoding="utf-8"))

    assert manifest["domain"] == PACKAGE.name
    assert manifest["version"]
