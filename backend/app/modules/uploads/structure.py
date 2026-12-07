import csv
from collections import Counter
from collections.abc import Iterator
from contextlib import closing
from datetime import date, time, timedelta
from io import BytesIO, StringIO
from itertools import islice
from math import isfinite
from typing import Literal
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from openpyxl import load_workbook
from openpyxl.utils.cell import get_column_letter
from openpyxl.utils.exceptions import InvalidFileException
from pydantic import BaseModel, Field

from app.analytics.discovery import HEADER_WINDOW
from app.core.errors import AppError
from app.modules.uploads.service import FileView
from app.modules.uploads.validation import decode_text

MAX_SHEETS = 16
MAX_ROWS = 1000
MAX_COLUMNS = 64
MAX_REGIONS = 12
MAX_PREVIEW_ROWS = 5
MAX_TEXT = 160
SAMPLE_ROWS = 32

Delimiter = Literal[",", ";", "\t", "|"]
DELIMITERS: tuple[Delimiter, ...] = (",", ";", "\t", "|")
CellValue = str | int | float | bool | None
Rows = list[list[CellValue]]
HeaderStatus = Literal["suggested", "ambiguous", "missing"]


class StructureColumn(BaseModel):
    index: int
    letter: str
    label: str | None


class PreviewRow(BaseModel):
    row: int
    values: list[CellValue]


class RegionStructure(BaseModel):
    address: str
    firstRow: int
    lastRow: int
    firstColumn: int
    lastColumn: int
    headerRow: int | None
    headerStatus: HeaderStatus
    columns: list[StructureColumn]
    preview: list[PreviewRow]
    previewTruncated: bool


class SheetStructure(BaseModel):
    name: str
    visibility: Literal["visible", "hidden", "veryHidden"]
    regions: list[RegionStructure]
    warnings: list[str] = Field(default_factory=list)


class FileStructure(BaseModel):
    schemaVersion: Literal["1.0"] = "1.0"
    file: FileView
    state: Literal["ready", "empty"]
    encoding: str | None = None
    delimiter: Delimiter | None = None
    sheets: list[SheetStructure]
    warnings: list[str] = Field(default_factory=list)


def _occupied(value: CellValue) -> bool:
    return value is not None and (not isinstance(value, str) or bool(value.strip()))


def _runs(indexes: Iterator[int]) -> Iterator[tuple[int, int]]:
    first = last = next(indexes, None)
    if first is None or last is None:
        return
    for index in indexes:
        if index != last + 1:
            yield first, last
            first = index
        last = index
    yield first, last


def _regions(occupied: list[set[int]]) -> Iterator[tuple[int, int, int, int]]:
    for top, bottom in _runs(index for index, columns in enumerate(occupied) if columns):
        used = set().union(*occupied[top : bottom + 1])
        for left, right in _runs(iter(sorted(used))):
            band = set(range(left, right + 1))
            for first, last in _runs(
                index for index in range(top, bottom + 1) if occupied[index] & band
            ):
                region = set().union(*occupied[first : last + 1]) & band
                yield first, last, min(region), max(region)


def _at(row: list[CellValue], column: int) -> CellValue:
    return row[column] if column < len(row) else None


def _header(
    rows: Rows, top: int, bottom: int, left: int, right: int
) -> tuple[int | None, HeaderStatus]:
    for index in range(top, min(bottom + 1, top + HEADER_WINDOW)):
        values = [_at(rows[index], column) for column in range(left, right + 1)]
        if not all(_occupied(value) for value in values):
            continue
        labels = [value.strip() for value in values if isinstance(value, str)]
        if (
            index == bottom
            or len(labels) != len(values)
            or len({label.casefold() for label in labels}) != len(labels)
            or not all(any(char.isalpha() for char in label) for label in labels)
        ):
            break
        evidence = any(
            _occupied(value)
            and (
                not isinstance(value, str)
                or (
                    any(char.isdigit() for char in value)
                    and not any(char.isalpha() for char in value)
                )
            )
            for row in rows[index + 1 : min(bottom + 1, index + 6)]
            for value in row[left : right + 1]
        )
        return index, "suggested" if evidence else "ambiguous"
    return None, "missing"


def _region(rows: Rows, bounds: tuple[int, int, int, int]) -> RegionStructure:
    top, bottom, left, right = bounds
    header, status = _header(rows, top, bottom, left, right)
    columns = []
    truncated = False
    for index in range(left, right + 1):
        label = None if header is None else str(_at(rows[header], index)).strip()
        truncated |= label is not None and len(label) > MAX_TEXT
        columns.append(
            StructureColumn(
                index=index + 1,
                letter=get_column_letter(index + 1),
                label=label[:MAX_TEXT] if label is not None else None,
            )
        )
    preview = []
    start = header + 1 if header is not None and status == "suggested" else top
    for index in range(start, min(bottom + 1, start + MAX_PREVIEW_ROWS)):
        values = []
        for column in range(left, right + 1):
            value = _at(rows[index], column)
            if isinstance(value, str):
                truncated |= len(value) > MAX_TEXT
                value = value[:MAX_TEXT]
            values.append(value)
        preview.append(PreviewRow(row=index + 1, values=values))
    first = header if header is not None and status == "suggested" else top
    return RegionStructure(
        address=f"{columns[0].letter}{first + 1}:{columns[-1].letter}{bottom + 1}",
        firstRow=first + 1,
        lastRow=bottom + 1,
        firstColumn=left + 1,
        lastColumn=right + 1,
        headerRow=header + 1 if header is not None else None,
        headerStatus=status,
        columns=columns,
        preview=preview,
        previewTruncated=truncated or bottom >= start + MAX_PREVIEW_ROWS,
    )


