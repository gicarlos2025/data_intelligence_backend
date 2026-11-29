import csv
import re
from contextlib import closing
from datetime import date, datetime
from decimal import Decimal
from io import BytesIO, StringIO

from openpyxl import load_workbook

from app.analytics.fixtures import Fixture
from app.contracts import Cell, Header, LogicalType, RawTable, Row, TableRegion

MAX_ROWS = 500
MAX_COLUMNS = 60
HEADER_WINDOW = 20


def missing(value: Cell) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


class FixtureReader:
    def __init__(self, fixture: Fixture) -> None:
        self.fixture = fixture

    def read(self, content: bytes) -> RawTable:
        rows: tuple[Row, ...]
        if self.fixture.sheet is None:
            decoded = content.decode(self.fixture.encoding)
            rows = tuple(
                tuple(row)
                for row in csv.reader(
                    StringIO(decoded, newline=""), delimiter=self.fixture.delimiter, strict=True
                )
            )
            name = "Arquivo delimitado"
        else:
            name = self.fixture.sheet
            with closing(load_workbook(BytesIO(content), read_only=True, data_only=False)) as book:
                sheet = book[name]
                if (sheet.max_row or 0) > MAX_ROWS or (sheet.max_column or 0) > MAX_COLUMNS:
                    raise ValueError("Amostra excede os limites da demonstração")
                entries: list[Row] = []
                for row in sheet.iter_rows(
                    max_row=min(sheet.max_row or MAX_ROWS, MAX_ROWS),
                    max_col=min(sheet.max_column or MAX_COLUMNS, MAX_COLUMNS),
                ):
                    values: list[Cell] = []
                    for cell in row:
                        value = cell.value
                        if cell.data_type in {"f", "e"}:
                            raise ValueError("Amostras devem conter valores, sem fórmulas ou erros")
                        if value is not None and not isinstance(value, str | int | float | date):
                            raise ValueError("Tipo de célula fora da demonstração")
                        values.append(value)
                    entries.append(tuple(values))
                rows = tuple(entries)
        if not rows or len(rows) > MAX_ROWS or any(len(row) > MAX_COLUMNS for row in rows):
            raise ValueError("Amostra vazia ou acima dos limites da demonstração")
        return RawTable(name, rows)


class LocaleTypeInference:
    def __init__(self, fixture: Fixture) -> None:
        self.decimal = fixture.decimal
        self.thousands = fixture.thousands
        group = re.escape(self.thousands)
        fraction = re.escape(self.decimal)
        self.number = re.compile(
            rf"[+-]?(?:0|[1-9][0-9]*|[1-9][0-9]{{0,2}}(?:{group}[0-9]{{3}})+)"
            rf"(?:{fraction}[0-9]+)?\Z"
        )

    def decimal_value(self, value: Cell) -> Decimal:
        if isinstance(value, str):
            return Decimal(value.strip().replace(self.thousands, "").replace(self.decimal, "."))
        return Decimal(str(value))

    def classify(self, value: Cell) -> LogicalType:
        if missing(value):
            return "empty"
        if isinstance(value, bool):
            return "boolean"
        if isinstance(value, datetime):
            return "date" if value.time() == datetime.min.time() else "datetime"
        if isinstance(value, date):
            return "date"
        if isinstance(value, int):
            return "integer"
        if isinstance(value, float | Decimal):
            return "decimal"
        if isinstance(value, str):
            stripped = value.strip()
            if self.number.fullmatch(stripped):
                return "decimal" if self.decimal in stripped else "integer"
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", stripped):
                try:
                    date.fromisoformat(stripped)
                except ValueError:
                    return "text"
                return "date"
        return "text"

    def infer(self, values: tuple[Cell, ...]) -> LogicalType:
        types = {self.classify(value) for value in values} - {"empty"}
        if types <= {"integer", "decimal"} and "decimal" in types:
            return "decimal"
        if types <= {"date", "datetime"} and "datetime" in types:
            return "datetime"
        return next(iter(types)) if len(types) == 1 else "text" if types else "empty"


def _body(table: RawTable, header_row: int, width: int) -> tuple[Row, ...]:
    rows: list[Row] = []
    for row in table.rows[header_row:]:
        selected = (row + (None,) * width)[:width]
        if all(missing(value) for value in selected):
            break
        rows.append(selected)
    return tuple(rows)


class HeuristicHeaderDetector:
    def __init__(self, inference: LocaleTypeInference) -> None:
        self.inference = inference

    def detect(self, table: RawTable) -> Header:
        candidates: list[tuple[tuple[int, int, int], Header]] = []
        for index, raw in enumerate(table.rows[:HEADER_WINDOW], start=1):
            width = max(
                (i for i, value in enumerate(raw, start=1) if not missing(value)), default=0
            )
            if width < 2:
                continue
            labels = tuple(str(value).strip() for value in raw[:width])
            valid = all(
                isinstance(value, str) and self.inference.classify(value) == "text"
                for value in raw[:width]
            )
            if not valid or len(set(label.casefold() for label in labels)) != width:
                continue
            body = _body(table, index, width)[:5]
            if not body:
                continue
            evidence = sum(
                self.inference.classify(value) not in {"text", "empty"}
                for row in body
                for value in row
            )
            candidates.append(((evidence, width, -index), Header(index, labels)))
        if not candidates:
            raise ValueError("Cabeçalho demonstrativo não reconhecido")
        return max(candidates, key=lambda candidate: candidate[0])[1]


class FirstTableDetector:
    def __init__(self, header_detector: HeuristicHeaderDetector) -> None:
        self.header_detector = header_detector

    def detect(self, table: RawTable) -> tuple[TableRegion, ...]:
        header = self.header_detector.detect(table)
        rows = _body(table, header.row, len(header.names))
        return (TableRegion(table.name, header.row, header.row + len(rows), len(header.names)),)
