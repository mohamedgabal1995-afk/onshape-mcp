"""
Onshape MCP Server v2 — Full Featured
======================================
All tools for ChatGPT to design on Onshape
"""

import os, json, uuid, asyncio, logging, base64
from typing import Any
import requests
from requests.auth import HTTPBasicAuth
from fastapi import FastAPI, Request
from fastapi.responses import StreamingResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware

ONSHAPE_ACCESS = os.environ.get("ONSHAPE_ACCESS", "")
ONSHAPE_SECRET = os.environ.get("ONSHAPE_SECRET", "")
ONSHAPE_BASE = "https://cad.onshape.com/api/v6"
PORT = int(os.environ.get("PORT", "8000"))

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("onshape-mcp")

app = FastAPI(title="Onshape MCP Server v2")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

def onshape_auth():
    return HTTPBasicAuth(ONSHAPE_ACCESS, ONSHAPE_SECRET)

def onshape_get(path, params=None):
    r = requests.get(f"{ONSHAPE_BASE}{path}", auth=onshape_auth(), params=params, timeout=30)
    return r.status_code, r.json() if r.status_code == 200 else r.text

def onshape_post(path, data=None):
    r = requests.post(f"{ONSHAPE_BASE}{path}", auth=onshape_auth(), json=data, timeout=60)
    return r.status_code, r.json() if r.status_code in (200, 201) else r.text

def onshape_delete(path):
    return requests.delete(f"{ONSHAPE_BASE}{path}", auth=onshape_auth(), timeout=30).status_code

def get_default_ws_and_ps(doc_id):
    s1, doc = onshape_get(f"/documents/{doc_id}")
    if s1 != 200: return None, None, None
    wid = doc.get("defaultWorkspace", {}).get("id", "")
    s2, elements = onshape_get(f"/documents/d/{doc_id}/w/{wid}/elements")
    eid = None
    if s2 == 200:
        for el in elements:
            if el.get("elementType") == "PARTSTUDIO": eid = el["id"]; break
    return wid, eid, doc.get("name", "")

def get_bounding_boxes(doc_id, wid, eid):
    s, parts = onshape_get(f"/parts/d/{doc_id}/w/{wid}/e/{eid}")
    dims = []
    if s == 200:
        for p in parts:
            pid = p['partId']
            s2, bb = onshape_get(f"/parts/d/{doc_id}/w/{wid}/e/{eid}/partid/{pid}/boundingboxes")
            if s2 == 200:
                dims.append({"name": p.get("name","?"), "width_mm": round((bb['highX']-bb['lowX'])*1000,1), "height_mm": round((bb['highY']-bb['lowY'])*1000,1), "depth_mm": round((bb['highZ']-bb['lowZ'])*1000,1)})
    return dims

def get_onpy_client():
    import onpy
    return onpy.Client(units="metric", onshape_access_token=ONSHAPE_ACCESS, onshape_secret_token=ONSHAPE_SECRET)

def get_onpy_planes(ps):
    from onpy.features.planes import DefaultPlane, DefaultPlaneOrientation
    return DefaultPlane(ps, DefaultPlaneOrientation.FRONT), DefaultPlane(ps, DefaultPlaneOrientation.TOP), DefaultPlane(ps, DefaultPlaneOrientation.RIGHT)

