from decimal import ROUND_HALF_EVEN, Context, localcontext
from hashlib import sha256
from pathlib import Path
from typing import Any, Final

import pandas as pd
from pydantic import BaseModel, JsonValue

from app.analytics.discovery import (
    FixtureReader,
    HeuristicHeaderDetector,
    LocaleTypeInference,
    _body,
    missing,
)
from app.analytics.fixtures import FIXTURES
from app.contracts import AnalysisProcedure, Cell, Header, LogicalType, RawTable

PROCEDURE_ID: Final = "structural-profile"
PROCEDURE_VERSION = "1.0.0"


class NumericStatistics(BaseModel):
    minimum: str
    maximum: str
    mean: str


class ColumnProfile(BaseModel):
    index: int
    name: str
    type: LogicalType
    empty: int
    statistics: NumericStatistics | None = None


class ProfileResult(BaseModel):
    procedureId: str
    procedureVersion: str
    schemaVersion: str
    synthetic: bool = True
    fileName: str
    sourceSha256: str
    sheet: str
    encoding: str | None
    delimiter: str | None
    decimalSeparator: str
    headerRow: int
    lastDataRow: int
    records: int
    columnCount: int
    emptyCells: int
    columns: list[ColumnProfile]
    limitations: list[str]


class PandasSchemaProfiler:
    def __init__(self, inference: LocaleTypeInference) -> None:
        self.inference = inference

    def columns(
        self, rows: tuple[tuple[Cell, ...], ...], names: tuple[str, ...]
    ) -> list[ColumnProfile]:
        frame = pd.DataFrame(rows, columns=list(names), dtype=object)
        result = []
        for index, name in enumerate(names, start=1):
            values = tuple(frame[name].tolist())
            present = tuple(value for value in values if not missing(value))
            logical_type = self.inference.infer(values)
            statistics = None
            if present and logical_type in {"integer", "decimal"}:
                numbers = [self.inference.decimal_value(value) for value in present]
                with localcontext(Context(prec=28, rounding=ROUND_HALF_EVEN)):
                    statistics = NumericStatistics(
                        minimum=format(min(numbers), "f"),
                        maximum=format(max(numbers), "f"),
                        mean=format(sum(numbers) / len(numbers), "f"),
                    )
            result.append(
                ColumnProfile(
                    index=index,
                    name=name,
                    type=logical_type,
                    empty=len(values) - len(present),
                    statistics=statistics,
                )
            )
        return result

    def profile(self, table: RawTable, header: Header) -> dict[str, JsonValue]:
        rows = _body(table, header.row, len(header.names))
        return {
            str(column.index): column.model_dump(mode="json")
            for column in self.columns(rows, header.names)
        }


class StructuralProfileProcedure:
    identifier = PROCEDURE_ID
    version = PROCEDURE_VERSION

    def __init__(self, directory: Path) -> None:
        self.directory = directory

    def run(self, fixture_key: str) -> dict[str, JsonValue]:
        fixture = FIXTURES[fixture_key]
        content = fixture.read(self.directory)
        table = FixtureReader(fixture).read(content)
        inference = LocaleTypeInference(fixture)
        header = HeuristicHeaderDetector(inference).detect(table)
        rows = _body(table, header.row, len(header.names))
        columns = PandasSchemaProfiler(inference).columns(rows, header.names)
        result = ProfileResult(
            procedureId=self.identifier,
            procedureVersion=self.version,
            schemaVersion="1.0.0",
            fileName=fixture.file_name,
            sourceSha256=sha256(content).hexdigest(),
            sheet=table.name,
            encoding=fixture.encoding if fixture.sheet is None else None,
            delimiter=fixture.delimiter if fixture.sheet is None else None,
            decimalSeparator=fixture.decimal,
            headerRow=header.row,
            lastDataRow=header.row + len(rows),
            records=len(rows),
            columnCount=len(columns),
            emptyCells=sum(column.empty for column in columns),
            columns=columns,
            limitations=[
                "Reconhece a primeira região compatível na aba selecionada.",
                "A detecção examina até 20 linhas iniciais e encerra a região na primeira linha vazia.",
                "A leitura aplica a configuração explícita de cada amostra; datas textuais usam ISO.",
                "As médias decimais usam até 28 dígitos de precisão.",
            ],
        )
        output: dict[str, Any] = result.model_dump(mode="json")
        return output


class DemoProcedureRegistry:
    def __init__(self, directory: Path) -> None:
        self.procedure = StructuralProfileProcedure(directory)

    def get(self, identifier: str) -> AnalysisProcedure:
        if identifier != self.procedure.identifier:
            raise KeyError(identifier)
        return self.procedure
