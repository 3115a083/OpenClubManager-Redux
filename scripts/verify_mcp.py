"""Test the optional MCP HTTP entry point with synthetic local credentials."""
import os
os.environ.update(MCP_BEARER_TOKEN="synthetic-local-test-token-not-a-secret",MCP_DOMAIN="mcp.example.invalid",REDUX_INTERNAL_URL="http://proxy:8080",REDUX_API_TOKEN="synthetic-test",CLUB_DOMAIN="club.example.invalid")
from starlette.testclient import TestClient
from integrations.mcp_server import app
with TestClient(app,base_url="http://mcp.example.invalid") as client:
    assert client.post("/mcp").status_code==401
    headers={"Authorization":"Bearer "+os.environ["MCP_BEARER_TOKEN"],"Accept":"application/json, text/event-stream"}
    response=client.post("/mcp",headers=headers,json={"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-03-26","capabilities":{},"clientInfo":{"name":"synthetic","version":"1.0"}}})
    assert response.status_code==200
    response=client.post("/mcp",headers=headers,json={"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}})
    assert response.status_code==200
    assert {t["name"] for t in response.json()["result"]["tools"]}=={"financial_summary","list_accounts","list_dues","propose_booking"}
    assert client.post("/mcp",headers={**headers,"Origin":"https://untrusted.invalid"}).status_code==401
    print("MCP authentication, initialization, tool listing and origin rejection verified.")
