# Copyright (c) Microsoft. All rights reserved.

"""Regenerate the AHP wire models from the pinned upstream JSON Schemas.

Run from ``python/packages/ahp``::

    uv run poe generate-wire-models

The script downloads the pinned Microsoft Agent Host Protocol revision, checks the schema hashes, merges the
schema definitions, and runs the pinned ``datamodel-code-generator`` over them. It writes
``agent_framework_ahp/wire/_generated.py``. Never edit that file by hand.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import subprocess  # ruff: ignore[suspicious-subprocess-import]
import sys
import tarfile
import tempfile
import urllib.request
from importlib.metadata import version
from pathlib import Path
from typing import Any, cast

AHP_REPOSITORY = "microsoft/agent-host-protocol"
AHP_REVISION = "47e5e83367002182b13cbd5acb6587790edda77a"
AHP_PROTOCOL_VERSION = "1.2.0"
GENERATOR_VERSION = "0.112.0"

# SHA-256 of each upstream schema at AHP_REVISION. A mismatch means the download is not the pinned source.
SCHEMA_SHA256 = {
    "state": "2cda8b23e25a44f33e64d8064d9e58441f6c13305b24c72c6f71cdaf62b30e7d",
    "actions": "d3dae6de6db6e1878adc47b5bbb9bad1f5f9f52a810e0d60908d8c77f74a69f5",
    "commands": "77ab68e18b3ecdd5b527590fc3c0d1ca8de3a2f3c3142a454562ecd3ac435c3b",
    "notifications": "2ef23e19080c3bc686cbca72e1c4da5971fcee36552112e0377b33832737b9f1",
    "errors": "7da6bd950b91868ebfd19d895c4eacfd5885c7b5a9fd6a4b587e4567ecdee75f",
}

# Unions that the handwritten codec routes (see agent_framework_ahp/_routing.py). The generated union keeps the
# variant list under ``<Name>Variants``; references to ``<Name>`` use the routed type instead.
ROUTED_UNIONS = ("StateAction", "ChatAction", "Turn")

GENERATOR_FLAGS = (
    "--input-file-type",
    "jsonschema",
    "--output-model-type",
    "pydantic_v2.BaseModel",
    "--target-python-version",
    "3.11",
    "--infer-union-discriminators",
    "--use-annotated",
    "--enum-field-as-literal",
    "all",
    "--open-enums",
    "all",
    "--disable-timestamp",
    "--formatters",
    "builtin",
    "--base-class",
    "agent_framework_ahp._base.WireModel",
)

PRESERVING_BASE_CLASS = "agent_framework_ahp._base.PreservingWireModel"

PACKAGE_DIR = Path(__file__).resolve().parent.parent
OUTPUT_DIR = PACKAGE_DIR / "agent_framework_ahp" / "wire"

_JSDOC_EXPORT = re.compile(
    r"/\*\*(?P<doc>(?:(?!\*/).)*)\*/\s*export\s+(?:declare\s+)?(?:interface|type|const\s+enum|enum)\s+(?P<name>\w+)",
    re.DOTALL,
)


def _download_source(revision: str) -> tuple[dict[str, bytes], dict[str, str]]:
    url = f"https://codeload.github.com/{AHP_REPOSITORY}/tar.gz/{revision}"
    with urllib.request.urlopen(url, timeout=120) as response:
        archive = response.read()
    schemas: dict[str, bytes] = {}
    typescript: dict[str, str] = {}
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
        for member in tar.getmembers():
            if not member.isfile():
                continue
            relative = member.name.split("/", 1)[1]
            extracted = tar.extractfile(member)
            if extracted is None:
                continue
            if relative.startswith("schema/") and relative.endswith(".schema.json"):
                schemas[relative.removeprefix("schema/").removesuffix(".schema.json")] = extracted.read()
            elif relative.startswith("types/") and relative.endswith(".ts") and "/test-cases/" not in relative:
                typescript[relative] = extracted.read().decode("utf-8")
    return schemas, typescript


def _merge_definitions(schemas: dict[str, bytes]) -> dict[str, Any]:
    definitions: dict[str, Any] = {}
    for name, expected in SCHEMA_SHA256.items():
        content = schemas.get(name)
        if content is None:
            raise SystemExit(f"Missing schema/{name}.schema.json at {AHP_REVISION}.")
        actual = hashlib.sha256(content).hexdigest()
        if actual != expected:
            raise SystemExit(f"schema/{name}.schema.json hash {actual} does not match the pinned {expected}.")
        # The schemas repeat shared definitions. Only `AhpErrorCode` differs: errors.schema.json lists the known
        # codes, the others accept any integer. Keeping the first (open) definition accepts future error codes.
        for key, value in json.loads(content)["$defs"].items():
            definitions.setdefault(key, value)
    for name in ROUTED_UNIONS:
        definitions[f"{name}Variants"] = definitions[name]
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "AhpWireModels",
        "$defs": dict(sorted(definitions.items())),
    }


def _preserved_type_names(typescript: dict[str, str]) -> list[str]:
    """Return the declarations upstream marks with ``@preserveUnknownMembers``."""
    names: set[str] = set()
    for source in typescript.values():
        for match in _JSDOC_EXPORT.finditer(source):
            doc = match.group("doc")
            if "@preserveUnknownMembers" in doc and "@module" not in doc:
                names.add(match.group("name"))
    return sorted(names)


def _mark_preserving(schema: Any) -> None:
    """Make every object schema inside a preserved declaration keep unknown keys.

    Inline objects and inline union variants have no definition of their own, so they share the annotation of the
    declaration that contains them. ``$ref`` targets keep their own setting.
    """
    if isinstance(schema, dict):
        node = cast(dict[str, Any], schema)
        if "properties" in node or node.get("type") == "object" or "allOf" in node:
            node["customBasePath"] = PRESERVING_BASE_CLASS
        for value in node.values():
            _mark_preserving(value)
    elif isinstance(schema, list):
        for item in cast(list[Any], schema):
            _mark_preserving(item)


def _generated_names(source: str) -> list[str]:
    return sorted(set(re.findall(r"^class (\w+)\(", source, flags=re.MULTILINE)))


def generate(output_dir: Path) -> None:
    """Download the pinned source, run the generator, and write ``_generated.py`` and ``__init__.py``."""
    output = output_dir / "_generated.py"
    installed = version("datamodel-code-generator")
    if installed != GENERATOR_VERSION:
        raise SystemExit(f"datamodel-code-generator {GENERATOR_VERSION} is required, found {installed}.")

    schemas, typescript = _download_source(AHP_REVISION)
    merged = _merge_definitions(schemas)
    preserved = [name for name in _preserved_type_names(typescript) if name in merged["$defs"]]
    for name in preserved:
        _mark_preserving(merged["$defs"][name])

    with tempfile.TemporaryDirectory() as temp:
        temp_dir = Path(temp)
        schema_path = temp_dir / "ahp.schema.json"
        schema_path.write_text(json.dumps(merged, indent=1), encoding="utf-8")
        type_overrides = temp_dir / "type_overrides.json"
        type_overrides.write_text(
            json.dumps({name: f"agent_framework_ahp._routing.{name}" for name in ROUTED_UNIONS}), encoding="utf-8"
        )
        raw_output = temp_dir / "generated.py"
        subprocess.run(  # ruff: ignore[subprocess-without-shell-equals-true] - fixed arguments
            [
                sys.executable,
                "-m",
                "datamodel_code_generator",
                "--input",
                str(schema_path),
                "--output",
                str(raw_output),
                *GENERATOR_FLAGS,
                "--type-overrides",
                str(type_overrides),
            ],
            check=True,
        )
        body = raw_output.read_text(encoding="utf-8")

    # Drop the generator's own header and the placeholder root model for the merged document.
    body = body[body.index("from __future__") :]
    body = re.sub(r"\n\nclass AhpWireModels\(RootModel\[Any\]\):\n    root: [^\n]+\n", "\n", body)
    body = re.sub(r"\n{4,}", "\n\n\n", body)
    names = _generated_names(body)
    header = (
        "# Copyright (c) Microsoft. All rights reserved.\n"
        "# ruff: noqa\n"
        "# pyright: reportIncompatibleVariableOverride=false\n"
        "#\n"
        "# Generated by scripts/generate_wire_models.py. Do not edit.\n"
        f"#   source:    https://github.com/{AHP_REPOSITORY}/tree/{AHP_REVISION}/schema\n"
        f"#   protocol:  {AHP_PROTOCOL_VERSION}\n"
        f"#   generator: datamodel-code-generator {GENERATOR_VERSION}\n"
        f"#   flags:     {' '.join(GENERATOR_FLAGS)}\n"
        "#              --type-overrides <routed unions>; customBasePath on @preserveUnknownMembers schemas\n\n"
    )
    footer = "\n__all__ = [\n" + "".join(f'    "{name}",\n' for name in names) + "]\n"
    output.write_text(header + body.rstrip() + "\n" + footer, encoding="utf-8", newline="\n")
    _write_namespace(output_dir / "__init__.py", names)
    print(f"Wrote {len(names)} models to {output} ({len(preserved)} declarations preserve unknown members).")  # ruff: ignore[print]


def _write_namespace(path: Path, names: list[str]) -> None:
    """Write the public ``wire`` namespace with explicit imports of every generated model."""
    routed = ["ChatAction", "StateAction", "Turn", "UnknownAction"]

    def isort_key(name: str) -> tuple[int, str]:
        # Match Ruff's isort-style ordering: constants, then classes, then variables.
        return (0 if name.isupper() else 1 if name[0].isupper() else 2, name)

    exports = sorted({*names, *routed}, key=isort_key)
    # Ruff compares imported names case-insensitively, but `__all__` entries case-sensitively.
    names = sorted(names, key=lambda name: (isort_key(name)[0], name.lower(), name))
    content = (
        "# Copyright (c) Microsoft. All rights reserved.\n"
        "#\n"
        "# Generated by scripts/generate_wire_models.py. Do not edit.\n\n"
        '"""Generated AHP wire models plus the handwritten routed unions.\n\n'
        "``StateAction``, ``ChatAction``, and ``Turn`` are routed unions. Their generated variant lists are\n"
        '``StateActionVariants``, ``ChatActionVariants``, and ``TurnVariants``.\n"""\n\n'
        "from __future__ import annotations\n\n"
        f"from .._routing import {', '.join(routed)}\n"
        "from ._generated import (\n" + "".join(f"    {name},\n" for name in names) + ")\n\n"
        "__all__ = [\n" + "".join(f'    "{name}",\n' for name in exports) + "]\n"
    )
    path.write_text(content, encoding="utf-8", newline="\n")


def main() -> None:
    """Parse arguments and regenerate the wire models."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=OUTPUT_DIR,
        help="Directory that receives the generated _generated.py and __init__.py.",
    )
    output_dir: Path = parser.parse_args().output_dir
    output_dir.mkdir(parents=True, exist_ok=True)
    generate(output_dir)


if __name__ == "__main__":
    main()
