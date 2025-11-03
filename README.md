# E2E Chatbot with OpenTelemetry Integration

A modern, production-ready chatbot application built with Dash and integrated with OpenTelemetry (OTEL) for comprehensive observability. This application connects to Databricks Model Serving endpoints and exports traces, metrics, and logs to Databricks Unity Catalog for monitoring and analysis.
![](assets/chatbot0.png)
![](assets/chatbot2.png)
![](assets/chatbot01.png)
![](assets/chatbot02.png)
![](assets/chatbot03.png)

## 🌟 Features

- **Modern Chat Interface**: Beautiful, responsive UI built with Dash and Bootstrap
- **Multi-Session Support**: Manage multiple conversation threads with session history
- **Real-time Feedback**: Thumbs up/down feedback mechanism for response quality
- **Full Observability**: Integrated OpenTelemetry for traces, metrics, and logs
- **Auto Token Rotation**: Automatic OAuth token refresh to prevent authentication failures
- **Databricks Integration**: Direct connection to Databricks Model Serving endpoints
- **Production Ready**: Configurable environment variables and error handling

## 📊 OpenTelemetry Integration

This application exports comprehensive telemetry data to Databricks Unity Catalog:

### Traces
- User input handling and validation
- Model query execution with timing
- Endpoint interactions
- User feedback events

### Metrics
- Total query counter with input type labels
- Response time histogram
- Error counter with error type classification
- Active session counter

### Logs
- Application lifecycle events
- Query processing logs
- Error and warning messages
- User interaction logs

All telemetry data is automatically linked via trace context for easy correlation and debugging.

## 🔧 Prerequisites

- Python 3.8+
- Databricks workspace with:
  - Model Serving endpoint
  - Unity Catalog configured
  - OAuth credentials (Client ID and Secret)
- Access to create Unity Catalog tables

## 📦 Installation

1. **Clone the repository**
```bash
git clone <repository-url>
cd e2e-chatbot-OTEL
```

2. **Create a virtual environment**
```bash
python -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate
```

3. **Install dependencies**
```bash
pip install -r requirements.txt
```

## ⚙️ Configuration

### Environment Variables

Create a `.env` file in the project root with the following variables:

```bash
# Databricks Configuration
DATABRICKS_WORKSPACE_URL=https://your-workspace.cloud.databricks.com
DATABRICKS_CLIENT_ID=your-client-id
DATABRICKS_CLIENT_SECRET=your-client-secret

# Model Serving
SERVING_ENDPOINT=your-model-endpoint-name

# OpenTelemetry Configuration
OTEL_CATALOG=your_catalog_name
OTEL_SCHEMA=your_schema_name
OTEL_TABLE_PREFIX=your_table_prefix

# Optional
ENVIRONMENT=production
```

### Unity Catalog Tables

The application will export data to the following tables:
- `{CATALOG}.{SCHEMA}.{TABLE_PREFIX}_otel_spans` - Trace data
- `{CATALOG}.{SCHEMA}.{TABLE_PREFIX}_otel_metrics` - Metrics data
- `{CATALOG}.{SCHEMA}.{TABLE_PREFIX}_otel_logs` - Log data

Ensure your service principal or user has appropriate permissions to write to these tables.

## 🚀 Usage

### Running Locally

```bash
python app_dash.py
```

The application will start on `http://0.0.0.0:8000`

### Deploying to Databricks

Use the provided `app.yaml` for Databricks Apps deployment:

```bash
databricks apps deploy <app-name>
```

## 📁 Project Structure

```
e2e-chatbot-OTEL/
├── app_dash.py              # Main Dash application with UI and callbacks
├── otel_config.py           # OpenTelemetry configuration and setup
├── model_serving_utils.py   # Databricks Model Serving utilities
├── requirements.txt         # Python dependencies
├── app.yaml                # Databricks Apps deployment config
├── databricks.yml          # Databricks project configuration
├── assets/                 # Static assets (CSS, images, icons)
│   ├── styles.css
│   ├── chatbot*.png
│   └── *.svg
└── README.md              # This file
```

## 🔍 Key Components

### `app_dash.py`
Main application file containing:
- Dash app layout and UI components
- Callback handlers for user interactions
- OpenTelemetry instrumentation for all user flows
- Session management and chat history

### `otel_config.py`
OpenTelemetry configuration module:
- Token manager with automatic rotation
- Trace, metric, and log exporter setup
- Custom exporters with success/failure logging
- Filtered logging handler to prevent trace_id errors
- Pre-configured metric instruments

### `model_serving_utils.py`
Utilities for Databricks Model Serving:
- Endpoint query functions
- Feedback submission
- Task type detection
- Error handling

## 🎯 OpenTelemetry Details

### Trace Spans

The application creates the following span hierarchy:

```
user_input (root)
  └── query_model
        └── endpoint_query
user_feedback
```

### Metrics Instruments

- `chatbot.queries.total` (Counter): Total number of queries
- `chatbot.response.duration` (Histogram): Response times in milliseconds
- `chatbot.errors.total` (Counter): Total errors by type
- `chatbot.sessions.active` (UpDownCounter): Active chat sessions

### Log Filtering

Logs are only exported when there's an active trace context to ensure valid trace_ids. Logs emitted outside of spans are silently filtered to prevent 400 errors.

## 🛠️ Troubleshooting

### Common Issues

**1. "trace_id must be exactly 16 bytes" error**
- **Cause**: Logs being sent without valid trace context
- **Solution**: Already handled by `FilteredLoggingHandler`. Ensure you're using the latest `otel_config.py`

**2. "Token expired" or authentication errors**
- **Cause**: OAuth token expired or invalid credentials
- **Solution**: Check your `DATABRICKS_CLIENT_ID` and `DATABRICKS_CLIENT_SECRET`. Token rotation is automatic.

**3. "Endpoint not found" error**
- **Cause**: Invalid or inaccessible model serving endpoint
- **Solution**: Verify `SERVING_ENDPOINT` name and permissions

**4. No telemetry data appearing in Unity Catalog**
- **Cause**: Table permissions or incorrect catalog/schema configuration
- **Solution**: Verify OTEL configuration and table write permissions

### Viewing Telemetry Data

You can query your telemetry data in Databricks:

```sql
-- View recent traces
SELECT * FROM {catalog}.{schema}.{prefix}_otel_spans
ORDER BY timestamp DESC
LIMIT 100;

-- View metrics
SELECT * FROM {catalog}.{schema}.{prefix}_otel_metrics
ORDER BY timestamp DESC
LIMIT 100;

-- View logs with trace context
SELECT * FROM {catalog}.{schema}.{prefix}_otel_logs
WHERE trace_id IS NOT NULL
ORDER BY timestamp DESC
LIMIT 100;
```

## 📈 Success Messages

When telemetry exports succeed, you'll see:
```
✓ OTEL Traces exported successfully (N span(s))
✓ OTEL Metrics exported successfully
✓ OTEL Logs exported successfully (N log(s))
```
