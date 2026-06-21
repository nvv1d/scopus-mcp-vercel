"""
Scopus MCP Server for Vercel
Provides access to Scopus API via Model Context Protocol (MCP)
"""

import base64
import hashlib
import hmac
import html
import json
import os
import secrets
import time
import urllib.request
import urllib.parse
from http.server import BaseHTTPRequestHandler
from typing import Dict, Any

# Environment variable for Scopus API Key
SCOPUS_API_KEY = os.environ.get("SCOPUS_API_KEY", "")
OAUTH_CLIENT_ID = os.environ.get("OAUTH_CLIENT_ID", "scopus-mcp")
OAUTH_CLIENT_SECRET = os.environ.get("OAUTH_CLIENT_SECRET", "")
OAUTH_STATE_SECRET = os.environ.get("OAUTH_STATE_SECRET", OAUTH_CLIENT_SECRET)
OAUTH_SCOPE = "scopus.read"
TOKEN_TTL_SECONDS = 60 * 60 * 24

# MCP Tool Definitions
TOOLS = [
    {
        "name": "search_scopus",
        "description": "Search for academic publications in Scopus database. Returns title, authors, publication year, journal, DOI, citation count, and abstract (if available).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Search query. Use field codes like TITLE(), AUTHOR-NAME(), etc. Example: 'TITLE(machine learning) AND PUBYEAR > 2020'"
                },
                "count": {
                    "type": "integer",
                    "description": "Number of results to return (default: 10, max: 25)",
                    "default": 10
                },
                "sort": {
                    "type": "string",
                    "description": "Sort order: 'relevance', 'citedby-count', 'pubyear' (default: relevance)",
                    "default": "relevance"
                }
            },
            "required": ["query"]
        }
    },
    {
        "name": "get_abstract",
        "description": "Retrieve detailed abstract and metadata for a specific Scopus document by its Scopus ID or DOI.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "identifier": {
                    "type": "string",
                    "description": "Scopus ID (EID) or DOI of the document"
                },
                "id_type": {
                    "type": "string",
                    "description": "Type of identifier: 'scopus_id' or 'doi' (default: scopus_id)",
                    "default": "scopus_id"
                }
            },
            "required": ["identifier"]
        }
    },
    {
        "name": "get_author_info",
        "description": "Retrieve author information including affiliation, h-index, document count, and citation metrics.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "author_id": {
                    "type": "string",
                    "description": "Scopus Author ID (numeric)"
                }
            },
            "required": ["author_id"]
        }
    },
    {
        "name": "search_authors",
        "description": "Search for authors by name and retrieve their Scopus IDs and basic information.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "author_name": {
                    "type": "string",
                    "description": "Author name to search for"
                },
                "count": {
                    "type": "integer",
                    "description": "Number of results to return (default: 10)",
                    "default": 10
                }
            },
            "required": ["author_name"]
        }
    }
]


def get_issuer(handler_obj: BaseHTTPRequestHandler) -> str:
    """Build the public issuer URL from the incoming Vercel request."""
    proto = handler_obj.headers.get("X-Forwarded-Proto", "https")
    host = handler_obj.headers.get("X-Forwarded-Host", handler_obj.headers.get("Host", "localhost"))
    return f"{proto}://{host}"

def send_json(handler_obj: BaseHTTPRequestHandler, status: int, payload: Dict[str, Any], extra_headers: Dict[str, str] = None):
    """Send a JSON response with CORS headers."""
    handler_obj.send_response(status)
    handler_obj.send_header("Content-Type", "application/json")
    handler_obj.send_header("Access-Control-Allow-Origin", "*")
    if extra_headers:
        for key, value in extra_headers.items():
            handler_obj.send_header(key, value)
    handler_obj.end_headers()
    handler_obj.wfile.write(json.dumps(payload, ensure_ascii=False).encode())

def oauth_metadata(issuer: str) -> Dict[str, Any]:
    """Return OAuth 2.0 Authorization Server Metadata for Claude discovery."""
    return {
        "issuer": issuer,
        "authorization_endpoint": f"{issuer}/oauth/authorize",
        "token_endpoint": f"{issuer}/oauth/token",
        "registration_endpoint": f"{issuer}/oauth/register",
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code", "refresh_token"],
        "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": ["client_secret_post", "client_secret_basic", "none"],
        "scopes_supported": [OAUTH_SCOPE],
    }

