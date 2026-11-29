from opentelemetry import metrics
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import ConsoleMetricExporter, PeriodicExportingMetricReader
from opentelemetry.sdk.resources import Resource

from app.contracts import UsageMeasurement

_meter = metrics.get_meter("data-intelligence.analysis")
_count = _meter.create_counter("analysis.executions", unit="{analysis}")
_duration = _meter.create_histogram("analysis.duration", unit="ms")


def configure_metrics(console: bool) -> None:
    readers = []
    if console:
        readers.append(
            PeriodicExportingMetricReader(ConsoleMetricExporter(), export_interval_millis=30_000)
        )
    metrics.set_meter_provider(
        MeterProvider(
            metric_readers=readers,
            resource=Resource.create({"service.name": "data-intelligence-worker"}),
        )
    )


class OpenTelemetryUsageMetering:
    def record(self, measurement: UsageMeasurement) -> None:
        dimensions = {"procedure": measurement.operation, "outcome": measurement.outcome}
        _count.add(1, dimensions)
        _duration.record(measurement.duration_ms, dimensions)
