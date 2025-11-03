"""
OpenTelemetry Configuration for Databricks OTEL Collector
Configures traces, logs, and metrics exporters for the chatbot application.
Includes automatic token rotation to prevent authentication failures.
"""
import os
import logging
import threading
from datetime import datetime, timedelta
from opentelemetry import trace, metrics
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.resources import Resource, SERVICE_NAME, SERVICE_VERSION
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.http._log_exporter import OTLPLogExporter
from opentelemetry.sdk._logs import LoggerProvider, LoggingHandler
from opentelemetry.sdk._logs.export import BatchLogRecordProcessor, LogExportResult
from opentelemetry.sdk.trace.export import SpanExportResult
from opentelemetry.sdk.metrics.export import MetricExportResult
import dotenv
import base64
import ssl
import urllib.request
import json
import urllib.parse
import atexit

dotenv.load_dotenv()

client_id = os.getenv('DATABRICKS_CLIENT_ID')
client_secret = os.getenv('DATABRICKS_CLIENT_SECRET')

# Configuration from environment variables
WORKSPACE_URL = os.getenv('DATABRICKS_WORKSPACE_URL')
CATALOG = os.getenv('OTEL_CATALOG', 'wenwen_xie')
SCHEMA = os.getenv('OTEL_SCHEMA', 'dbdemo')
TABLE_PREFIX = os.getenv('OTEL_TABLE_PREFIX', 'dbdemo')
basic_auth = base64.b64encode(
    f"{client_id}:{client_secret}".encode()
).decode()

# -----------------------------------------------------------------------------
# HTTP Request Helper
# -----------------------------------------------------------------------------
# Create SSL context that doesn't verify certificates (for development/testing)
ssl_context = ssl.create_default_context()
ssl_context.check_hostname = False
ssl_context.verify_mode = ssl.CERT_NONE


def http_request(url, method="GET", headers=None, body=None):
    headers = headers or {}
    if body is not None and not isinstance(body, (bytes, str)):
        raise ValueError("Body must be bytes or str")

    req = urllib.request.Request(url, method=method, headers=headers)
    if body is not None:
        if isinstance(body, str):
            body = body.encode()
        req.data = body

    try:
        with urllib.request.urlopen(req, context=ssl_context) as resp:
            data = resp.read().decode()
            try:
                return {"data": json.loads(data)}
            except json.JSONDecodeError:
                return {"data": data}
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"HTTP {e.code}: {e.read().decode()}") from None


# -----------------------------------------------------------------------------
# Token Rotation Logic
# -----------------------------------------------------------------------------
class TokenManager:
    """Manages OAuth token lifecycle with automatic rotation."""
    
    def __init__(self, workspace_url, client_id, client_secret):
        self.workspace_url = workspace_url
        self.client_id = client_id
        self.client_secret = client_secret
        self.basic_auth = base64.b64encode(
            f"{client_id}:{client_secret}".encode()
        ).decode()
        
        self._token = None
        self._token_expiry = None
        self._lock = threading.Lock()
        self._refresh_timer = None
        
        # Get initial token
        self._refresh_token()
    
    def _fetch_new_token(self):
        """Fetch a new OAuth token from Databricks."""
        try:
            oidc_res = http_request(
                f"{self.workspace_url}/oidc/v1/token",
                method="POST",
                headers={
                    "Content-Type": "application/x-www-form-urlencoded",
                    "Authorization": f"Basic {self.basic_auth}",
                },
                body=urllib.parse.urlencode(
                    {"grant_type": "client_credentials", "scope": "all-apis"}
                ),
            )
            
            access_token = oidc_res["data"]["access_token"]
            expires_in = oidc_res["data"].get("expires_in", 3600)  # Default 1 hour
            
            # Calculate expiry time (refresh 5 minutes before actual expiry)
            expiry_time = datetime.now() + timedelta(seconds=expires_in - 300)
            
            logging.info(f"OAuth token refreshed, expires at {expiry_time.isoformat()}")
            
            return access_token, expiry_time
            
        except Exception as e:
            logging.error(f"Failed to fetch OAuth token: {e}")
            raise
    
    def _refresh_token(self):
        """Refresh the token and schedule next refresh."""
        with self._lock:
            try:
                self._token, self._token_expiry = self._fetch_new_token()
                
                # Schedule next refresh
                if self._token_expiry:
                    seconds_until_expiry = (self._token_expiry - datetime.now()).total_seconds()
                    if seconds_until_expiry > 0:
                        # Cancel existing timer if any
                        if self._refresh_timer:
                            self._refresh_timer.cancel()
                        
                        # Schedule refresh
                        self._refresh_timer = threading.Timer(
                            seconds_until_expiry,
                            self._refresh_token
                        )
                        self._refresh_timer.daemon = True
                        self._refresh_timer.start()
                        
                        logging.info(f"Token refresh scheduled in {seconds_until_expiry:.0f} seconds")
            
            except Exception as e:
                logging.error(f"Token refresh failed: {e}")
                # Retry in 60 seconds on failure
                self._refresh_timer = threading.Timer(60, self._refresh_token)
                self._refresh_timer.daemon = True
                self._refresh_timer.start()
    
    def get_token(self):
        """Get current valid token, refreshing if necessary."""
        with self._lock:
            # Check if token needs immediate refresh
            if not self._token or not self._token_expiry:
                self._token, self._token_expiry = self._fetch_new_token()
            elif datetime.now() >= self._token_expiry:
                logging.warning("Token expired, forcing immediate refresh")
                self._token, self._token_expiry = self._fetch_new_token()
            
            return self._token
    
    def stop(self):
        """Stop the token rotation timer."""
        if self._refresh_timer:
            self._refresh_timer.cancel()


