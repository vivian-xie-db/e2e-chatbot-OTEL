"""
Dash Chatbot Application with OpenTelemetry Integration
This is an enhanced version of app_dash.py with OTEL tracing, metrics, and logging.
"""
import logging
import os
import time
import uuid
import threading
import signal
import atexit
from datetime import datetime
from dash import Dash, html, dcc, Input, Output, State, callback, ctx, no_update, ALL, MATCH
import dash_bootstrap_components as dbc
from model_serving_utils import (
    endpoint_supports_feedback,
    query_endpoint,
    _get_endpoint_task_type,
)
import dotenv
import json

# Import OTEL configuration
from otel_config import (
    tracer,
    query_counter,
    response_time_histogram,
    error_counter,
    active_sessions_counter
)
from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode

dotenv.load_dotenv()

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

SERVING_ENDPOINT = os.getenv('SERVING_ENDPOINT')
assert SERVING_ENDPOINT, "SERVING_ENDPOINT environment variable must be set"

ENDPOINT_SUPPORTS_FEEDBACK = endpoint_supports_feedback(SERVING_ENDPOINT)

# Default welcome text
DEFAULT_WELCOME_TITLE = "🧱 Chatbot App"
DEFAULT_WELCOME_DESCRIPTION = "Chat with your AI model using a beautiful, modern interface."

# Default suggestion questions
DEFAULT_SUGGESTIONS = [
    "Hello! How can you help me?",
    "What can you do?",
    "Tell me something interesting",
    "Explain how AI works"
]

# Initialize Dash app
app = Dash(
    __name__,
    external_stylesheets=[dbc.themes.BOOTSTRAP],
    suppress_callback_exceptions=True
)

# App layout (same as before)
app.layout = html.Div([
    # Top navigation bar
    html.Div([
        # Left component
        html.Div([
            # Nav left
            html.Div([
                html.Button([
                    html.Img(src="assets/menu_icon.svg", className="menu-icon")
                ], id="sidebar-toggle", className="nav-button"),
                html.Button([
                    html.Img(src="assets/plus_icon.svg", className="new-chat-icon")
                ], id="new-chat-button", className="nav-button", disabled=False),
                html.Button([
                    html.Img(src="assets/plus_icon.svg", className="new-chat-icon"),
                    html.Div("New chat", className="new-chat-text")
                ], id="sidebar-new-chat-button", className="new-chat-button", disabled=False)
            ], id="nav-left", className="nav-left"),
            
            # Sidebar
            html.Div([
                html.Div([
                    html.Div("Your conversations", className="sidebar-header-text"),
                ], className="sidebar-header"),
                html.Div([], className="chat-list", id="chat-list")
            ], id="sidebar", className="sidebar")
        ], id="left-component", className="left-component"),
        
        html.Div([
            html.Div("Chatbot Space", id="logo-container", className="logo-container")
        ], className="nav-center"),
        html.Div([
            html.Div(f"Endpoint: {SERVING_ENDPOINT[:20]}...", className="endpoint-info")
        ], className="nav-right")
    ], className="top-nav"),
    
    # Main content area
    html.Div([
        html.Div([
            # Chat content
            html.Div([
                # Welcome container
                html.Div([
                    # Title
                    html.Div(id="welcome-title", className="welcome-message", 
                            children=DEFAULT_WELCOME_TITLE),
                    
                    html.Div(id="welcome-description", 
                            className="welcome-message-description",
                            children=DEFAULT_WELCOME_DESCRIPTION),
                    
                    # Suggestion buttons
                    html.Div([
                        html.Button([
                            html.Div(className="suggestion-icon"),
                            html.Div(DEFAULT_SUGGESTIONS[0], className="suggestion-text", 
                                   id="suggestion-1-text")
                        ], id="suggestion-1", className="suggestion-button"),
                        html.Button([
                            html.Div(className="suggestion-icon"),
                            html.Div(DEFAULT_SUGGESTIONS[1], className="suggestion-text", 
                                   id="suggestion-2-text")
                        ], id="suggestion-2", className="suggestion-button"),
                        html.Button([
                            html.Div(className="suggestion-icon"),
                            html.Div(DEFAULT_SUGGESTIONS[2], className="suggestion-text", 
                                   id="suggestion-3-text")
                        ], id="suggestion-3", className="suggestion-button"),
                        html.Button([
                            html.Div(className="suggestion-icon"),
                            html.Div(DEFAULT_SUGGESTIONS[3], className="suggestion-text", 
                                   id="suggestion-4-text")
                        ], id="suggestion-4", className="suggestion-button")
                    ], className="suggestion-buttons")
                ], id="welcome-container", className="welcome-container visible"),
                
                # Chat messages
                html.Div([], id="chat-messages", className="chat-messages"),
            ], id="chat-content", className="chat-content"),
            
            # Input area
            html.Div([
                html.Div([
                    dcc.Input(
                        id="chat-input-fixed",
                        placeholder="Ask your question...",
                        className="chat-input",
                        type="text",
                        disabled=False
                    ),
                    html.Div([
                        html.Button(
                            id="send-button-fixed", 
                            className="input-button send-button",
                            disabled=False
                        )
                    ], className="input-buttons-right"),
                    html.Div("Processing your request...", 
                            id="query-tooltip", 
                            className="query-tooltip hidden")
                ], id="fixed-input-container", className="fixed-input-container"),
                html.Div("Always review the accuracy of responses.", className="disclaimer-fixed")
            ], id="fixed-input-wrapper", className="fixed-input-wrapper"),
        ], id="chat-container", className="chat-container"),
    ], id="main-content", className="main-content"),
    
    html.Div(id='dummy-output'),
    dcc.Store(id="chat-trigger", data={"trigger": False, "message": "", "trace_id": ""}),
    dcc.Store(id="chat-history-store", data=[]),
    dcc.Store(id="query-running-store", data=False),
    dcc.Store(id="session-store", data={"current_session": None})
])


