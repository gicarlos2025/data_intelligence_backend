from collections.abc import Iterator
from io import BytesIO
from typing import Literal, cast
from unicodedata import category
from xml.etree.ElementTree import Element, ParseError
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile
from zlib import error as InvalidDeflate

from defusedxml.common import DefusedXmlException  # type: ignore[import-untyped]
from defusedxml.ElementTree import iterparse  # type: ignore[import-untyped]

from app.core.errors import AppError

FileFormat = Literal["xlsx", "csv", "tsv", "txt"]
FORMATS: dict[str, FileFormat] = {"xlsx": "xlsx", "csv": "csv", "tsv": "tsv", "txt": "txt"}
XLSX_MAIN_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"
MAX_ZIP_ENTRIES = 512
MAX_EXPANDED_BYTES = 32 * 1024 * 1024


def validate_file(filename: str, content: bytes) -> FileFormat:
    if (
        not filename
        or len(filename.encode("utf-8")) > 255
        or "/" in filename
        or "\\" in filename
        or any(category(char).startswith("C") for char in filename)
    ):
        raise AppError(422, "INVALID_FILENAME", "Nome de arquivo inválido.")
    stem, _, extension = filename.rpartition(".")
    file_format = FORMATS.get(extension.lower())
    if not stem.strip() or file_format is None:
        raise AppError(415, "UNSUPPORTED_FILE_TYPE", "Use arquivos XLSX, CSV, TSV ou TXT.")
    if not content:
        raise AppError(422, "EMPTY_FILE", "O arquivo está vazio.")
    if file_format == "xlsx":
        _check_xlsx(content)
    else:
        _check_text(content, file_format)
    return file_format


def decode_text(content: bytes) -> tuple[str, str]:
    try:
        if content.startswith((b"\xff\xfe", b"\xfe\xff")):
            return content.decode("utf-16"), "utf-16"
        try:
            encoding = "utf-8-sig" if content.startswith(b"\xef\xbb\xbf") else "utf-8"
            return content.decode(encoding), encoding
        except UnicodeDecodeError:
            return content.decode("cp1252"), "cp1252"
    except UnicodeError as exc:
        raise AppError(422, "INVALID_FILE_CONTENT", "Codificação de texto inválida.") from exc


def _check_text(content: bytes, file_format: FileFormat) -> None:
    value, _ = decode_text(content)
    stripped = value.lstrip()
    if (
        not stripped
        or stripped.lower().startswith(("<html", "<!doctype html", "<?xml", "%pdf-"))
        or any(category(char) == "Cc" and char not in "\t\r\n" for char in value)
        or (file_format == "txt" and not any(mark in value for mark in (",", ";", "\t", "|")))
    ):
        raise AppError(422, "INVALID_FILE_CONTENT", "O arquivo não contém texto tabular válido.")


def _check_xlsx(content: bytes) -> None:
    try:
        if not content.startswith(b"PK\x03\x04"):
            raise ValueError("Assinatura ZIP ausente")
        with ZipFile(BytesIO(content)) as archive:
            entries = archive.infolist()
            if (
                len(entries) > MAX_ZIP_ENTRIES
                or sum(entry.file_size for entry in entries) > MAX_EXPANDED_BYTES
            ):
                raise AppError(422, "ARCHIVE_LIMIT", "A estrutura interna do XLSX excede o limite.")
            names: set[str] = set()
            for entry in entries:
                name = entry.filename.casefold().rstrip("/")
                if (
                    name in names
                    or "\\" in name
                    or any(part in {"", ".", ".."} for part in name.split("/"))
                    or entry.flag_bits & 1
                    or entry.compress_type not in {ZIP_STORED, ZIP_DEFLATED}
                ):
                    raise ValueError("Entrada ZIP inválida")
                names.add(name)
                if any(
                    marker in name
                    for marker in (
                        "/vbaproject",
                        "/macrosheets/",
                        "/dialogsheets/",
                        "/activex/",
                        "/embeddings/",
                        "/externallinks/",
                    )
                ):
                    raise _active_content()
            if not {"[Content_Types].xml", "_rels/.rels", "xl/workbook.xml"} <= set(
                archive.namelist()
            ) or not any(
                name.startswith("xl/worksheets/") and name.endswith(".xml") for name in names
            ):
                raise ValueError("Partes XLSX ausentes")
            workbook_type = False
            for entry in entries:
                if entry.filename.lower().endswith((".xml", ".rels")):
                    workbook_type |= _check_xml(archive, entry.filename)
            if not workbook_type:
                raise ValueError("Tipo de workbook inválido")
    except (
        BadZipFile,
        OSError,
        ValueError,
        ParseError,
        DefusedXmlException,
        InvalidDeflate,
    ) as exc:
        raise AppError(422, "INVALID_FILE_CONTENT", "O arquivo não é um XLSX válido.") from exc


def _check_xml(archive: ZipFile, name: str) -> bool:
    workbook_type = False
    parents: list[Element] = []
    expected_root = {
        "[Content_Types].xml": "Types",
        "_rels/.rels": "Relationships",
        "xl/workbook.xml": "workbook",
    }.get(name)
    if name.lower().startswith("xl/worksheets/") and name.lower().endswith(".xml"):
        expected_root = "worksheet"
    with archive.open(name) as member:
        events = cast(
            Iterator[tuple[str, Element]],
            iterparse(member, events=("start", "end"), forbid_dtd=True),
        )
        for event, node in events:
            tag = node.tag.rsplit("}", 1)[-1]
            if event == "start":
                if not parents and expected_root and tag != expected_root:
                    raise ValueError("Raiz XML inválida")
                parents.append(node)
                if len(parents) > 128:
                    raise ValueError("XML com aninhamento excessivo")
                continue
            if tag == "f" or (
                tag == "Relationship" and node.get("TargetMode", "").lower() == "external"
            ):
                raise _active_content()
            if tag in {"Override", "Default"}:
                content_type = node.get("ContentType", "")
                if any(
                    marker in content_type.lower()
                    for marker in ("macroenabled", "vbaproject", "activex", "oleobject")
                ):
                    raise _active_content()
                if (
                    name == "[Content_Types].xml"
                    and content_type == XLSX_MAIN_TYPE
                    and node.get("PartName") == "/xl/workbook.xml"
                ):
                    workbook_type = True
            parents.pop()
            if parents:
                parents[-1].remove(node)
            node.clear()
    return workbook_type


def _active_content() -> AppError:
    return AppError(422, "UNSAFE_FILE_CONTENT", "O XLSX contém fórmulas ou conteúdo ativo.")
