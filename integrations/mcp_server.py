"""Opt-in MCP server with separate bearer gate and proposal-only writes."""
import hmac
import os
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
import uvicorn
from .client import request,proposal

secret=os.environ["MCP_BEARER_TOKEN"]
if len(secret)<32:raise ValueError("MCP bearer secret must have >=32 characters.")
mcp=FastMCP("OpenClubManager Redux",stateless_http=True,json_response=True,host="0.0.0.0",port=8080,streamable_http_path="/mcp",transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=True,allowed_hosts=[os.environ["MCP_DOMAIN"],os.environ["MCP_DOMAIN"]+":443","localhost:8080"],allowed_origins=[]))

@mcp.tool()
def financial_summary()->dict:
    """Read financial totals for the token's club."""
    return request("summary")

@mcp.tool()
def list_accounts()->dict:
    """Read account identifiers and names."""
    return request("accounts")

@mcp.tool()
def list_dues()->dict:
    """Read contribution balances and opaque demand identifiers."""
    return request("dues")

@mcp.tool()
def propose_booking(kind:str,amount:str,account:str,text:str,request_id:str,demand:str="")->dict:
    """Submit a booking proposal with a unique request UUID. Requires human confirmation in Redux."""
    import uuid
    if kind not in ("expense","income","payment","refund"):raise ValueError("Unsupported kind.")
    return proposal(kind,amount,account,text,demand,uuid.UUID(request_id))

inner=mcp.streamable_http_app()
async def app(scope,receive,send):
    if scope["type"]=="http":
        headers=dict(scope["headers"])
        if headers.get(b"origin") or not hmac.compare_digest(headers.get(b"authorization",b""),("Bearer "+secret).encode()):
            await send({"type":"http.response.start","status":401,"headers":[(b"content-type",b"text/plain"),(b"www-authenticate",b"Bearer")]})
            await send({"type":"http.response.body","body":b"Unauthorized"});return
    await inner(scope,receive,send)

if __name__=="__main__":
    uvicorn.run(app,host="0.0.0.0",port=8080,access_log=False)
