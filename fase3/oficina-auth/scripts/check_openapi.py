"""Validate the repository's planned HTTP contract without starting a Function."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

from openapi_spec_validator import validate
from openapi_spec_validator.exceptions import OpenAPISpecValidatorError
from openapi_spec_validator.validation.exceptions import OpenAPIValidationError
import yaml


def reject_external_references(value: object) -> None:
    """Keep validation offline and prevent a specification from fetching URLs."""
    if isinstance(value, dict):
        reference = value.get("$ref")
        if reference is not None and (
            not isinstance(reference, str) or not reference.startswith("#/")
        ):
            raise ValueError("Only internal OpenAPI references starting with '#/' are allowed.")
        for child in value.values():
            reject_external_references(child)
    elif isinstance(value, list):
        for child in value:
            reject_external_references(child)


def main() -> int:
    repository = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--contract",
        type=Path,
        default=repository / "docs/fase3/contratos/autenticacao.openapi.yaml",
        help="Explicit OpenAPI file; defaults to the contract in this repository.",
    )
    args = parser.parse_args()
    contract = args.contract.resolve()
    try:
        specification = yaml.safe_load(contract.read_text(encoding="utf-8"))
        if not isinstance(specification, dict):
            raise ValueError("The OpenAPI document must be an object.")
        reject_external_references(specification)
        validate(specification, base_uri=contract.as_uri())
    except (OSError, ValueError, yaml.YAMLError, OpenAPISpecValidatorError, OpenAPIValidationError) as error:
        print(f"OpenAPI validation failed: {error}", file=sys.stderr)
        return 1
    print("OpenAPI contract is valid. Runtime and cloud deployment are not tested by this check.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
