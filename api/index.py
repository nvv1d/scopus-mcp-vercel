"""
Scopus MCP Server for Vercel
Provides access to Scopus API via Model Context Protocol (MCP)
"""

import json
import os
import urllib.request
import urllib.parse
from http.server import BaseHTTPRequestHandler
from typing import Dict, Any, List, Optional

# Environment variable for Scopus API Key
SCOPUS_API_KEY = os.environ.get("SCOPUS_API_KEY", "")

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
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()
    
    def do_GET(self):
        """Handle GET requests - return server info"""
        response = {
            "name": "Scopus MCP Server",
            "version": "1.0.0",
            "description": "MCP server for Scopus academic database API",
            "protocol": "mcp",
            "tools": [tool["name"] for tool in TOOLS]
        }
        
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(json.dumps(response).encode())
    
    def do_POST(self):
        """Handle POST requests - MCP JSON-RPC."""
        content_length = int(self.headers.get('Content-Length', 0))
        body = self.rfile.read(content_length)
        
        try:
            request_data = json.loads(body.decode('utf-8'))
        except json.JSONDecodeError as e:
            self.send_response(400)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Access-Control-Allow-Origin', '*')
            self.end_headers()
            error_response = {"error": f"Invalid JSON: {e}"}
            self.wfile.write(json.dumps(error_response).encode())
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