# Initialize token manager
token_manager = None
if WORKSPACE_URL and client_id and client_secret:
    token_manager = TokenManager(WORKSPACE_URL, client_id, client_secret)
    OTEL_TOKEN = token_manager.get_token()
else:
    OTEL_TOKEN = None
    logging.warning("Token manager not initialized - missing credentials")

# Service information
SERVICE_NAME_VALUE = "chatbot-dash-app"
SERVICE_VERSION_VALUE = "1.0.0"

# Create resource with service information
resource = Resource(attributes={
    SERVICE_NAME: SERVICE_NAME_VALUE,
    SERVICE_VERSION: SERVICE_VERSION_VALUE,
    "deployment.environment": os.getenv("ENVIRONMENT", "development"),
})


class SuccessLoggingSpanExporter(OTLPSpanExporter):
    """Wrapper around OTLPSpanExporter that logs export success."""
    
    def export(self, spans):
        result = super().export(spans)
        if result == SpanExportResult.SUCCESS:
            logging.info(f"✓ OTEL Traces exported successfully ({len(spans)} span(s))")
        else:
            logging.error(f"✗ OTEL Traces export failed: {result}")
        return result


def setup_tracing():
    """Configure and initialize OpenTelemetry tracing."""
    if not token_manager:
        logging.warning("Token manager not initialized, skipping trace setup")
        return None
    
    # Create a custom headers callable that always returns fresh token
    def get_trace_headers():
        return {
            "content-type": "application/x-protobuf",
            "X-Databricks-UC-Table-Name": f"{CATALOG}.{SCHEMA}.{TABLE_PREFIX}_otel_spans",
            "Authorization": f"Bearer {token_manager.get_token()}"
        }
    
    # Configure trace exporter with headers callable
    trace_exporter = SuccessLoggingSpanExporter(
        endpoint=f"{WORKSPACE_URL}/api/2.0/otel/v1/traces",
        headers=get_trace_headers(),
    )
    
    # Set up tracer provider
    tracer_provider = TracerProvider(resource=resource)
    tracer_provider.add_span_processor(BatchSpanProcessor(trace_exporter))
    trace.set_tracer_provider(tracer_provider)
    
    logging.info(f"OTEL Tracing configured: {CATALOG}.{SCHEMA}.{TABLE_PREFIX}_otel_spans")
    return trace.get_tracer(__name__)


class SuccessLoggingMetricExporter(OTLPMetricExporter):
    """Wrapper around OTLPMetricExporter that logs export success."""
    
    def export(self, metrics_data, timeout_millis=10000, **kwargs):
        result = super().export(metrics_data, timeout_millis, **kwargs)
        if result == MetricExportResult.SUCCESS:
            logging.info(f"✓ OTEL Metrics exported successfully")
        else:
            logging.error(f"✗ OTEL Metrics export failed: {result}")
        return result


def setup_metrics():
    """Configure and initialize OpenTelemetry metrics."""
    if not token_manager:
        logging.warning("Token manager not initialized, skipping metrics setup")
        return None
    
    # Create a custom headers callable that always returns fresh token
    def get_metric_headers():
        return {
            "content-type": "application/x-protobuf",
            "X-Databricks-UC-Table-Name": f"{CATALOG}.{SCHEMA}.{TABLE_PREFIX}_otel_metrics",
            "Authorization": f"Bearer {token_manager.get_token()}"
        }
    
    # Configure metrics exporter with headers callable
    metric_exporter = SuccessLoggingMetricExporter(
        endpoint=f"{WORKSPACE_URL}/api/2.0/otel/v1/metrics",
        headers=get_metric_headers(),
    )
    
    # Set up meter provider with periodic export (every 60 seconds)
    metric_reader = PeriodicExportingMetricReader(metric_exporter, export_interval_millis=60000)
    meter_provider = MeterProvider(resource=resource, metric_readers=[metric_reader])
    metrics.set_meter_provider(meter_provider)
    
    logging.info(f"OTEL Metrics configured: {CATALOG}.{SCHEMA}.{TABLE_PREFIX}_otel_metrics")
    return metrics.get_meter(__name__)