TOOLS = [
    {"name": "list_documents", "description": "List all Onshape documents.", "inputSchema": {"type": "object", "properties": {"limit": {"type": "integer", "default": 20}}}},
    {"name": "get_document_tabs", "description": "Get tabs in a document.", "inputSchema": {"type": "object", "properties": {"document_id": {"type": "string"}}, "required": ["document_id"]}},
    {"name": "get_part_dimensions", "description": "Get bounding box dimensions (mm) for all parts.", "inputSchema": {"type": "object", "properties": {"document_id": {"type": "string"}}, "required": ["document_id"]}},
    {"name": "get_screenshot", "description": "Get rendered screenshot. Returns base64 PNG.", "inputSchema": {"type": "object", "properties": {"document_id": {"type": "string"}, "view": {"type": "string", "description": "iso/front/top/right/back/inside", "default": "iso"}}, "required": ["document_id"]}},
    {"name": "create_document", "description": "Create empty document.", "inputSchema": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}},
    {"name": "create_box_part", "description": "Create solid box in new doc. Dims in mm.", "inputSchema": {"type": "object", "properties": {"document_name": {"type": "string"}, "part_name": {"type": "string", "default": "Box"}, "width_mm": {"type": "number"}, "height_mm": {"type": "number"}, "depth_mm": {"type": "number"}}, "required": ["document_name", "width_mm", "height_mm", "depth_mm"]}},
    {"name": "create_hollow_box", "description": "Create hollow box (housing). Dims in mm.", "inputSchema": {"type": "object", "properties": {"document_name": {"type": "string"}, "width_mm": {"type": "number"}, "height_mm": {"type": "number"}, "depth_mm": {"type": "number"}, "wall_mm": {"type": "number", "default": 5}}, "required": ["document_name", "width_mm", "height_mm", "depth_mm"]}},
    {"name": "create_box_with_dividers", "description": "Create hollow box with internal dividers.", "inputSchema": {"type": "object", "properties": {"document_name": {"type": "string"}, "width_mm": {"type": "number"}, "height_mm": {"type": "number"}, "depth_mm": {"type": "number"}, "wall_mm": {"type": "number", "default": 5}, "num_dividers": {"type": "integer", "default": 7}, "divider_thickness_mm": {"type": "number", "default": 4}}, "required": ["document_name", "width_mm", "height_mm", "depth_mm"]}},
    {"name": "create_cylinder", "description": "Create cylinder. Dims in mm.", "inputSchema": {"type": "object", "properties": {"document_name": {"type": "string"}, "diameter_mm": {"type": "number"}, "height_mm": {"type": "number"}}, "required": ["document_name", "diameter_mm", "height_mm"]}},
    {"name": "create_plate_with_holes", "description": "Create plate with holes. hole_positions = [[x_mm,y_mm],...]", "inputSchema": {"type": "object", "properties": {"document_name": {"type": "string"}, "width_mm": {"type": "number"}, "height_mm": {"type": "number"}, "thickness_mm": {"type": "number", "default": 8}, "hole_diameter_mm": {"type": "number", "default": 10}, "hole_positions": {"type": "array", "items": {"type": "array", "items": {"type": "number"}}}}, "required": ["document_name", "width_mm", "height_mm", "hole_positions"]}},
    {"name": "create_multi_part", "description": "Create multiple boxes in one doc. parts=[{name,width_mm,height_mm,depth_mm,x_mm,y_mm}]", "inputSchema": {"type": "object", "properties": {"document_name": {"type": "string"}, "parts": {"type": "array", "items": {"type": "object", "properties": {"name": {"type": "string"}, "width_mm": {"type": "number"}, "height_mm": {"type": "number"}, "depth_mm": {"type": "number"}, "x_mm": {"type": "number", "default": 0}, "y_mm": {"type": "number", "default": 0}}, "required": ["name", "width_mm", "height_mm", "depth_mm"]}}}, "required": ["document_name", "parts"]}},
    {"name": "delete_document", "description": "Delete a document.", "inputSchema": {"type": "object", "properties": {"document_id": {"type": "string"}}, "required": ["document_id"]}},
    {"name": "create_version", "description": "Create version snapshot.", "inputSchema": {"type": "object", "properties": {"document_id": {"type": "string"}, "version_name": {"type": "string", "default": "Backup"}}, "required": ["document_id"]}},
]

