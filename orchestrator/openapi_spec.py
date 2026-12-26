"""OpenAPI 3.1 specification for the local Personal AI Team read-only dashboard."""


def build_openapi_spec():
    """Return a complete OpenAPI 3.1.0 dictionary for all dashboard endpoints."""
    return {
        "openapi": "3.1.0",
        "info": {
            "title": "Personal AI Team Dashboard API",
            "version": "1.0.0",
            "description": (
                "Localhost-only, read-only REST API exposing workflow state, "
                "per-agent telemetry, sanitized configuration, and 3-layer "
                "SHA-256 artifact integrity verification."
            ),
        },
        "servers": [
            {"url": "http://127.0.0.1:8765", "description": "Local loopback dashboard server"},
        ],
        "paths": {
            "/api/health": {
                "get": {
                    "operationId": "getHealth",
                    "summary": "Check dashboard server health and workflow count",
                    "responses": {
                        "200": {
                            "description": "Server healthy",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "required": ["status", "service", "workflow_count", "demo_mode", "python_version"],
                                        "properties": {
                                            "status": {"type": "string", "const": "ok"},
                                            "service": {"type": "string"},
                                            "workflow_count": {"type": "integer"},
                                            "demo_mode": {"type": "boolean"},
                                            "python_version": {"type": "string"},
                                        },
                                    }
                                }
                            },
                        }
                    },
                }
            },
            "/api/config": {
                "get": {
                    "operationId": "getConfig",
                    "summary": "Read sanitized agent, route, and policy configuration",
                    "responses": {
                        "200": {
                            "description": "Sanitized configuration summary",
                            "content": {"application/json": {"schema": {"type": "object"}}},
                        }
                    },
                }
            },
            "/api/stats": {
                "get": {
                    "operationId": "getStats",
                    "summary": "Aggregate KPIs, duration percentiles, costs, and integrity counts",
                    "responses": {
                        "200": {
                            "description": "Aggregated telemetry",
                            "content": {"application/json": {"schema": {"type": "object"}}},
                        }
                    },
                }
            },
            "/api/workflows": {
                "get": {
                    "operationId": "listWorkflows",
                    "summary": "List stored workflows with optional status, mode, and search filters",
                    "parameters": [
                        {"name": "status", "in": "query", "required": False, "schema": {"type": "string"}},
                        {"name": "mode", "in": "query", "required": False, "schema": {"type": "string", "enum": ["sequential", "parallel"]}},
                        {"name": "q", "in": "query", "required": False, "schema": {"type": "string"}},
                    ],
                    "responses": {
                        "200": {
                            "description": "Filtered list of workflow summaries",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "required": ["total", "workflows"],
                                        "properties": {
                                            "total": {"type": "integer"},
                                            "workflows": {"type": "array", "items": {"type": "object"}},
                                        },
                                    }
                                }
                            },
                        }
                    },
                }
            },
            "/api/workflows/{workflow_id}": {
                "get": {
                    "operationId": "getWorkflowDetail",
                    "summary": "Retrieve full workflow state, parsed agent results, and integrity check",
                    "parameters": [
                        {"name": "workflow_id", "in": "path", "required": True, "schema": {"type": "string", "pattern": "^WF-[A-Za-z0-9_-]+$"}},
                    ],
                    "responses": {
                        "200": {"description": "Workflow detail", "content": {"application/json": {"schema": {"type": "object"}}}},
                        "400": {"description": "Invalid workflow ID"},
                        "404": {"description": "Workflow not found"},
                    },
                }
            },
            "/api/workflows/{workflow_id}/verify": {
                "get": {
                    "operationId": "verifyWorkflow",
                    "summary": "Run live 3-layer SHA-256 integrity verification on a workflow",
                    "parameters": [
                        {"name": "workflow_id", "in": "path", "required": True, "schema": {"type": "string", "pattern": "^WF-[A-Za-z0-9_-]+$"}},
                    ],
                    "responses": {
                        "200": {"description": "3-layer SHA-256 verification report", "content": {"application/json": {"schema": {"type": "object"}}}},
                        "400": {"description": "Invalid workflow ID"},
                        "404": {"description": "Workflow not found"},
                    },
                }
            },
            "/api/workflows/{workflow_id}/report": {
                "get": {
                    "operationId": "getWorkflowReport",
                    "summary": "Retrieve synthesized Markdown report for a workflow",
                    "parameters": [
                        {"name": "workflow_id", "in": "path", "required": True, "schema": {"type": "string", "pattern": "^WF-[A-Za-z0-9_-]+$"}},
                    ],
                    "responses": {
                        "200": {
                            "description": "Report content",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "required": ["workflow_id", "filename", "content"],
                                        "properties": {
                                            "workflow_id": {"type": "string"},
                                            "filename": {"type": "string"},
                                            "content": {"type": "string"},
                                        },
                                    }
                                }
                            },
                        },
                        "400": {"description": "Invalid workflow ID"},
                        "404": {"description": "Workflow or report not found"},
                    },
                }
            },
            "/api/openapi.json": {
                "get": {
                    "operationId": "getOpenApiSpec",
                    "summary": "Serve this OpenAPI 3.1.0 specification document",
                    "responses": {
                        "200": {"description": "OpenAPI JSON document", "content": {"application/json": {"schema": {"type": "object"}}}},
                    },
                }
            },
        },
    }