# First callback: Handle inputs and show thinking indicator
@app.callback(
    [Output("chat-messages", "children", allow_duplicate=True),
     Output("chat-input-fixed", "value", allow_duplicate=True),
     Output("welcome-container", "className", allow_duplicate=True),
     Output("chat-trigger", "data", allow_duplicate=True),
     Output("query-running-store", "data", allow_duplicate=True),
     Output("chat-list", "children", allow_duplicate=True),
     Output("chat-history-store", "data", allow_duplicate=True),
     Output("session-store", "data", allow_duplicate=True)],
    [Input("suggestion-1", "n_clicks"),
     Input("suggestion-2", "n_clicks"),
     Input("suggestion-3", "n_clicks"),
     Input("suggestion-4", "n_clicks"),
     Input("send-button-fixed", "n_clicks"),
     Input("chat-input-fixed", "n_submit")],
    [State("suggestion-1-text", "children"),
     State("suggestion-2-text", "children"),
     State("suggestion-3-text", "children"),
     State("suggestion-4-text", "children"),
     State("chat-input-fixed", "value"),
     State("chat-messages", "children"),
     State("welcome-container", "className"),
     State("chat-list", "children"),
     State("chat-history-store", "data"),
     State("session-store", "data")],
    prevent_initial_call=True
)
def handle_all_inputs(s1_clicks, s2_clicks, s3_clicks, s4_clicks, send_clicks, submit_clicks,
                     s1_text, s2_text, s3_text, s4_text, input_value, current_messages,
                     welcome_class, current_chat_list, chat_history, session_data):
    triggered_ctx = ctx
    if not triggered_ctx.triggered:
        return [no_update] * 8

    trigger_id = triggered_ctx.triggered[0]["prop_id"].split(".")[0]
    
    # Start a new trace for the user input
    trace_id = ""
    if tracer:
        with tracer.start_as_current_span("user_input") as span:
            span.set_attribute("trigger_id", trigger_id)
            trace_id = format(span.get_span_context().trace_id, '032x')
    
    # Handle suggestion buttons
    suggestion_map = {
        "suggestion-1": s1_text,
        "suggestion-2": s2_text,
        "suggestion-3": s3_text,
        "suggestion-4": s4_text
    }
    
    # Get the user input
    if trigger_id in suggestion_map:
        user_input = suggestion_map[trigger_id]
    else:
        user_input = input_value
    
    if not user_input:
        return [no_update] * 8
    
    # Increment query counter
    if query_counter:
        query_counter.add(1, {"input_type": "suggestion" if trigger_id in suggestion_map else "manual"})
    
    # Increment active sessions counter
    if active_sessions_counter:
        active_sessions_counter.add(1)
    
    # Log with different levels for OTEL demonstration
    logger.info(f"New user query received: {user_input[:100]}...")
    logger.info(f"Session {session_data.get('current_session', 'new')} - Query initiated")
    
    # Create user message
    user_message = html.Div([
        html.Div([
            html.Div("U", className="user-avatar"),
            html.Span("You", className="model-name")
        ], className="user-info"),
        html.Div(user_input, className="message-text")
    ], className="user-message message")
    
    # Add user message to chat
    updated_messages = current_messages + [user_message] if current_messages else [user_message]
    
    # Add thinking indicator
    thinking_indicator = html.Div([
        html.Div([
            html.Span(className="spinner"),
            html.Span("Thinking...")
        ], className="thinking-indicator")
    ], className="bot-message message")
    
    updated_messages.append(thinking_indicator)
    
    # Handle session management
    if session_data["current_session"] is None:
        session_data = {"current_session": len(chat_history) if chat_history else 0}
    
    current_session = session_data["current_session"]
    
    # Update chat history
    if chat_history is None:
        chat_history = []
    
    if current_session < len(chat_history):
        chat_history[current_session]["messages"] = updated_messages
        chat_history[current_session]["queries"].append(user_input)
    else:
        chat_history.insert(0, {
            "session_id": current_session,
            "queries": [user_input],
            "messages": updated_messages
        })
    
    # Update chat list
    updated_chat_list = []
    for i, session in enumerate(chat_history):
        first_query = session["queries"][0]
        is_active = (i == current_session)
        updated_chat_list.append(
            html.Div(
                first_query,
                className=f"chat-item {'active' if is_active else ''}",
                id={"type": "chat-item", "index": i}
            )
        )
    
    return (updated_messages, "", "welcome-container hidden",
            {"trigger": True, "message": user_input, "trace_id": trace_id}, True,
            updated_chat_list, chat_history, session_data)


