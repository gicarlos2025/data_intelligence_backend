from hashlib import sha256
from io import BytesIO
from uuid import uuid4

import pytest
from openpyxl import Workbook

from app.core.errors import AppError
from app.modules.uploads.service import FileView
from app.modules.uploads.structure import FileStructure, recognize
from app.modules.uploads.validation import FileFormat


def file_view(content: bytes, file_format: FileFormat) -> FileView:
    return FileView(
        id=uuid4(),
        name=f"sintetico.{file_format}",
        bytes=len(content),
        format=file_format,
        sha256=sha256(content).hexdigest(),
    )


def workbook_bytes(workbook: Workbook) -> bytes:
    with BytesIO() as buffer:
        workbook.save(buffer)
        return buffer.getvalue()


def test_xlsx_reports_sheet_visibility_and_absolute_positions_for_distinct_regions() -> None:
    book = Workbook()
    sheet = book.active
    assert sheet is not None
    sheet.title = "Operação"
    sheet["B2"] = "Quadro mensal"
    for address, value in {
        "B3": "ID",
        "C3": "Saldo",
        "B4": "R01",
        "C4": 125,
        "B5": "R02",
        "F3": "Centro",
        "G3": "Qtd.",
        "F4": "CE01",
        "G4": 10,
        "B7": "Referência",
        "B8": 42,
    }.items():
        sheet[address] = value
    hidden = book.create_sheet("Auxiliar")
    hidden.sheet_state = "hidden"
    hidden.append(["Código", "Observação"])
    hidden.append(["A", "Pendente"])
    book.create_sheet("Vazia")
    content = workbook_bytes(book)
    source = file_view(content, "xlsx")

    output = recognize(source, content)
    assert output == recognize(source, content)
    assert output.state == "ready" and output.encoding is None and output.delimiter is None
    assert [(item.name, item.visibility) for item in output.sheets] == [
        ("Operação", "visible"),
        ("Auxiliar", "hidden"),
        ("Vazia", "visible"),
    ]
    left, right, last = output.sheets[0].regions
    assert [(item.address, item.headerRow) for item in (left, right, last)] == [
        ("B3:C5", 3),
        ("F3:G4", 3),
        ("B7:B8", 7),
    ]
    assert [(column.index, column.letter, column.label) for column in left.columns] == [
        (2, "B", "ID"),
        (3, "C", "Saldo"),
    ]
    assert [row.model_dump() for row in left.preview] == [
        {"row": 4, "values": ["R01", 125]},
        {"row": 5, "values": ["R02", None]},
    ]
    assert output.sheets[1].regions[0].headerStatus == "ambiguous"
    assert output.sheets[1].regions[0].preview[0].row == 1
    assert not output.sheets[2].regions


def test_csv_detects_encoding_delimiter_and_preserves_quoted_logical_records() -> None:
    content = 'Referência;Valor;Nota\nR1;10,50;"linha 1\nlinha 2; sim"\nR2;20,00;ok\n'.encode(
        "cp1252"
    )
    result = recognize(file_view(content, "csv"), content)
    assert (result.encoding, result.delimiter) == ("cp1252", ";")
    (region,) = result.sheets[0].regions
    assert (region.address, region.headerRow, region.headerStatus) == ("A1:C3", 1, "suggested")
    assert region.preview[0].row == 2
    assert region.preview[0].values == ["R1", "10,50", "linha 1\nlinha 2; sim"]
    assert region.preview[1].row == 3


def test_delimiter_ties_support_explicit_choice_and_tsv_uses_tabs() -> None:
    content = b"A,B;C\nX,Y;Z\n"
    source = file_view(content, "csv")
    guessed = recognize(source, content)
    corrected = recognize(source, content, ";")
    assert guessed.delimiter == "," and guessed.warnings
    assert corrected.delimiter == ";" and corrected.warnings == []
    assert corrected.sheets[0].regions[0].columns[0].label == "A,B"

    utf16 = "Código\tValor\nA\t10\n".encode("utf-16")
    output = recognize(file_view(utf16, "tsv"), utf16)
    assert (output.encoding, output.delimiter) == ("utf-16", "\t")
    assert output.sheets[0].regions[0].headerRow == 1


def test_delimited_txt_detects_pipe_and_strips_utf8_bom() -> None:
    content = "Descrição|Total\nAjuste|17\n".encode("utf-8-sig")
    output = recognize(file_view(content, "txt"), content)
    assert (output.encoding, output.delimiter) == ("utf-8-sig", "|")
    (region,) = output.sheets[0].regions
    assert region.columns[0].label == "Descrição"
    assert region.preview[0].values == ["Ajuste", "17"]


@pytest.mark.parametrize("line", ["1,2", "codigo,codigo"])
def test_missing_or_duplicate_headers_preserve_first_row(line: str) -> None:
    content = f"{line}\n3,4\n5,6\n".encode()
    (region,) = recognize(file_view(content, "csv"), content).sheets[0].regions
    assert region.headerStatus == "missing" and region.headerRow is None
    assert region.preview[0].values == line.split(",")
    assert all(column.label is None for column in region.columns)


def test_preview_limits_preserve_inspected_region_and_report_cropping(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("app.modules.uploads.structure.MAX_ROWS", 3)
    monkeypatch.setattr("app.modules.uploads.structure.MAX_COLUMNS", 2)
    monkeypatch.setattr("app.modules.uploads.structure.MAX_PREVIEW_ROWS", 1)
    monkeypatch.setattr("app.modules.uploads.structure.MAX_TEXT", 4)
    content = b"Codigo,Valor,Outro\nlonguissimo,10,3\nR2,20,4\nR3,30,5\n"
    output = recognize(file_view(content, "csv"), content)
    sheet = output.sheets[0]
    assert sheet.warnings
    (region,) = sheet.regions
    assert region.address == "A1:B3" and region.previewTruncated
    assert region.preview[0].values == ["long", "10"]
    assert len(region.preview) == 1 and region.columns[0].label == "Codi"


def test_empty_workbook_and_unreadable_content_have_distinct_outcomes() -> None:
    content = workbook_bytes(Workbook())
    result: FileStructure = recognize(file_view(content, "xlsx"), content)
    assert result.state == "empty" and result.sheets[0].regions == []

    with pytest.raises(AppError) as failure:
        recognize(file_view(content, "xlsx"), content, "|")
    assert failure.value.code == "INVALID_DELIMITER"

    malformed = 'a,b\n1,"segredo sintético'.encode()
    with pytest.raises(AppError) as failure:
        recognize(file_view(malformed, "csv"), malformed, ",")
    assert failure.value.code == "UNREADABLE_STRUCTURE"
    assert "segredo" not in failure.value.message


def test_limits_regions_and_worksheets_with_warnings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.modules.uploads.structure.MAX_REGIONS", 2)
    monkeypatch.setattr("app.modules.uploads.structure.MAX_SHEETS", 2)
    book = Workbook()
    sheet = book.active
    assert sheet is not None
    for row in (1, 5, 9):
        sheet.cell(row, 1, "Código")
        sheet.cell(row + 1, 1, 10)
    book.create_sheet("Segunda")
    book.create_sheet("Terceira")
    content = workbook_bytes(book)
    output = recognize(file_view(content, "xlsx"), content)
    assert len(output.sheets) == 2 and output.warnings
    assert len(output.sheets[0].regions) == 2 and output.sheets[0].warnings
