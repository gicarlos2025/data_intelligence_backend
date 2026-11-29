from hashlib import sha256

import pytest

from app.analytics.discovery import (
    FirstTableDetector,
    FixtureReader,
    HeuristicHeaderDetector,
    LocaleTypeInference,
)
from app.analytics.fixtures import FIXTURES
from app.analytics.structural_profile import ProfileResult, StructuralProfileProcedure
from app.core.config import get_settings


@pytest.mark.parametrize(
    ("fixture_key", "header_row", "records", "empty", "types", "mean"),
    [
        ("regular", 1, 3, 1, ["text", "integer", "boolean", "date"], "20"),
        (
            "displaced",
            4,
            4,
            3,
            ["text", "text", "decimal", "date"],
            "3.333333333333333333333333333",
        ),
        ("regional", 1, 3, 2, ["text", "decimal", "date", "text"], "600.00"),
    ],
)
def test_profile_matches_manually_calculated_fixture(
    fixture_key: str, header_row: int, records: int, empty: int, types: list[str], mean: str
) -> None:
    directory = get_settings().fixtures_dir
    procedure = StructuralProfileProcedure(directory)
    output = procedure.run(fixture_key)
    assert output == procedure.run(fixture_key)
    result = ProfileResult.model_validate(output)
    assert result.headerRow == header_row
    assert result.lastDataRow == header_row + records
    assert result.records == records
    assert result.columnCount == 4
    assert result.emptyCells == empty
    assert [column.type for column in result.columns] == types
    numeric = next(column.statistics for column in result.columns if column.statistics is not None)
    assert numeric.mean == mean
    assert result.sourceSha256 == sha256(FIXTURES[fixture_key].read(directory)).hexdigest()


def test_regional_metadata_and_formatting() -> None:
    result = ProfileResult.model_validate(
        StructuralProfileProcedure(get_settings().fixtures_dir).run("regional")
    )
    assert (result.encoding, result.delimiter, result.decimalSeparator) == ("cp1252", ";", ",")
    assert result.columns[0].name == "Referência"
    assert result.columns[0].type == "text"
    assert result.columns[1].statistics is not None
    assert result.columns[1].statistics.minimum == "-34.50"
    assert result.columns[1].statistics.maximum == "1234.50"


def test_displaced_table_bounds() -> None:
    fixture = FIXTURES["displaced"]
    raw = FixtureReader(fixture).read(fixture.read(get_settings().fixtures_dir))
    (region,) = FirstTableDetector(HeuristicHeaderDetector(LocaleTypeInference(fixture))).detect(
        raw
    )
    assert (region.first_row, region.last_row, region.width) == (4, 8, 4)