# HANDLERS
def handle_list_documents(args):
    s, data = onshape_get("/documents", params={"limit": args.get("limit",20), "sortColumn": "modifiedAt", "sortOrder": "desc"})
    if s != 200: return json.dumps({"error": str(data)})
    docs = [{"name": d["name"], "id": d["id"], "link": f"https://cad.onshape.com/documents/{d['id']}/w/{d.get('defaultWorkspace',{}).get('id','')}"} for d in data.get("items",[])]
    return json.dumps({"count": len(docs), "documents": docs}, indent=2)

def handle_create_document(args):
    s, data = onshape_post("/documents", {"name": args.get("name","Untitled"), "isPublic": False})
    if s not in (200,201): return json.dumps({"error": str(data)})
    did, wid = data["id"], data.get("defaultWorkspace",{}).get("id","")
    return json.dumps({"success": True, "document_id": did, "link": f"https://cad.onshape.com/documents/{did}/w/{wid}"}, indent=2)

def handle_get_document_tabs(args):
    wid, eid, name = get_default_ws_and_ps(args["document_id"])
    if not wid: return json.dumps({"error": "Not found"})
    s, elements = onshape_get(f"/documents/d/{args['document_id']}/w/{wid}/elements")
    return json.dumps({"document_name": name, "tabs": [{"name": e["name"], "type": e.get("elementType","?"), "id": e["id"]} for e in (elements if s==200 else [])]}, indent=2)

def handle_get_part_dimensions(args):
    wid, eid, name = get_default_ws_and_ps(args["document_id"])
    if not wid or not eid: return json.dumps({"error": "Not found"})
    return json.dumps({"document_name": name, "parts": get_bounding_boxes(args["document_id"], wid, eid)}, indent=2)

def handle_get_screenshot(args):
    wid, eid, name = get_default_ws_and_ps(args["document_id"])
    if not wid or not eid: return json.dumps({"error": "Not found"})
    views = {"iso":"0.7071,0.4082,-0.5774,0,-0.7071,0.4082,-0.5774,0,0,0.8165,0.5774,0","front":"1,0,0,0,0,1,0,0,0,0,1,0","top":"1,0,0,0,0,0,-1,0,0,1,0,0","right":"0,0,-1,0,0,1,0,0,1,0,0,0","back":"-1,0,0,0,0,1,0,0,0,0,-1,0","inside":"-0.866,0.25,0.433,0,0.5,0.433,0.75,0,0,0.866,-0.5,0"}
    r = requests.get(f"{ONSHAPE_BASE}/partstudios/d/{args['document_id']}/w/{wid}/e/{eid}/shadedviews", auth=onshape_auth(), params={"outputHeight":900,"outputWidth":1200,"viewMatrix":views.get(args.get("view","iso"),views["iso"]),"edges":"show"}, timeout=30)
    if r.status_code == 200:
        imgs = r.json().get("images",[])
        if imgs: return json.dumps({"document_name": name, "view": args.get("view","iso"), "image_base64": imgs[0], "image_format": "png"})
    return json.dumps({"error": f"Failed: {r.status_code}"})

def handle_delete_document(args):
    return json.dumps({"success": onshape_delete(f"/documents/{args['document_id']}") in (200,204)})

def handle_create_version(args):
    s, data = onshape_post(f"/documents/d/{args['document_id']}/versions", {"name": args.get("version_name","Backup")})
    return json.dumps({"success": s in (200,201), "version_id": data.get("id","") if isinstance(data,dict) else ""})

def _build(doc_name, fn):
    try:
        client = get_onpy_client()
        doc = client.create_document(doc_name)
        ps = doc.list_partstudios()[0]
        front, top, right = get_onpy_planes(ps)
        fn(ps, front, top, right)
        ws = doc.default_workspace
        did, wid, eid = doc.id, ws.id, ps.id
        return json.dumps({"success": True, "document_id": did, "link": f"https://cad.onshape.com/documents/{did}/w/{wid}/e/{eid}", "parts": get_bounding_boxes(did, wid, eid)}, indent=2)
    except Exception as e:
        logger.error(f"Build error: {e}")
        return json.dumps({"error": str(e)})