def _sheet(
    name: str,
    rows: Rows,
    visibility: Literal["visible", "hidden", "veryHidden"] = "visible",
    *,
    cropped: bool,
) -> SheetStructure:
    cropped |= len(rows) > MAX_ROWS or any(len(row) > MAX_COLUMNS for row in rows)
    rows = [row[:MAX_COLUMNS] for row in rows[:MAX_ROWS]]
    occupied = [{column for column, value in enumerate(row) if _occupied(value)} for row in rows]
    regions = list(islice(_regions(occupied), MAX_REGIONS + 1))
    warnings = []
    if cropped:
        warnings.append("A inspeção foi limitada às primeiras 1.000 linhas e 64 colunas.")
    if len(regions) > MAX_REGIONS:
        warnings.append("A prévia mostra apenas as primeiras 12 regiões.")
    return SheetStructure(
        name=name,
        visibility=visibility,
        regions=[_region(rows, region) for region in regions[:MAX_REGIONS]],
        warnings=warnings,
    )


def _raw_rows(text: str, delimiter: Delimiter) -> Iterator[list[str]]:
    return iter(csv.reader(StringIO(text, newline=""), delimiter=delimiter, strict=True))


def _guess_delimiter(text: str) -> tuple[Delimiter, list[str]]:
    scores: dict[Delimiter, tuple[int, int]] = {}
    parsed = False
    for delimiter in DELIMITERS:
        try:
            widths = Counter(
                len(row) for row in islice(_raw_rows(text, delimiter), SAMPLE_ROWS) if row
            )
        except csv.Error:
            continue
        parsed = True
        repeated = max((count for width, count in widths.items() if width > 1), default=0)
        if repeated:
            scores[delimiter] = (repeated, -sum(widths.values()) + repeated)
    if not scores:
        if not parsed:
            raise csv.Error("Amostra delimitada inválida")
        return ",", []
    selected = max(scores, key=scores.__getitem__)
    ambiguous = sum(score == scores[selected] for score in scores.values()) > 1
    return selected, [
        "Delimitador ambíguo. É possível informar delimiter na consulta."
    ] if ambiguous else []


def _cell(value: object) -> CellValue:
    if value is None or isinstance(value, str | int | bool):
        return value
    if isinstance(value, float) and isfinite(value):
        return value
    if isinstance(value, date | time):
        return value.isoformat()
    if isinstance(value, float | timedelta):
        return str(value)
    raise ValueError("Tipo de célula não reconhecido")


def _xlsx(content: bytes) -> tuple[list[SheetStructure], list[str]]:
    sheets = []
    with closing(
        load_workbook(BytesIO(content), read_only=True, data_only=False, keep_links=False)
    ) as book:
        worksheets = book.worksheets
        for worksheet in worksheets[:MAX_SHEETS]:
            rows = []
            for row in worksheet.iter_rows(
                min_row=1, min_col=1, max_row=MAX_ROWS + 1, max_col=MAX_COLUMNS + 1
            ):
                if any(cell.data_type == "f" for cell in row):
                    raise ValueError("Conteúdo ativo")
                values = [_cell(cell.value) for cell in row]
                while values and not _occupied(values[-1]):
                    values.pop()
                rows.append(values)
            while rows and not rows[-1]:
                rows.pop()
            sheets.append(
                _sheet(
                    worksheet.title,
                    rows,
                    worksheet.sheet_state,
                    cropped=(worksheet.max_column or 0) > MAX_COLUMNS
                    or (worksheet.max_row or 0) > MAX_ROWS,
                )
            )
        warnings = (
            ["A inspeção foi limitada às primeiras 16 abas."]
            if len(worksheets) > MAX_SHEETS
            else []
        )
    return sheets, warnings


def recognize(file: FileView, content: bytes, delimiter: Delimiter | None = None) -> FileStructure:
    encoding = None
    try:
        if file.format == "xlsx":
            if delimiter is not None:
                raise AppError(
                    422, "INVALID_DELIMITER", "O delimitador se aplica a arquivos de texto."
                )
            sheets, warnings = _xlsx(content)
        else:
            text, encoding = decode_text(content)
            warnings = []
            if delimiter is None:
                if file.format == "tsv":
                    delimiter = "\t"
                else:
                    delimiter, warnings = _guess_delimiter(text)
            parsed = islice(_raw_rows(text, delimiter), MAX_ROWS + 1)
            rows: Rows = [list(row[: MAX_COLUMNS + 1]) for row in parsed]
            sheets = [_sheet("Arquivo delimitado", rows, cropped=False)]
    except (
        csv.Error,
        BadZipFile,
        InvalidFileException,
        ParseError,
        KeyError,
        ValueError,
        OSError,
        IndexError,
    ) as exc:
        raise AppError(
            422, "UNREADABLE_STRUCTURE", "Não foi possível ler a estrutura do arquivo."
        ) from exc
    return FileStructure(
        file=file,
        state="ready" if any(sheet.regions for sheet in sheets) else "empty",
        encoding=encoding,
        delimiter=delimiter,
        sheets=sheets,
        warnings=warnings,
    )