def protected_resource_metadata(issuer: str) -> Dict[str, Any]:
    """Return OAuth Protected Resource Metadata for MCP clients."""
    return {
        "resource": f"{issuer}/mcp",
        "authorization_servers": [issuer],
        "scopes_supported": [OAUTH_SCOPE],
        "bearer_methods_supported": ["header"],
    }

def is_known_client(client_id: str) -> bool:
    """Validate the static Claude client ID."""
    return client_id == OAUTH_CLIENT_ID or client_id.startswith("claude-")

def verify_client_secret(client_id: str, client_secret: str) -> bool:
    """Validate static client credentials configured in Claude advanced settings."""
    if client_id == OAUTH_CLIENT_ID:
        return secrets.compare_digest(client_secret or "", OAUTH_CLIENT_SECRET)
    return client_id.startswith("claude-")

def verify_pkce(code_verifier: str, code_challenge: str) -> bool:
    """Validate an OAuth S256 PKCE verifier."""
    digest = hashlib.sha256(code_verifier.encode()).digest()
    computed = base64.urlsafe_b64encode(digest).decode().rstrip("=")
    return secrets.compare_digest(computed, code_challenge)

def b64url_encode(data: bytes) -> str:
    """Encode bytes using unpadded base64url."""
    return base64.urlsafe_b64encode(data).decode().rstrip("=")

def b64url_decode(data: str) -> bytes:
    """Decode unpadded base64url data."""
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)

def get_signing_secret() -> bytes:
    """Return the durable secret used for stateless OAuth codes and tokens."""
    if not OAUTH_STATE_SECRET:
        raise ValueError("OAUTH_STATE_SECRET or OAUTH_CLIENT_SECRET must be configured")
    return OAUTH_STATE_SECRET.encode()

def sign_payload(payload: Dict[str, Any]) -> str:
    """Create a stateless signed token so OAuth state survives Vercel instances."""
    encoded_payload = b64url_encode(json.dumps(payload, separators=(",", ":")).encode())
    signature = hmac.new(get_signing_secret(), encoded_payload.encode(), hashlib.sha256).digest()
    return f"{encoded_payload}.{b64url_encode(signature)}"

def verify_signed_payload(token: str, expected_type: str) -> Dict[str, Any]:
    """Verify a signed token and return its payload."""
    encoded_payload, encoded_signature = token.split(".", 1)
    expected_signature = b64url_encode(
        hmac.new(get_signing_secret(), encoded_payload.encode(), hashlib.sha256).digest()
    )
    if not secrets.compare_digest(encoded_signature, expected_signature):
        raise ValueError("invalid signature")
    payload = json.loads(b64url_decode(encoded_payload).decode())
    if payload.get("typ") != expected_type or payload.get("exp", 0) < time.time():
        raise ValueError("expired or invalid token")
    return payload

def is_authorized(headers) -> bool:
    """Check the Bearer access token on protected MCP requests."""
    auth_header = headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        return False
    token = auth_header.split(" ", 1)[1].strip()
    try:
        verify_signed_payload(token, "access")
        return True
    except Exception:
        return False

def make_scopus_request(endpoint: str, params: Dict[str, str]) -> Dict[str, Any]:
    """Make a request to Scopus API"""
    if not SCOPUS_API_KEY:
        raise ValueError("SCOPUS_API_KEY environment variable is not set")
    
    base_url = f"https://api.elsevier.com/content/{endpoint}"
    query_string = urllib.parse.urlencode(params)
    url = f"{base_url}?{query_string}"
    
    headers = {
        "X-ELS-APIKey": SCOPUS_API_KEY,
        "Accept": "application/json"
    }
    
    req = urllib.request.Request(url, headers=headers)
    
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            data = response.read()
            return json.loads(data.decode('utf-8'))
    except urllib.error.HTTPError as e:
        error_body = e.read().decode('utf-8')
        raise Exception(f"Scopus API error ({e.code}): {error_body}")
    except Exception as e:
        raise Exception(f"Request failed: {str(e)}")