def handle_create_box_part(args):
    w,h,d = args["width_mm"]/1000, args["height_mm"]/1000, args["depth_mm"]/1000
    pn = args.get("part_name","Box")
    def fn(ps,f,t,r):
        sk=ps.add_sketch(f,name="Profile"); sk.add_corner_rectangle(corner_1=(-w/2,0),corner_2=(w/2,h)); ps.add_extrude(sk.faces,distance=d,name=pn)
    return _build(args.get("document_name","Box"), fn)

def handle_create_hollow_box(args):
    w,h,d,wall = args["width_mm"]/1000, args["height_mm"]/1000, args["depth_mm"]/1000, args.get("wall_mm",5)/1000
    def fn(ps,f,t,r):
        sk=ps.add_sketch(f,name="Outer"); sk.add_corner_rectangle(corner_1=(-w/2,0),corner_2=(w/2,h)); ps.add_extrude(sk.faces,distance=d,name="Shell")
        sk2=ps.add_sketch(f,name="Inner"); sk2.add_corner_rectangle(corner_1=(-w/2+wall,wall),corner_2=(w/2-wall,h-wall)); ps.add_extrude(sk2.faces,distance=d-2*wall,name="Hollow",subtract_from=ps.list_parts()[0])
    return _build(args.get("document_name","Hollow Box"), fn)

def handle_create_box_with_dividers(args):
    w,h,d,wall = args["width_mm"]/1000, args["height_mm"]/1000, args["depth_mm"]/1000, args.get("wall_mm",5)/1000
    n_div, div_t = args.get("num_dividers",7), args.get("divider_thickness_mm",4)/1000
    def fn(ps,f,t,r):
        sk=ps.add_sketch(f,name="Outer"); sk.add_corner_rectangle(corner_1=(-w/2,0),corner_2=(w/2,h)); ps.add_extrude(sk.faces,distance=d,name="Shell")
        sk2=ps.add_sketch(f,name="Inner"); sk2.add_corner_rectangle(corner_1=(-w/2+wall,wall),corner_2=(w/2-wall,h-wall)); ps.add_extrude(sk2.faces,distance=d-2*wall,name="Hollow",subtract_from=ps.list_parts()[0])
        iw=w-2*wall; sp=iw/(n_div+1)
        dp=ps.add_offset_plane(f,distance=wall,name="DivPlane")
        sk3=ps.add_sketch(dp,name="Dividers")
        for i in range(1,n_div+1):
            x=-w/2+wall+sp*i; sk3.add_corner_rectangle(corner_1=(x-div_t/2,wall),corner_2=(x+div_t/2,h-wall))
        ps.add_extrude(sk3.faces,distance=d-2*wall,name="Dividers",merge_with=ps.list_parts()[0])
    return _build(args.get("document_name","Box Dividers"), fn)

def handle_create_cylinder(args):
    dia,h = args["diameter_mm"]/1000, args["height_mm"]/1000
    def fn(ps,f,t,r):
        sk=ps.add_sketch(f,name="Circle"); sk.add_circle(center=(0,h/2),radius=dia/2); ps.add_extrude(sk.faces,distance=h,name="Cylinder")
    return _build(args.get("document_name","Cylinder"), fn)

def handle_create_plate_with_holes(args):
    w,h,t = args["width_mm"]/1000, args["height_mm"]/1000, args.get("thickness_mm",8)/1000
    hd, holes = args.get("hole_diameter_mm",10)/1000, args.get("hole_positions",[])
    def fn(ps,f,top,r):
        sk=ps.add_sketch(f,name="Plate"); sk.add_corner_rectangle(corner_1=(-w/2,0),corner_2=(w/2,h)); ps.add_extrude(sk.faces,distance=t,name="Body")
        if holes:
            sk2=ps.add_sketch(f,name="Holes")
            for p in holes: sk2.add_circle(center=(p[0]/1000,p[1]/1000),radius=hd/2)
            ps.add_extrude(sk2.faces,distance=t,name="Cuts",subtract_from=ps.list_parts()[0])
    return _build(args.get("document_name","Plate"), fn)

