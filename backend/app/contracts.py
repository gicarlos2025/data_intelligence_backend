"""Portas da aplicação. Os adaptadores posteriores mantêm estas fronteiras tipadas."""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal, Protocol
from uuid import UUID

from pydantic import JsonValue

Cell = str | int | float | Decimal | bool | date | datetime | None
Row = tuple[Cell, ...]
LogicalType = Literal["text", "integer", "decimal", "boolean", "date", "datetime", "empty"]


@dataclass(frozen=True)
class TenantScope:
    tenant_id: UUID
    user_id: UUID
    workspace_id: UUID
    session_id: UUID


@dataclass(frozen=True)
class Identity:
    issuer: str
    subject: str


@dataclass(frozen=True)
class RawTable:
    name: str
    rows: tuple[Row, ...]


@dataclass(frozen=True)
class TableRegion:
    name: str
    first_row: int
    last_row: int
    width: int


@dataclass(frozen=True)
class Header:
    row: int
    names: tuple[str, ...]


@dataclass(frozen=True)
class NormalizationRule:
    column: str
    operation: str
    options: dict[str, JsonValue]


@dataclass(frozen=True)
class Lineage:
    source_id: str
    sheet: str
    row: int
    column: int


@dataclass(frozen=True)
class UsageMeasurement:
    operation: str
    outcome: str
    duration_ms: int


class IdentityProvider(Protocol):
    def resolve(self, proof: str) -> Identity: ...


class FileStorageProvider(Protocol):
    def write(self, tenant_id: UUID, key: str, content: bytes) -> None: ...
    def read(self, tenant_id: UUID, key: str) -> bytes: ...
    def delete(self, tenant_id: UUID, key: str) -> None: ...


class DatasetReader(Protocol):
    def read(self, content: bytes) -> RawTable: ...


class TableDetector(Protocol):
    def detect(self, table: RawTable) -> tuple[TableRegion, ...]: ...


class HeaderDetector(Protocol):
    def detect(self, table: RawTable) -> Header: ...


class SchemaProfiler(Protocol):
    def profile(self, table: RawTable, header: Header) -> dict[str, JsonValue]: ...


class TypeInferenceEngine(Protocol):
    def infer(self, values: tuple[Cell, ...]) -> LogicalType: ...


class SemanticMapper(Protocol):
    def suggest(self, column_name: str, logical_type: LogicalType) -> str | None: ...


class NormalizationEngine(Protocol):
    def apply(self, value: Cell, rule: NormalizationRule) -> Cell: ...


class AnalysisProcedure(Protocol):
    @property
    def identifier(self) -> str: ...
    @property
    def version(self) -> str: ...
    def run(self, fixture_key: str) -> dict[str, JsonValue]: ...


class ProcedureRegistry(Protocol):
    def get(self, identifier: str) -> AnalysisProcedure: ...


class AnalysisJobService(Protocol):
    def submit(self, scope: TenantScope, procedure: str, fixture: str, key: str) -> UUID: ...


class ReconciliationEngine(Protocol):
    def reconcile(
        self, references: RawTable, comparisons: tuple[RawTable, ...], mapping: dict[str, JsonValue]
    ) -> dict[str, JsonValue]: ...


class KPIEngine(Protocol):
    def compute(
        self, table: RawTable, definition: dict[str, JsonValue]
    ) -> dict[str, JsonValue]: ...


class DashboardComposer(Protocol):
    def compose(self, metrics: tuple[dict[str, JsonValue], ...]) -> dict[str, JsonValue]: ...


class ImportProfileRegistry(Protocol):
    def get(self, scope: TenantScope, profile_id: UUID, version: int) -> dict[str, JsonValue]: ...


class SchemaDriftDetector(Protocol):
    def compare(self, previous: Header, current: Header) -> tuple[str, ...]: ...


class DataLineageTracker(Protocol):
    def sources(self, scope: TenantScope, result_id: UUID) -> tuple[Lineage, ...]: ...


class LLMProvider(Protocol):
    def summarize(self, metadata: dict[str, JsonValue]) -> str: ...


class ExportProvider(Protocol):
    def render(self, data: RawTable, output_format: str) -> bytes: ...


class PaymentProvider(Protocol):
    def checkout(self, scope: TenantScope, plan_id: str) -> Literal["disabled"]: ...


class QuotaService(Protocol):
    """A reserva ocorre na transação do job. Conclusão, falha e cancelamento atualizam o estado."""

    def reserve(self, session: Any, scope: TenantScope, job_id: UUID) -> None: ...


class RetentionService(Protocol):
    def expiry(self, plan: str, now: datetime) -> datetime | None: ...


class UsageMeteringService(Protocol):
    def record(self, measurement: UsageMeasurement) -> None: ...