def search_scopus_core(query: str, count: int = 10, sort: str = "relevance") -> str:
    """Search Scopus database"""
    # Map sort parameter
    sort_map = {
        "relevance": "-relevancy",
        "citedby-count": "-citedby-count",
        "pubyear": "-pubyear"
    }
    sort_param = sort_map.get(sort, "-relevancy")
    
    params = {
        "query": query,
        "count": str(min(count, 25)),
        "sort": sort_param,
        "field": "dc:title,dc:creator,prism:publicationName,prism:coverDate,citedby-count,dc:identifier,prism:doi,dc:description"
    }
    
    result = make_scopus_request("search/scopus", params)
    
    # Parse results
    entries = result.get("search-results", {}).get("entry", [])
    
    if not entries:
        return "No results found."
    
    output = []
    for i, entry in enumerate(entries, 1):
        title = entry.get("dc:title", "No title")
        authors = entry.get("dc:creator", "Unknown")
        journal = entry.get("prism:publicationName", "N/A")
        year = entry.get("prism:coverDate", "N/A")[:4] if entry.get("prism:coverDate") else "N/A"
        citations = entry.get("citedby-count", "0")
        doi = entry.get("prism:doi", "N/A")
        scopus_id = entry.get("dc:identifier", "").replace("SCOPUS_ID:", "")
        
        output.append(
            f"{i}. {title}\n"
            f"   Authors: {authors}\n"
            f"   Journal: {journal} ({year})\n"
            f"   Citations: {citations}\n"
            f"   DOI: {doi}\n"
            f"   Scopus ID: {scopus_id}\n"
        )
    
    return "\n".join(output)

def get_abstract_core(identifier: str, id_type: str = "scopus_id") -> str:
    """Get abstract for a document"""
    if id_type == "doi":
        endpoint = f"abstract/doi/{identifier}"
        params = {}
    else:
        # Scopus EID format: 2-s2.0-{id}
        eid = identifier if identifier.startswith("2-s2.0-") else f"2-s2.0-{identifier}"
        endpoint = f"abstract/eid/{eid}"
        params = {}
    
    result = make_scopus_request(endpoint, params)
    
    # Parse abstract retrieval response
    core_data = result.get("abstracts-retrieval-response", {}).get("coredata", {})
    item = result.get("abstracts-retrieval-response", {}).get("item", {})
    
    title = core_data.get("dc:title", "No title")
    abstract = core_data.get("dc:description", "No abstract available")
    
    # Get authors
    authors_data = result.get("abstracts-retrieval-response", {}).get("authors", {}).get("author", [])
    if isinstance(authors_data, dict):
        authors_data = [authors_data]
    authors = ", ".join([a.get("ce:indexed-name", "") for a in authors_data[:5]])
    if len(authors_data) > 5:
        authors += " et al."
    
    journal = core_data.get("prism:publicationName", "N/A")
    year = core_data.get("prism:coverDate", "N/A")[:4] if core_data.get("prism:coverDate") else "N/A"
    citations = core_data.get("citedby-count", "0")
    doi = core_data.get("prism:doi", "N/A")
    
    output = (
        f"Title: {title}\n\n"
        f"Authors: {authors}\n"
        f"Journal: {journal} ({year})\n"
        f"Citations: {citations}\n"
        f"DOI: {doi}\n\n"
        f"Abstract:\n{abstract}"
    )
    
    return output

def get_author_info_core(author_id: str) -> str:
    """Get author information"""
    endpoint = f"author/author_id/{author_id}"
    params = {}
    
    result = make_scopus_request(endpoint, params)
    
    # Parse author profile
    profile = result.get("author-retrieval-response", [{}])[0]
    core_data = profile.get("coredata", {})
    
    name = core_data.get("dc:identifier", "").replace("AUTHOR_ID:", "")
    preferred_name = profile.get("author-profile", {}).get("preferred-name", {})
    full_name = f"{preferred_name.get('given-name', '')} {preferred_name.get('surname', '')}".strip()
    
    # Affiliation
    affiliation_current = profile.get("author-profile", {}).get("affiliation-current", {})
    if isinstance(affiliation_current, list):
        affiliation_current = affiliation_current[0] if affiliation_current else {}
    affiliation = affiliation_current.get("affiliation", {}).get("ip-doc", {}).get("afdispname", "N/A")
    
    # Metrics
    doc_count = core_data.get("document-count", "0")
    cited_by = core_data.get("cited-by-count", "0")
    h_index = profile.get("h-index", "N/A")
    
    output = (
        f"Author: {full_name}\n"
        f"Author ID: {author_id}\n"
        f"Affiliation: {affiliation}\n"
        f"Document Count: {doc_count}\n"
        f"Citations: {cited_by}\n"
        f"h-index: {h_index}"
    )
    
    return output

