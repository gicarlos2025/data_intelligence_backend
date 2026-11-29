from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Fixture:
    file_name: str
    title: str
    sheet: str | None = None
    encoding: str = "utf-8"
    delimiter: str = ","
    decimal: str = "."
    thousands: str = ","

    def read(self, directory: Path) -> bytes:
        return (directory / self.file_name).read_bytes()


FIXTURES = {
    "regular": Fixture("estoque_regular.xlsx", "Estoque regular", sheet="Inventário"),
    "displaced": Fixture("protocolos_deslocado.xlsx", "Protocolos com preâmbulo", sheet="Serviços"),
    "regional": Fixture(
        "financeiro_regional.csv",
        "Financeiro regional",
        encoding="cp1252",
        delimiter=";",
        decimal=",",
        thousands=".",
    ),
}