# Second callback: Make API call and show response with OTEL tracing
@app.callback(
    [Output("chat-messages", "children", allow_duplicate=True),
     Output("chat-history-store", "data", allow_duplicate=True),
     Output("chat-trigger", "data", allow_duplicate=True),
     Output("query-running-store", "data", allow_duplicate=True)],
    [Input("chat-trigger", "data")],
    [State("chat-messages", "children"),
     State("chat-history-store", "data"),
     State("session-store", "data")],
    prevent_initial_call=True
)
def get_model_response(trigger_data, current_messages, chat_history, session_data):
    if not trigger_data or not trigger_data.get("trigger"):
        return no_update, no_update, no_update, no_update
    
    user_input = trigger_data.get("message", "")
    parent_trace_id = trigger_data.get("trace_id", "")
    
    if not user_input:
        return no_update, no_update, no_update, no_update
    
    # Create a span for the entire model query operation
    if tracer:
        with tracer.start_as_current_span("query_model") as span:
            span.set_attribute("user_query", user_input[:1000])  # Limit attribute size
            span.set_attribute("endpoint", SERVING_ENDPOINT)
            span.set_attribute("session_id", str(session_data.get("current_session", "unknown")))
            
            try:
                result = _query_model_with_telemetry(
                    user_input, current_messages, chat_history, session_data, span
                )
                span.set_status(Status(StatusCode.OK))
                return result
                
            except Exception as e:
                span.set_status(Status(StatusCode.ERROR, str(e)))
                span.record_exception(e)
                
                # Increment error counter
                if error_counter:
                    error_counter.add(1, {"error_type": type(e).__name__})
                
                raise
    else:
        # Fallback without tracing
        return _query_model_with_telemetry(
            user_input, current_messages, chat_history, session_data, None
        )