def search_authors_core(author_name: str, count: int = 10) -> str:
    """Search for authors"""
    params = {
        "query": f"AUTHFIRST({author_name}) OR AUTHLAST({author_name})",
        "count": str(count)
    }
    
    result = make_scopus_request("search/author", params)
    
    entries = result.get("search-results", {}).get("entry", [])
    
    if not entries:
        return "No authors found."
    
    output = []
    for i, entry in enumerate(entries, 1):
        author_id = entry.get("dc:identifier", "").replace("AUTHOR_ID:", "")
        name = entry.get("preferred-name", {})
        full_name = f"{name.get('given-name', '')} {name.get('surname', '')}".strip()
        affiliation = entry.get("affiliation-current", {}).get("affiliation-name", "N/A")
        doc_count = entry.get("document-count", "0")
        
        output.append(
            f"{i}. {full_name}\n"
            f"   Author ID: {author_id}\n"
            f"   Affiliation: {affiliation}\n"
            f"   Documents: {doc_count}\n"
        )
    
    return "\n".join(output)

def handle_mcp_request(body: Dict[str, Any]) -> Dict[str, Any]:
    """Handle MCP JSON-RPC request"""
    method = body.get("method")
    request_id = body.get("id")
    
    try:
        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": request_id,
                "result": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {
                        "tools": {}
                    },
                    "serverInfo": {
                        "name": "scopus-mcp",
                        "version": "1.0.0"
                    }
                }
            }
        
        elif method == "tools/list":
            return {
                "jsonrpc": "2.0",
                "id": request_id,
                "result": {"tools": TOOLS}
            }
        
        elif method == "notifications/initialized":
            # Notification - no response needed
            return None
        
        elif method == "tools/call":
            params = body.get("params", {})
            tool_name = params.get("name")
            arguments = params.get("arguments", {})
            
            if tool_name == "search_scopus":
                result_text = search_scopus_core(
                    query=arguments.get("query"),
                    count=arguments.get("count", 10),
                    sort=arguments.get("sort", "relevance")
                )
            elif tool_name == "get_abstract":
                result_text = get_abstract_core(
                    identifier=arguments.get("identifier"),
                    id_type=arguments.get("id_type", "scopus_id")
                )
            elif tool_name == "get_author_info":
                result_text = get_author_info_core(
                    author_id=arguments.get("author_id")
                )
            elif tool_name == "search_authors":
                result_text = search_authors_core(
                    author_name=arguments.get("author_name"),
                    count=arguments.get("count", 10)
                )
            else:
                raise ValueError(f"Unknown tool: {tool_name}")
            
            return {
                "jsonrpc": "2.0",
                "id": request_id,
                "result": {
                    "content": [
                        {
                            "type": "text",
                            "text": result_text
                        }
                    ]
                }
            }
        
        else:
            return {
                "jsonrpc": "2.0",
                "id": request_id,
                "error": {
                    "code": -32601,
                    "message": f"Method not found: {method}"
                }
            }
    
    except Exception as e:
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "error": {
                "code": -32603,
                "message": str(e)
            }
        }

