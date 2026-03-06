"""
Onshape MCP Server for ChatGPT Business
========================================
Implements Model Context Protocol (MCP) over SSE
3 tools: list_documents, create_document, get_document_tabs
"""

import os
import json
import uuid
import asyncio
import logging
from typing import Any

import requests
from requests.auth import HTTPBasicAuth
from fastapi import FastAPI, Request, Response
from fastapi.responses import StreamingResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware

# ===== CONFIG =====
ONSHAPE_ACCESS = os.environ.get("ONSHAPE_ACCESS", "")
ONSHAPE_SECRET = os.environ.get("ONSHAPE_SECRET", "")
ONSHAPE_BASE = "https://cad.onshape.com/api/v6"
PORT = int(os.environ.get("PORT", 8000))

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("onshape-mcp")

app = FastAPI(title="Onshape MCP Server")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# ===== ONSHAPE API HELPERS =====

def onshape_auth():
    return HTTPBasicAuth(ONSHAPE_ACCESS, ONSHAPE_SECRET)

def onshape_get(path, params=None):
    r = requests.get(f"{ONSHAPE_BASE}{path}", auth=onshape_auth(), params=params, timeout=30)
    return r.status_code, r.json() if r.status_code == 200 else r.text

def onshape_post(path, data=None):
    r = requests.post(f"{ONSHAPE_BASE}{path}", auth=onshape_auth(), json=data, timeout=30)
    return r.status_code, r.json() if r.status_code in (200, 201) else r.text

# ===== MCP TOOL DEFINITIONS =====

TOOLS = [
    {
        "name": "list_documents",
        "description": "List all Onshape documents in the account. Returns document names, IDs, and links.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {
                    "type": "integer",
                    "description": "Max number of documents to return (default 20)",
                    "default": 20
                }
            }
        }
    },
    {
        "name": "create_document",
        "description": "Create a new empty Onshape document with a Part Studio. Returns the document ID and link.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": "Name for the new document"
                },
                "description": {
                    "type": "string",
                    "description": "Optional description",
                    "default": ""
                }
            },
            "required": ["name"]
        }
    },
    {
        "name": "get_document_tabs",
        "description": "Get all tabs (Part Studios, Assemblies) in a document. Returns element names, types, and IDs.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "document_id": {
                    "type": "string",
                    "description": "The Onshape document ID"
                }
            },
            "required": ["document_id"]
        }
    }
]

# ===== MCP TOOL HANDLERS =====

def handle_list_documents(args: dict) -> str:
    limit = args.get("limit", 20)
    status, data = onshape_get("/documents", params={"limit": limit, "sortColumn": "modifiedAt", "sortOrder": "desc"})
    
    if status != 200:
        return json.dumps({"error": f"Onshape API error: {status}", "details": str(data)})
    
    docs = []
    for d in data.get("items", []):
        did = d["id"]
        wid = d.get("defaultWorkspace", {}).get("id", "")
        docs.append({
            "name": d["name"],
            "id": did,
            "modified": d.get("modifiedAt", ""),
            "link": f"https://cad.onshape.com/documents/{did}/w/{wid}" if wid else f"https://cad.onshape.com/documents/{did}"
        })
    
    return json.dumps({"count": len(docs), "documents": docs}, indent=2)

def handle_create_document(args: dict) -> str:
    name = args.get("name", "Untitled")
    desc = args.get("description", "")
    
    status, data = onshape_post("/documents", {"name": name, "description": desc, "isPublic": False})
    
    if status not in (200, 201):
        return json.dumps({"error": f"Failed to create document: {status}", "details": str(data)})
    
    did = data["id"]
    wid = data.get("defaultWorkspace", {}).get("id", "")
    
    # Get elements
    status2, elements = onshape_get(f"/documents/d/{did}/w/{wid}/elements")
    element_info = []
    if status2 == 200:
        for el in elements:
            element_info.append({
                "name": el["name"],
                "type": el.get("elementType", "?"),
                "id": el["id"]
            })
    
    return json.dumps({
        "success": True,
        "name": name,
        "document_id": did,
        "workspace_id": wid,
        "elements": element_info,
        "link": f"https://cad.onshape.com/documents/{did}/w/{wid}"
    }, indent=2)

def handle_get_document_tabs(args: dict) -> str:
    doc_id = args.get("document_id", "")
    if not doc_id:
        return json.dumps({"error": "document_id is required"})
    
    # Get default workspace
    status, doc_data = onshape_get(f"/documents/{doc_id}")
    if status != 200:
        return json.dumps({"error": f"Document not found: {status}", "details": str(doc_data)})
    
    wid = doc_data.get("defaultWorkspace", {}).get("id", "")
    if not wid:
        return json.dumps({"error": "No workspace found for document"})
    
    # Get elements
    status2, elements = onshape_get(f"/documents/d/{doc_id}/w/{wid}/elements")
    if status2 != 200:
        return json.dumps({"error": f"Failed to get elements: {status2}"})
    
    tabs = []
    for el in elements:
        eid = el["id"]
        tab = {
            "name": el["name"],
            "type": el.get("elementType", "?"),
            "id": eid,
            "link": f"https://cad.onshape.com/documents/{doc_id}/w/{wid}/e/{eid}"
        }
        
        # If it's a part studio, get parts info
        if el.get("elementType") == "PARTSTUDIO":
            s, parts = onshape_get(f"/parts/d/{doc_id}/w/{wid}/e/{eid}")
            if s == 200:
                tab["parts_count"] = len(parts)
                tab["parts"] = [p.get("name", "?") for p in parts]
        
        tabs.append(tab)
    
    return json.dumps({
        "document_name": doc_data.get("name", "?"),
        "document_id": doc_id,
        "workspace_id": wid,
        "tabs": tabs
    }, indent=2)