def _query_model_with_telemetry(user_input, current_messages, chat_history, session_data, parent_span):
    """Internal function to query model with telemetry."""
    try:
        # Track start time
        start_time = time.time()
        
        # Convert chat history to input messages
        input_messages = [{"role": "user", "content": user_input}]
        
        # Query endpoint with tracing
        if tracer and parent_span:
            with tracer.start_as_current_span("endpoint_query") as span:
                span.set_attribute("input_message_length", len(user_input))
                messages, request_id = query_endpoint(
                    endpoint_name=SERVING_ENDPOINT,
                    messages=input_messages,
                    return_traces=ENDPOINT_SUPPORTS_FEEDBACK
                )
                span.set_attribute("request_id", str(request_id))
        else:
            messages, request_id = query_endpoint(
                endpoint_name=SERVING_ENDPOINT,
                messages=input_messages,
                return_traces=ENDPOINT_SUPPORTS_FEEDBACK
            )
        
        # Calculate response time
        response_time_ms = int((time.time() - start_time) * 1000)
        
        # Record response time metric
        if response_time_histogram:
            response_time_histogram.record(
                response_time_ms,
                {"endpoint": SERVING_ENDPOINT}
            )
        
        # Extract response content
        response_text = ""
        for msg in messages:
            if isinstance(msg, dict) and msg.get("content"):
                response_text += msg.get("content", "")
        
        # Log response details for OTEL
        logger.info(f"Response received in {response_time_ms}ms, request_id: {request_id}")
        logger.info(f"Model response generated - {len(response_text)} characters")
        
        # Create bot response
        bot_response = html.Div([
            html.Div([
                html.Div(className="model-avatar"),
                html.Span("Assistant", className="model-name")
            ], className="model-info"),
            html.Div([
                dcc.Markdown(response_text, className="message-text"),
                html.Div([
                    html.Div([
                        html.Button(
                            id={"type": "thumbs-up-button", "index": len(chat_history)},
                            className="thumbs-up-button"
                        ),
                        html.Button(
                            id={"type": "thumbs-down-button", "index": len(chat_history)},
                            className="thumbs-down-button"
                        )
                    ], className="message-actions")
                ], className="message-footer")
            ], className="message-content")
        ], className="bot-message message")
        
        # Update messages
        if chat_history and len(chat_history) > 0:
            chat_history[0]["messages"] = current_messages[:-1] + [bot_response]
        
        return current_messages[:-1] + [bot_response], chat_history, {"trigger": False, "message": ""}, False
        
    except Exception as e:
        logger.error(f"Error getting response: {str(e)}")
        logger.warning(f"Query failed for endpoint {SERVING_ENDPOINT} - {type(e).__name__}")
        
        # Increment error counter
        if error_counter:
            error_counter.add(1, {"error_type": type(e).__name__, "location": "query_model"})
        
        error_msg = f"Sorry, I encountered an error: {str(e)}"
        error_response = html.Div([
            html.Div([
                html.Div(className="model-avatar"),
                html.Span("Assistant", className="model-name")
            ], className="model-info"),
            html.Div([
                html.Div(error_msg, className="message-text")
            ], className="message-content")
        ], className="bot-message message")
        
        if chat_history and len(chat_history) > 0:
            chat_history[0]["messages"] = current_messages[:-1] + [error_response]
        
        return current_messages[:-1] + [error_response], chat_history, {"trigger": False, "message": ""}, False


# Toggle sidebar
@app.callback(
    [Output("sidebar", "className"),
     Output("new-chat-button", "style"),
     Output("sidebar-new-chat-button", "style"),
     Output("logo-container", "className"),
     Output("nav-left", "className"),
     Output("left-component", "className"),
     Output("main-content", "className")],
    [Input("sidebar-toggle", "n_clicks")],
    [State("sidebar", "className"),
     State("left-component", "className"),
     State("main-content", "className")]
)
def toggle_sidebar(n_clicks, current_sidebar_class, current_left_component_class, current_main_content_class):
    if n_clicks:
        if "sidebar-open" in current_sidebar_class:
            return "sidebar", {"display": "flex"}, {"display": "none"}, "logo-container", "nav-left", "left-component", "main-content"
        else:
            return "sidebar sidebar-open", {"display": "none"}, {"display": "flex"}, "logo-container logo-container-open", "nav-left nav-left-open", "left-component left-component-open", "main-content main-content-shifted"
    return current_sidebar_class, {"display": "flex"}, {"display": "none"}, "logo-container", "nav-left", "left-component", current_main_content_class


# Chat item selection
@app.callback(
    [Output("chat-messages", "children", allow_duplicate=True),
     Output("welcome-container", "className", allow_duplicate=True),
     Output("chat-list", "children", allow_duplicate=True),
     Output("session-store", "data", allow_duplicate=True)],
    [Input({"type": "chat-item", "index": ALL}, "n_clicks")],
    [State("chat-history-store", "data"),
     State("chat-list", "children"),
     State("session-store", "data")],
    prevent_initial_call=True
)
def show_chat_history(n_clicks, chat_history, current_chat_list, session_data):
    triggered_ctx = ctx
    if not triggered_ctx.triggered:
        return no_update, no_update, no_update, no_update
    
    triggered_id = triggered_ctx.triggered[0]["prop_id"].split(".")[0]
    clicked_index = json.loads(triggered_id)["index"]
    
    if not chat_history or clicked_index >= len(chat_history):
        return no_update, no_update, no_update, no_update
    
    new_session_data = {"current_session": clicked_index}
    
    # Update active state in chat list
    updated_chat_list = []
    for i, item in enumerate(current_chat_list):
        new_class = "chat-item active" if i == clicked_index else "chat-item"
        updated_chat_list.append(
            html.Div(
                item["props"]["children"],
                className=new_class,
                id={"type": "chat-item", "index": i}
            )
        )
    
    return (chat_history[clicked_index]["messages"], 
            "welcome-container hidden", 
            updated_chat_list,
            new_session_data)


