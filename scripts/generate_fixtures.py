from datetime import date
from pathlib import Path

from openpyxl import Workbook

OUT = Path(__file__).resolve().parents[1] / "fixtures" / "synthetic_datasets"


def workbook(path: str, name: str, rows: list[list[object]]) -> None:
    book = Workbook()
    sheet = book.active
    assert sheet is not None
    sheet.title = name
    for row in rows:
        sheet.append(row)
    book.save(OUT / path)
    book.close()


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    workbook(
        "estoque_regular.xlsx",
        "Inventário",
        [
            ["Código", "Quantidade", "Ativo", "Data"],
            ["001", 10, True, date(2026, 1, 12)],
            ["002", None, False, date(2026, 1, 13)],
            ["003", 30, True, date(2026, 1, 14)],
        ],
    )
    workbook(
        "protocolos_deslocado.xlsx",
        "Serviços",
        [
            ["Protocolos internos"],
            ["Lote sintético"],
            [],
            ["Protocolo", "Departamento", "Horas", "Entrega"],
            ["P-101", "Financeiro", 2.5, date(2026, 2, 1)],
            ["P-102", None, 1, date(2026, 2, 2)],
            ["P-103", "Logística", None, None],
            ["P-104", "Estoque", 6.5, date(2026, 2, 4)],
        ],
    )
    (OUT / "financeiro_regional.csv").write_bytes(
        (
            "Referência;Valor;Data;Descrição\r\n"
            "001;1.234,50;2026-02-03;Revisão\r\n"
            "002;-34,50;2026-02-04;Compra\r\n"
            "003;;2026-02-05;\r\n"
        ).encode("cp1252")
    )


if __name__ == "__main__":
    main()
