"""
Enhanced Flask app demonstrating OpenTelemetry with Databricks
Sends traces, logs, and metrics to Databricks OTEL Collector

Run with: python3 enhanced_trace_demo.py
Then make requests: curl http://localhost:5001/
"""
from flask import Flask
import time
import random
import logging

# Import from your otel_config
from otel_config import (
    tracer,
    meter,
    query_counter,
    response_time_histogram,
    error_counter,
    active_sessions_counter
)

# Set up logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = Flask(__name__)

@app.route('/')
def hello():
    """Simple endpoint - sends traces, logs, and metrics to Databricks"""
    
    # Check if OTEL is configured
    if not tracer or not meter:
        return "⚠️ OTEL not configured! Check environment variables.", 500
    
    # Increment active requests
    if active_sessions_counter:
        active_sessions_counter.add(1, {"endpoint": "/"})
    
    # Create trace span
    with tracer.start_as_current_span("hello_route") as span:
        span.set_attribute("http.method", "GET")
        span.set_attribute("http.route", "/")
        span.set_attribute("test", "databricks-otel-demo")
        
        # Log it
        logger.info("Processing hello request", extra={
            "endpoint": "/",
            "test": "databricks"
        })
        
        # Simulate some work
        start_time = time.time()
        
        with tracer.start_as_current_span("processing"):
            time.sleep(random.uniform(0.05, 0.15))
            result = "Hello, World! 🎉 Data sent to Databricks!"
        
        duration_ms = (time.time() - start_time) * 1000
        
        # Record metrics
        if query_counter:
            query_counter.add(1, {"endpoint": "/", "status": "200"})
        if response_time_histogram:
            response_time_histogram.record(duration_ms, {"endpoint": "/"})
        
        # Log completion
        logger.info(f"Request completed in {duration_ms:.2f}ms")
        
        span.set_attribute("http.status_code", 200)
        span.set_attribute("response_time_ms", duration_ms)
    
    # Decrement active requests
    if active_sessions_counter:
        active_sessions_counter.add(-1, {"endpoint": "/"})
    
    return result


@app.route('/test')
def test():
    """Test endpoint with nested spans"""
    
    if not tracer:
        return "⚠️ OTEL not configured!", 500
    
    with tracer.start_as_current_span("test_route") as span:
        span.set_attribute("http.method", "GET")
        span.set_attribute("http.route", "/test")
        
        logger.info("Running test endpoint")
        
        # Nested operation
        with tracer.start_as_current_span("test_operation"):
            span.set_attribute("operation", "test_processing")
            time.sleep(0.1)
        
        logger.info("Test completed successfully")
        
        # Record metrics
        if query_counter:
            query_counter.add(1, {"endpoint": "/test", "status": "200"})
        
        span.set_attribute("http.status_code", 200)
        
        return "Test successful! ✅ Check Databricks tables for data."


@app.route('/error')
def error():
    """Endpoint that simulates an error"""
    
    if not tracer:
        return "⚠️ OTEL not configured!", 500
    
    with tracer.start_as_current_span("error_route") as span:
        span.set_attribute("http.method", "GET")
        span.set_attribute("http.route", "/error")
        
        logger.warning("Simulating an error")
        
        try:
            # Intentional error
            result = 1 / 0
        except Exception as e:
            # Log the error
            logger.error(f"Error occurred: {str(e)}", exc_info=True)
            
            # Record in span
            span.record_exception(e)
            span.set_attribute("error", True)
            span.set_attribute("http.status_code", 500)
            
            # Record error metric
            if error_counter:
                error_counter.add(1, {"endpoint": "/error", "error_type": "ZeroDivisionError"})
            
            return "Internal Server Error", 500


@app.route('/status')
def status():
    """Check OTEL configuration status"""
    
    status_info = {
        "tracer": "✅ Configured" if tracer else "❌ Not configured",
        "meter": "✅ Configured" if meter else "❌ Not configured",
        "query_counter": "✅" if query_counter else "❌",
        "response_time_histogram": "✅" if response_time_histogram else "❌",
        "error_counter": "✅" if error_counter else "❌",
        "active_sessions_counter": "✅" if active_sessions_counter else "❌",
    }
    
    html = """
    <html>
    <head><title>OTEL Status</title></head>
    <body>
        <h1>OpenTelemetry Configuration Status</h1>
        <ul>
            <li>Tracer: {tracer}</li>
            <li>Meter: {meter}</li>
            <li>Query Counter: {query_counter}</li>
            <li>Response Time Histogram: {response_time_histogram}</li>
            <li>Error Counter: {error_counter}</li>
            <li>Active Sessions Counter: {active_sessions_counter}</li>
        </ul>
        
        <h2>Test Endpoints</h2>
        <ul>
            <li><a href="/">GET /</a> - Simple hello endpoint</li>
            <li><a href="/test">GET /test</a> - Test with nested spans</li>
            <li><a href="/error">GET /error</a> - Simulate an error</li>
        </ul>
        
        <h2>Databricks Tables</h2>
        <p>Data is being sent to:</p>
        <ul>
            <li>wenwen_xie.dbdemo.dbdemo_otel_spans</li>
            <li>wenwen_xie.dbdemo.dbdemo_otel_logs</li>
            <li>wenwen_xie.dbdemo.dbdemo_otel_metrics</li>
        </ul>
        
        <h2>Verification SQL</h2>
        <pre>
-- Check if data arrived
SELECT COUNT(*) FROM wenwen_xie.dbdemo.dbdemo_otel_spans;
SELECT COUNT(*) FROM wenwen_xie.dbdemo.dbdemo_otel_logs;
SELECT COUNT(*) FROM wenwen_xie.dbdemo.dbdemo_otel_metrics;

-- View recent traces
SELECT 
  name,
  attributes['http.route'] as endpoint,
  (end_time_unix_nano - start_time_unix_nano) / 1000000 as duration_ms,
  FROM_UNIXTIME(start_time_unix_nano / 1000000000) as timestamp
FROM wenwen_xie.dbdemo.dbdemo_otel_spans
ORDER BY start_time_unix_nano DESC
LIMIT 10;
        </pre>
    </body>
    </html>
    """.format(**status_info)
    
    return html


if __name__ == '__main__':
    print("=" * 80)
    print("Flask App with Databricks OpenTelemetry")
    print("=" * 80)
    print()
    
    # Check OTEL configuration
    if tracer and meter:
        print("✅ OTEL Configuration: Ready")
        print("📊 Sending data to Databricks Unity Catalog:")
        print("   - wenwen_xie.dbdemo.dbdemo_otel_spans")
        print("   - wenwen_xie.dbdemo.dbdemo_otel_logs")
        print("   - wenwen_xie.dbdemo.dbdemo_otel_metrics")
    else:
        print("⚠️  OTEL Configuration: Not Ready")
        print("   Check environment variables:")
        print("   - DATABRICKS_WORKSPACE_URL")
        print("   - DATABRICKS_OTEL_TOKEN")
    
    print()
    print("🌐 Server running at http://localhost:8000")
    print()
    print("📋 Endpoints:")
    print("   GET /        - Simple hello (traces + logs + metrics)")
    print("   GET /test    - Nested spans demo")
    print("   GET /error   - Error handling demo")
    print("   GET /status  - Check OTEL configuration")
    print()
    print("🧪 Try:")
    print("   curl http://localhost:8000/")
    print("   curl http://localhost:8000/test")
    print("   curl http://localhost:8000/error")
    print()
    print("⏱️  Note: Metrics export every 60 seconds")
    print("=" * 80)
    print()
    
    app.run(host='0.0.0.0', port=8000, debug=False, use_reloader=False)