# Auto-scroll
app.clientside_callback(
    """
    function(children) {
        var chatMessages = document.getElementById('chat-messages');
        if (chatMessages) {
            chatMessages.scrollTop = chatMessages.scrollHeight;
        }
        return '';
    }
    """,
    Output('dummy-output', 'children'),
    Input('chat-messages', 'children'),
    prevent_initial_call=True
)


# New chat button
@app.callback(
    [Output("welcome-container", "className", allow_duplicate=True),
     Output("chat-messages", "children", allow_duplicate=True),
     Output("chat-trigger", "data", allow_duplicate=True),
     Output("query-running-store", "data", allow_duplicate=True),
     Output("chat-history-store", "data", allow_duplicate=True),
     Output("session-store", "data", allow_duplicate=True)],
    [Input("new-chat-button", "n_clicks"),
     Input("sidebar-new-chat-button", "n_clicks")],
    [State("chat-history-store", "data")],
    prevent_initial_call=True
)
def reset_to_welcome(n_clicks1, n_clicks2, chat_history_store):
    # Decrement active sessions counter
    if active_sessions_counter:
        active_sessions_counter.add(-1)
    
    # Log new chat session
    logger.info("New chat session started - resetting to welcome screen")
    
    new_session_data = {"current_session": None}
    return ("welcome-container visible", [], {"trigger": False, "message": "", "trace_id": ""}, 
            False, chat_history_store, new_session_data)


# Disable input while query is running
@app.callback(
    [Output("chat-input-fixed", "disabled"),
     Output("send-button-fixed", "disabled"),
     Output("new-chat-button", "disabled"),
     Output("sidebar-new-chat-button", "disabled"),
     Output("query-tooltip", "className")],
    [Input("query-running-store", "data")],
    prevent_initial_call=True
)
def toggle_input_disabled(query_running):
    tooltip_class = "query-tooltip visible" if query_running else "query-tooltip hidden"
    return query_running, query_running, query_running, query_running, tooltip_class


# Thumbs up/down feedback
@app.callback(
    [Output({"type": "thumbs-up-button", "index": MATCH}, "className"),
     Output({"type": "thumbs-down-button", "index": MATCH}, "className")],
    [Input({"type": "thumbs-up-button", "index": MATCH}, "n_clicks"),
     Input({"type": "thumbs-down-button", "index": MATCH}, "n_clicks")],
    [State({"type": "thumbs-up-button", "index": MATCH}, "className"),
     State({"type": "thumbs-down-button", "index": MATCH}, "className")],
    prevent_initial_call=True
)
def handle_feedback(up_clicks, down_clicks, up_class, down_class):
    triggered_ctx = ctx
    if not triggered_ctx.triggered:
        return no_update, no_update
    
    trigger_id = triggered_ctx.triggered[0]["prop_id"].split(".")[0]
    button_type = json.loads(trigger_id)["type"]
    
    # Log feedback with OTEL
    feedback_type = "positive" if button_type == "thumbs-up-button" else "negative"
    if tracer:
        with tracer.start_as_current_span("user_feedback") as span:
            span.set_attribute("feedback_type", feedback_type)
    
    # Log user feedback for OTEL logs
    logger.info(f"User feedback received: {feedback_type}")
    
    if button_type == "thumbs-up-button":
        new_up_class = "thumbs-up-button active" if "active" not in up_class else "thumbs-up-button"
        new_down_class = "thumbs-down-button"
    else:
        new_up_class = "thumbs-up-button"
        new_down_class = "thumbs-down-button active" if "active" not in down_class else "thumbs-down-button"
    
    return new_up_class, new_down_class


if __name__ == "__main__":
    try:
        logger.info("Starting Dash application with OpenTelemetry...")
        logger.info(f"Configured endpoint: {SERVING_ENDPOINT}")
        logger.info(f"OTEL Tracing enabled: {tracer is not None}")
        logger.info(f"OTEL Metrics enabled: {query_counter is not None}")
        
        app.run(
            debug=False,
            host="0.0.0.0",
            port=8000
        )
    except Exception as e:
        logger.error(f"Application error: {str(e)}")
        if error_counter:
            error_counter.add(1, {"error_type": "application_crash"})
        raise