TOOL_HANDLERS = {
    "list_documents": handle_list_documents,
    "create_document": handle_create_document,
    "get_document_tabs": handle_get_document_tabs,
}

# ===== MCP PROTOCOL =====

def make_jsonrpc_response(id: Any, result: Any) -> dict:
    return {"jsonrpc": "2.0", "id": id, "result": result}

def make_jsonrpc_error(id: Any, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": id, "error": {"code": code, "message": message}}

def handle_mcp_message(msg: dict) -> dict:
    method = msg.get("method", "")
    msg_id = msg.get("id")
    params = msg.get("params", {})
    
    if method == "initialize":
        return make_jsonrpc_response(msg_id, {
            "protocolVersion": "2024-11-05",
            "capabilities": {
                "tools": {}
            },
            "serverInfo": {
                "name": "onshape-mcp",
                "version": "1.0.0"
            }
        })
    
    elif method == "notifications/initialized":
        return None  # No response needed
    
    elif method == "tools/list":
        return make_jsonrpc_response(msg_id, {
            "tools": TOOLS
        })
    
    elif method == "tools/call":
        tool_name = params.get("name", "")
        tool_args = params.get("arguments", {})
        
        handler = TOOL_HANDLERS.get(tool_name)
        if not handler:
            return make_jsonrpc_error(msg_id, -32601, f"Unknown tool: {tool_name}")
        
        try:
            result_text = handler(tool_args)
            return make_jsonrpc_response(msg_id, {
                "content": [{"type": "text", "text": result_text}]
            })
        except Exception as e:
            logger.error(f"Tool error: {e}")
            return make_jsonrpc_error(msg_id, -32603, str(e))
    
    elif method == "ping":
        return make_jsonrpc_response(msg_id, {})
    
    else:
        return make_jsonrpc_error(msg_id, -32601, f"Unknown method: {method}")

# ===== SSE ENDPOINT =====

# Store for pending messages per session
sessions: dict[str, asyncio.Queue] = {}

@app.get("/sse")
async def sse_endpoint():
    session_id = str(uuid.uuid4())
    queue = asyncio.Queue()
    sessions[session_id] = queue
    
    logger.info(f"New SSE session: {session_id}")
    
    async def event_stream():
        # Send the endpoint URL as first event
        yield f"event: endpoint\ndata: /messages?session_id={session_id}\n\n"
        
        try:
            while True:
                try:
                    msg = await asyncio.wait_for(queue.get(), timeout=30)
                    yield f"event: message\ndata: {json.dumps(msg)}\n\n"
                except asyncio.TimeoutError:
                    # Send keepalive
                    yield ": keepalive\n\n"
        except asyncio.CancelledError:
            pass
        finally:
            sessions.pop(session_id, None)
            logger.info(f"SSE session closed: {session_id}")
    
    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no"
        }
    )

@app.post("/messages")
async def messages_endpoint(request: Request):
    session_id = request.query_params.get("session_id", "")
    
    if session_id not in sessions:
        return JSONResponse({"error": "Invalid session"}, status_code=400)
    
    body = await request.json()
    logger.info(f"Received: {body.get('method', '?')}")
    
    response = handle_mcp_message(body)
    
    if response:
        await sessions[session_id].put(response)
    
    return JSONResponse({"status": "ok"})

# ===== HEALTH CHECK =====

@app.get("/")
async def root():
    connected = False
    try:
        s, _ = onshape_get("/documents", params={"limit": 1})
        connected = (s == 200)
    except:
        pass
    
    return {
        "service": "Onshape MCP Server",
        "status": "running",
        "onshape_connected": connected,
        "tools": [t["name"] for t in TOOLS],
        "endpoints": {
            "sse": "/sse",
            "messages": "/messages"
        }
    }

@app.get("/health")
async def health():
    return {"status": "ok"}

# ===== MAIN =====

if __name__ == "__main__":
    import uvicorn
    
    if not ONSHAPE_ACCESS or not ONSHAPE_SECRET:
        logger.error("Set ONSHAPE_ACCESS and ONSHAPE_SECRET environment variables!")
        exit(1)
    
    logger.info(f"Starting Onshape MCP Server on port {PORT}")
    logger.info(f"SSE endpoint: http://0.0.0.0:{PORT}/sse")
    uvicorn.run(app, host="0.0.0.0", port=PORT)
