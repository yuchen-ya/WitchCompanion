# /// script
# requires-python = ">=3.12"
# dependencies = ["UnityPy==1.25.4"]
# ///
"""Extract installed game tables with Python and UnityPy."""

import argparse
import csv
import io
from pathlib import Path
import re

import UnityPy


OUTPUT = Path(__file__).resolve().parents[1] / "reference" / "game-data" / "raw"
ADDRESSABLES = (
    Path("Witch's Apocalyptic Journey_Data")
    / "StreamingAssets" / "aa" / "StandaloneWindows64"
)


def bundle_objects(bundle, asset_type):
    environment = UnityPy.load(str(bundle))
    objects = [obj for obj in environment.objects if obj.type.name == asset_type]
    if not objects:
        raise ValueError(f"No {asset_type} assets in {bundle}")
    return objects


def add_table(tables, directory, name, content):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
        raise ValueError(f"Invalid table name: {name!r}")
    path = directory / f"{name}.csv"
    if path in tables:
        raise ValueError(f"Duplicate table: {path}")
    tables[path] = content


def extract_configs(config_root, tables):
    for group, output in (("data", OUTPUT), ("text", OUTPUT / "text")):
        bundles = sorted((config_root / group).glob("*.bundle"))
        if not bundles:
            raise FileNotFoundError(f"No configuration bundles in {config_root / group}")
        for bundle in bundles:
            for obj in bundle_objects(bundle, "TextAsset"):
                asset = obj.read()
                content = asset.m_Script.encode("utf-8", errors="surrogateescape")
                add_table(tables, output, asset.m_Name, content)


def extract_localization(addressables, tables):
    shared_bundle = addressables / "localization-assets-shared_assets_all.bundle"
    shared_tables = {
        obj.path_id: obj.read_typetree()
        for obj in bundle_objects(shared_bundle, "MonoBehaviour")
    }
    for language, locale in (("simplified", "zh-CN"), ("traditional", "zh-Hant")):
        bundle = addressables / (
            f"localization-string-tables-chinese({language})({locale.lower()})_assets_all.bundle"
        )
        for obj in bundle_objects(bundle, "MonoBehaviour"):
            data = obj.read_typetree()
            shared = shared_tables[data["m_SharedData"]["m_PathID"]]
            keys = {entry["m_Id"]: entry["m_Key"] for entry in shared["m_Entries"]}
            output = io.StringIO(newline="")
            writer = csv.writer(output)
            writer.writerow(("Id", "Key", "Text"))
            for entry in data["m_TableData"]:
                entry_id = entry["m_Id"]
                writer.writerow((entry_id, keys[entry_id], entry["m_Localized"]))
            add_table(
                tables, OUTPUT / "localization" / locale,
                shared["m_TableCollectionName"], output.getvalue().encode("utf-8-sig"),
            )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("game_directory", type=Path, help="Steam game installation directory")
    args = parser.parse_args()
    addressables = args.game_directory / ADDRESSABLES
    if not addressables.is_dir():
        parser.error(f"Game asset directory not found: {addressables}")

    tables = {}
    extract_configs(addressables / "dataconfig_assets_dataconfigs", tables)
    extract_localization(addressables, tables)

    for path, content in tables.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    print(f"Extracted {len(tables)} tables to {OUTPUT}")


if __name__ == "__main__":
    main()