class SuccessLoggingLogExporter(OTLPLogExporter):
    """Wrapper around OTLPLogExporter that logs export success."""
    
    def export(self, batch):
        result = super().export(batch)
        if result == LogExportResult.SUCCESS:
            logging.info(f"✓ OTEL Logs exported successfully ({len(batch)} log(s))")
        else:
            logging.error(f"✗ OTEL Logs export failed: {result}")
        return result


class FilteredLoggingHandler(LoggingHandler):
    """Custom logging handler that filters out OTEL internal logs and logs without valid trace context."""
    
    def emit(self, record):
        # Filter out OpenTelemetry's own logs to prevent infinite loops
        # and invalid trace_id errors
        if record.name.startswith('opentelemetry'):
            return
        
        # Check if there's a valid active trace context
        current_span = trace.get_current_span()
        span_context = current_span.get_span_context()
        
        # Only emit logs if:
        # 1. There's a valid trace_id (not all zeros)
        # 2. The span is valid (recording)
        if not span_context.is_valid or span_context.trace_id == 0:
            # Skip logs without valid trace context to prevent 400 errors
            return
        
        super().emit(record)


def setup_logging():
    """Configure and initialize OpenTelemetry logging."""
    if not token_manager:
        logging.warning("Token manager not initialized, skipping log setup")
        return None
    
    # Create a custom headers callable that always returns fresh token
    def get_log_headers():
        return {
            "content-type": "application/x-protobuf",
            "X-Databricks-UC-Table-Name": f"{CATALOG}.{SCHEMA}.{TABLE_PREFIX}_otel_logs",
            "Authorization": f"Bearer {token_manager.get_token()}"
        }
    
    # Configure log exporter with headers callable
    log_exporter = SuccessLoggingLogExporter(
        endpoint=f"{WORKSPACE_URL}/api/2.0/otel/v1/logs",
        headers=get_log_headers(),
    )
    
    # Set up logger provider
    logger_provider = LoggerProvider(resource=resource)
    logger_provider.add_log_record_processor(BatchLogRecordProcessor(log_exporter))
    
    # Attach OTEL handler to Python's logging with filtering
    handler = FilteredLoggingHandler(logger_provider=logger_provider)
    # Only capture WARNING level and above to reduce noise
    handler.setLevel(logging.INFO)
    logging.getLogger().addHandler(handler)
    
    logging.info(f"OTEL Logging configured: {CATALOG}.{SCHEMA}.{TABLE_PREFIX}_otel_logs")
    return logger_provider


def initialize_otel():
    """Initialize all OpenTelemetry components."""
    tracer = setup_tracing()
    meter = setup_metrics()
    logger_provider = setup_logging()
    
    return {
        "tracer": tracer,
        "meter": meter,
        "logger_provider": logger_provider
    }


# Initialize on module import
otel_components = initialize_otel()
tracer = otel_components.get("tracer")
meter = otel_components.get("meter")

# Create metrics instruments
if meter:
    # Counter for total queries
    query_counter = meter.create_counter(
        name="chatbot.queries.total",
        description="Total number of chatbot queries",
        unit="1"
    )
    
    # Histogram for response times
    response_time_histogram = meter.create_histogram(
        name="chatbot.response.duration",
        description="Chatbot response time in milliseconds",
        unit="ms"
    )
    
    # Counter for errors
    error_counter = meter.create_counter(
        name="chatbot.errors.total",
        description="Total number of errors",
        unit="1"
    )
    
    # Gauge for active sessions (using UpDownCounter as gauge alternative)
    active_sessions_counter = meter.create_up_down_counter(
        name="chatbot.sessions.active",
        description="Number of active chat sessions",
        unit="1"
    )
else:
    query_counter = None
    response_time_histogram = None
    error_counter = None
    active_sessions_counter = None


# Register cleanup function to stop token rotation on exit
def _cleanup_token_manager():
    """Stop token manager on application exit."""
    if token_manager:
        token_manager.stop()
        logging.info("Token manager stopped")

atexit.register(_cleanup_token_manager)
