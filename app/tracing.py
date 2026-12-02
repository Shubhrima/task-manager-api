import os

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor


def setup_tracing(app, engine):
    # Tracing is off unless an endpoint is configured (so tests and plain
    # local runs don't try to export anything).
    if not os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT"):
        return

    provider = TracerProvider(resource=Resource.create({"service.name": "task-api"}))
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(provider)

    FastAPIInstrumentor.instrument_app(app, excluded_urls="metrics,health")
    SQLAlchemyInstrumentor().instrument(engine=engine)