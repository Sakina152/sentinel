"""Load one institution's data folder into validated, versioned objects.

Layout (one folder per institution, so the engine stays bank-agnostic):

    data/institutions/<id>/
        institution.yaml
        fd_rates/<YYYY-MM-DD>.yaml       one file per version
        loans/<YYYY-MM-DD>.yaml
        credit_cards/<YYYY-MM-DD>.yaml
        mutual_funds/<YYYY-MM-DD>.yaml
        policies/*.md
    data/regulations/**/*.md             shared by all institutions
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import TypeVar

import yaml

from sentinel.kb.documents import Document, load_documents
from sentinel.kb.models import (CardBook, FDRateCard, FundBook, Institution, LoanBook,
                                Versioned)
from sentinel.kb.versioning import VersionHistory

T = TypeVar("T", bound=Versioned)


class _DecimalSafeLoader(yaml.SafeLoader):
    """YAML loader that reads floats as Decimal from their exact text.

    Plain yaml.safe_load turns 7.25 into a binary float first, which is
    already imprecise before we ever compute with it.
    """


_DecimalSafeLoader.add_constructor(
    "tag:yaml.org,2002:float",
    lambda loader, node: Decimal(loader.construct_scalar(node)),
)


class DataFileError(ValueError):
    pass


def read_yaml(path: Path) -> dict:
    with path.open(encoding="utf-8") as f:
        data = yaml.load(f, Loader=_DecimalSafeLoader)  # noqa: S506 - SafeLoader subclass
    if not isinstance(data, dict):
        raise DataFileError(f"{path}: expected a mapping at the top level")
    return data


def _load_history(folder: Path, model: type[T]) -> VersionHistory[T]:
    files = sorted(folder.glob("*.yaml"))
    if not files:
        raise DataFileError(f"no version files in {folder}")

    versions = []
    for path in files:
        try:
            version = model(**read_yaml(path))
        except ValueError as exc:
            raise DataFileError(f"{path}: {exc}") from exc
        # The file name must match the date inside it. This catches the classic
        # "copied last month's file and forgot to change the date" mistake.
        if path.stem != version.effective_from.isoformat():
            raise DataFileError(
                f"{path}: file name must be the effective date "
                f"({version.effective_from.isoformat()}.yaml)")
        versions.append(version)
    return VersionHistory(versions)


@dataclass(frozen=True)
class InstitutionData:
    institution: Institution
    fd_rates: VersionHistory[FDRateCard]
    loans: VersionHistory[LoanBook]
    credit_cards: VersionHistory[CardBook]
    mutual_funds: VersionHistory[FundBook]
    policies: list[Document]


def load_institution(folder: Path) -> InstitutionData:
    institution = Institution(**read_yaml(folder / "institution.yaml"))
    if institution.id != folder.name:
        raise DataFileError(f"{folder}: institution id {institution.id!r} must match folder name")

    return InstitutionData(
        institution=institution,
        fd_rates=_load_history(folder / "fd_rates", FDRateCard),
        loans=_load_history(folder / "loans", LoanBook),
        credit_cards=_load_history(folder / "credit_cards", CardBook),
        mutual_funds=_load_history(folder / "mutual_funds", FundBook),
        policies=load_documents(folder / "policies"),
    )


def load_regulations(folder: Path) -> list[Document]:
    return load_documents(folder)