def handle_create_multi_part(args):
    specs = args.get("parts",[])
    def fn(ps,f,t,r):
        for spec in specs:
            pw,ph,pd = spec["width_mm"]/1000, spec["height_mm"]/1000, spec["depth_mm"]/1000
            px,py = spec.get("x_mm",0)/1000, spec.get("y_mm",0)/1000
            sk=ps.add_sketch(f,name=spec.get("name","Part")); sk.add_corner_rectangle(corner_1=(px-pw/2,py),corner_2=(px+pw/2,py+ph)); ps.add_extrude(sk.faces,distance=pd,name=spec.get("name","Part"))
    return _build(args.get("document_name","Multi"), fn)

TOOL_HANDLERS = {t["name"]: globals()[f"handle_{t['name']}"] for t in TOOLS}

# MCP PROTOCOL
def handle_mcp_message(msg):
    method, msg_id, params = msg.get("method",""), msg.get("id"), msg.get("params",{})
    if method == "initialize": return {"jsonrpc":"2.0","id":msg_id,"result":{"protocolVersion":"2024-11-05","capabilities":{"tools":{}},"serverInfo":{"name":"onshape-mcp","version":"2.0.0"}}}
    if method == "notifications/initialized": return None
    if method == "tools/list": return {"jsonrpc":"2.0","id":msg_id,"result":{"tools":TOOLS}}
    if method == "tools/call":
        handler = TOOL_HANDLERS.get(params.get("name",""))
        if not handler: return {"jsonrpc":"2.0","id":msg_id,"error":{"code":-32601,"message":"Unknown tool"}}
        try:
            result = handler(params.get("arguments",{}))
            return {"jsonrpc":"2.0","id":msg_id,"result":{"content":[{"type":"text","text":result}]}}
        except Exception as e:
            return {"jsonrpc":"2.0","id":msg_id,"error":{"code":-32603,"message":str(e)}}
    if method == "ping": return {"jsonrpc":"2.0","id":msg_id,"result":{}}
    return {"jsonrpc":"2.0","id":msg_id,"error":{"code":-32601,"message":f"Unknown: {method}"}}

sessions = {}

@app.get("/sse")
async def sse_endpoint():
    sid = str(uuid.uuid4()); queue = asyncio.Queue(); sessions[sid] = queue
    async def stream():
        yield f"event: endpoint\ndata: /messages?session_id={sid}\n\n"
        try:
            while True:
                try: msg = await asyncio.wait_for(queue.get(), timeout=30); yield f"event: message\ndata: {json.dumps(msg)}\n\n"
                except asyncio.TimeoutError: yield ": keepalive\n\n"
        except asyncio.CancelledError: pass
        finally: sessions.pop(sid, None)
    return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control":"no-cache","Connection":"keep-alive","X-Accel-Buffering":"no"})

@app.post("/messages")
async def messages_endpoint(request: Request):
    sid = request.query_params.get("session_id","")
    if sid not in sessions: return JSONResponse({"error":"Invalid session"}, status_code=400)
    response = handle_mcp_message(await request.json())
    if response: await sessions[sid].put(response)
    return JSONResponse({"status":"ok"})

@app.get("/")
async def root():
    ok = False
    try: s,_ = onshape_get("/documents",params={"limit":1}); ok=(s==200)
    except: pass
    return {"service":"Onshape MCP Server","version":"2.0.0","status":"running","onshape_connected":ok,"tools":[t["name"] for t in TOOLS]}

@app.get("/health")
async def health():
    return {"status":"ok"}

if __name__ == "__main__":
    import uvicorn
    if not ONSHAPE_ACCESS or not ONSHAPE_SECRET: logger.error("Set ONSHAPE_ACCESS and ONSHAPE_SECRET!"); exit(1)
    uvicorn.run(app, host="0.0.0.0", port=PORT)
