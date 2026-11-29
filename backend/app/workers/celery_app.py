from celery import Celery
from celery.signals import worker_process_init

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.observability.metrics import configure_metrics

TASK_NAME = "data_intelligence.run_demo_analysis"
celery_app = Celery(
    "data_intelligence",
    broker=get_settings().redis_url.get_secret_value(),
    include=["app.workers.tasks"],
)
celery_app.conf.update(
    accept_content=["json"],
    task_serializer="json",
    task_ignore_result=True,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    broker_connection_timeout=2,
    broker_transport_options={"visibility_timeout": 120, "socket_connect_timeout": 2},
    task_soft_time_limit=25,
    task_time_limit=30,
    enable_utc=True,
    timezone="UTC",
)


def initialize_worker(**_: object) -> None:
    configure_logging()
    configure_metrics(get_settings().otel_console_metrics)


worker_process_init.connect(initialize_worker, weak=False)