class handler(BaseHTTPRequestHandler):
    """Vercel serverless function handler"""
    
    def do_OPTIONS(self):
        """Handle CORS preflight"""
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, Mcp-Session-Id")
        self.end_headers()
    
    def do_GET(self):
        """Handle GET requests for OAuth discovery, consent, and server info."""
        issuer = get_issuer(self)
        parsed_path = urllib.parse.urlparse(self.path)
        path = parsed_path.path

        if path in ("/.well-known/oauth-authorization-server", "/.well-known/oauth-authorization-server/mcp"):
            send_json(self, 200, oauth_metadata(issuer))
            return

        if path in ("/.well-known/oauth-protected-resource", "/.well-known/oauth-protected-resource/mcp"):
            send_json(self, 200, protected_resource_metadata(issuer))
            return

        if path == "/oauth/authorize":
            params = urllib.parse.parse_qs(parsed_path.query)
            client_id = params.get("client_id", [""])[0]
            redirect_uri = params.get("redirect_uri", [""])[0]
            state = params.get("state", [""])[0]
            code_challenge = params.get("code_challenge", [""])[0]
            code_challenge_method = params.get("code_challenge_method", [""])[0]
            scope = params.get("scope", [OAUTH_SCOPE])[0]

            if not is_known_client(client_id) or not redirect_uri or code_challenge_method != "S256" or not code_challenge:
                send_json(self, 400, {"error": "invalid_request"})
                return

            escaped = {
                "client_id": html.escape(client_id),
                "redirect_uri": html.escape(redirect_uri),
                "state": html.escape(state),
                "code_challenge": html.escape(code_challenge),
                "scope": html.escape(scope),
            }
            page = f"""<!doctype html>
<html><head><title>Authorize Scopus MCP</title></head>
<body>
  <h1>Authorize Scopus MCP</h1>
  <p>Allow Claude to use this connector to search Scopus with scope <strong>{escaped['scope']}</strong>.</p>
  <form method="post" action="/oauth/authorize">
    <input type="hidden" name="client_id" value="{escaped['client_id']}">
    <input type="hidden" name="redirect_uri" value="{escaped['redirect_uri']}">
    <input type="hidden" name="state" value="{escaped['state']}">
    <input type="hidden" name="code_challenge" value="{escaped['code_challenge']}">
    <input type="hidden" name="scope" value="{escaped['scope']}">
    <button type="submit">Authorize</button>
  </form>
</body></html>"""
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(page.encode())
            return

        response = {
            "name": "Scopus MCP Server",
            "version": "1.0.0",
            "description": "MCP server for Scopus academic database API",
            "protocol": "mcp",
            "mcp_url": f"{issuer}/mcp",
            "authorization": oauth_metadata(issuer),
            "tools": [tool["name"] for tool in TOOLS]
        }
        send_json(self, 200, response)

    def do_POST(self):
        """Handle OAuth and MCP JSON-RPC POST requests."""
        parsed_path = urllib.parse.urlparse(self.path)
        path = parsed_path.path
        content_length = int(self.headers.get('Content-Length', 0))
        body = self.rfile.read(content_length)

        if path == "/oauth/register":
            client_id = f"claude-{secrets.token_urlsafe(16)}"
            send_json(self, 201, {
                "client_id": client_id,
                "client_secret": secrets.token_urlsafe(32),
                "client_id_issued_at": int(time.time()),
                "token_endpoint_auth_method": "client_secret_post",
                "grant_types": ["authorization_code", "refresh_token"],
                "response_types": ["code"],
                "scope": OAUTH_SCOPE,
            })
            return

        if path == "/oauth/authorize":
            form = urllib.parse.parse_qs(body.decode('utf-8'))
            client_id = form.get("client_id", [""])[0]
            redirect_uri = form.get("redirect_uri", [""])[0]
            state = form.get("state", [""])[0]
            code_challenge = form.get("code_challenge", [""])[0]
            scope = form.get("scope", [OAUTH_SCOPE])[0]

            if not is_known_client(client_id) or not redirect_uri or not code_challenge:
                send_json(self, 400, {"error": "invalid_request"})
                return

            try:
                code = sign_payload({
                    "typ": "code",
                    "client_id": client_id,
                    "redirect_uri": redirect_uri,
                    "code_challenge": code_challenge,
                    "scope": scope,
                    "exp": time.time() + 300,
                })
            except ValueError as e:
                send_json(self, 500, {"error": "server_error", "error_description": str(e)})
                return
            separator = "&" if "?" in redirect_uri else "?"
            location = f"{redirect_uri}{separator}code={urllib.parse.quote(code)}"
            if state:
                location += f"&state={urllib.parse.quote(state)}"
            self.send_response(302)
            self.send_header("Location", location)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            return

        if path == "/oauth/token":
            form = urllib.parse.parse_qs(body.decode('utf-8'))
            grant_type = form.get("grant_type", [""])[0]
            client_id = form.get("client_id", [OAUTH_CLIENT_ID])[0]
            client_secret = form.get("client_secret", [""])[0]

            auth_header = self.headers.get("Authorization", "")
            if auth_header.startswith("Basic "):
                decoded = base64.b64decode(auth_header.split(" ", 1)[1]).decode()
                client_id, client_secret = decoded.split(":", 1)

            if client_id == OAUTH_CLIENT_ID and not verify_client_secret(client_id, client_secret):
                send_json(self, 401, {"error": "invalid_client"})
                return
            if client_id != OAUTH_CLIENT_ID and client_secret and not verify_client_secret(client_id, client_secret):
                send_json(self, 401, {"error": "invalid_client"})
                return

            if grant_type == "authorization_code":
                code = form.get("code", [""])[0]
                code_verifier = form.get("code_verifier", [""])[0]
                redirect_uri = form.get("redirect_uri", [""])[0]
                try:
                    code_data = verify_signed_payload(code, "code")
                except Exception:
                    send_json(self, 400, {"error": "invalid_grant"})
                    return

                if code_data["redirect_uri"] != redirect_uri:
                    send_json(self, 400, {"error": "invalid_grant"})
                    return
                if not verify_pkce(code_verifier, code_data["code_challenge"]):
                    send_json(self, 400, {"error": "invalid_grant"})
                    return

                access_token = sign_payload({
                    "typ": "access",
                    "client_id": code_data["client_id"],
                    "scope": code_data["scope"],
                    "exp": time.time() + TOKEN_TTL_SECONDS,
                })
                refresh_token = sign_payload({
                    "typ": "refresh",
                    "client_id": code_data["client_id"],
                    "scope": code_data["scope"],
                    "exp": time.time() + (TOKEN_TTL_SECONDS * 30),
                })
                send_json(self, 200, {
                    "access_token": access_token,
                    "refresh_token": refresh_token,
                    "token_type": "Bearer",
                    "expires_in": TOKEN_TTL_SECONDS,
                    "scope": code_data["scope"],
                })
                return

            if grant_type == "refresh_token":
                refresh_token = form.get("refresh_token", [""])[0]
                try:
                    refresh_data = verify_signed_payload(refresh_token, "refresh")
                except Exception:
                    send_json(self, 400, {"error": "invalid_grant"})
                    return

                access_token = sign_payload({
                    "typ": "access",
                    "client_id": refresh_data["client_id"],
                    "scope": refresh_data["scope"],
                    "exp": time.time() + TOKEN_TTL_SECONDS,
                })
                send_json(self, 200, {
                    "access_token": access_token,
                    "token_type": "Bearer",
                    "expires_in": TOKEN_TTL_SECONDS,
                    "scope": refresh_data["scope"],
                })
                return

            send_json(self, 400, {"error": "unsupported_grant_type"})
            return

        if path != "/mcp":
            send_json(self, 404, {"error": "not_found"})
            return

        if not is_authorized(self.headers):
            issuer = get_issuer(self)
            self.send_response(401)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Access-Control-Allow-Origin', '*')
            self.send_header('WWW-Authenticate', f'Bearer resource="{issuer}/mcp", authorization_uri="{issuer}"')
            self.end_headers()
            self.wfile.write(json.dumps({"error": "unauthorized"}).encode())
            return

        try:
            request_data = json.loads(body.decode('utf-8'))
        except json.JSONDecodeError as e:
            send_json(self, 400, {"error": f"Invalid JSON: {e}"})
            return

        # Handle batch requests
        if isinstance(request_data, list):
            responses = []
            for req in request_data:
                resp = handle_mcp_request(req)
                if resp is not None:
                    responses.append(resp)
            response_body = responses if responses else None
        else:
            response_body = handle_mcp_request(request_data)

        if response_body is None:
            self.send_response(204)
            self.send_header('Access-Control-Allow-Origin', '*')
            self.end_headers()
        else:
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Access-Control-Allow-Origin', '*')
            self.send_header('Mcp-Session-Id', self.headers.get('Mcp-Session-Id', 'default'))
            self.end_headers()
            self.wfile.write(json.dumps(response_body, ensure_ascii=False).encode())
