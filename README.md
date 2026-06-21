# Scopus MCP Server (Vercel Deployment)

Model Context Protocol (MCP) server providing access to Scopus API for academic research queries.

## Features

This MCP server provides 4 tools for accessing Scopus data:

1. **search_scopus**: Search for academic publications
   - Supports advanced field queries (TITLE, AUTHOR-NAME, PUBYEAR, etc.)
   - Returns title, authors, journal, citations, DOI
   - Configurable result count and sorting

2. **get_abstract**: Retrieve detailed abstract and metadata
   - Access by Scopus ID or DOI
   - Full abstract text and comprehensive metadata

3. **get_author_info**: Get author profile information
   - h-index, document count, citation metrics
   - Current affiliation

4. **search_authors**: Search for authors by name
   - Returns Scopus Author IDs
   - Basic profile information

## Deployment

### Prerequisites

1. Scopus API Key from [Elsevier Developer Portal](https://dev.elsevier.com/)
2. Vercel account

### Deploy to Vercel

1. Clone this repository:
   ```bash
   git clone https://github.com/ai4dl/scopus-mcp-vercel.git
   cd scopus-mcp-vercel
   ```

2. Deploy to Vercel:
   ```bash
   vercel
   ```

3. Set environment variables in Vercel dashboard:
   - `SCOPUS_API_KEY`: Your Scopus API key
   - `OAUTH_CLIENT_ID`: Your Claude connector OAuth client ID
   - `OAUTH_CLIENT_SECRET`: Your Claude connector OAuth client secret
   - `OAUTH_STATE_SECRET`: A long random secret for signing OAuth codes and tokens

### Environment Variables

- **SCOPUS_API_KEY** (required): Your Scopus API key from Elsevier Developer Portal
- **OAUTH_CLIENT_ID** (required for static Claude advanced-settings credentials): OAuth client ID for Claude custom connectors.
- **OAUTH_CLIENT_SECRET** (required for static Claude advanced-settings credentials): OAuth client secret for Claude custom connectors. Store this only as a private deployment secret; do not commit real values to this repository.
- **OAUTH_STATE_SECRET** (recommended): Long random secret for stateless OAuth code and token signing. Defaults to `OAUTH_CLIENT_SECRET` when omitted.

## Usage

### With Claude Web Custom Connector

Configure in Claude Web:
- Navigate to **Customize > Connectors**.
- Click **+** and choose **Add custom connector**.
- **Remote MCP server URL**: `https://your-deployment.vercel.app/mcp`
- Open **Advanced settings** and enter the OAuth client ID and client secret that you configured as private Vercel environment variables.
- Click **Add**, then **Connect** and approve the Scopus MCP authorization page.

The server exposes OAuth discovery at `/.well-known/oauth-authorization-server` and `/.well-known/oauth-protected-resource`, plus `/oauth/authorize`, `/oauth/token`, and `/oauth/register` for Claude's remote MCP OAuth flow. MCP requests to `/mcp` require a Bearer token issued by this OAuth flow.

### With OpenAI Agent Builder

Configure in OpenAI Agent Builder:
- **URL**: `https://your-deployment.vercel.app/mcp`
- **Label**: `Scopus`
- **Description**: `Search academic publications and authors via Scopus API`
- **Authentication**: OAuth Bearer token

### Direct API Testing

```bash
# List available tools
curl -X POST https://your-deployment.vercel.app/mcp \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer YOUR_OAUTH_ACCESS_TOKEN" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'

# Search for publications
curl -X POST https://your-deployment.vercel.app/mcp \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer YOUR_OAUTH_ACCESS_TOKEN" \
  -d '{
    "jsonrpc":"2.0",
    "id":2,
    "method":"tools/call",
    "params":{
      "name":"search_scopus",
      "arguments":{
        "query":"TITLE(machine learning) AND PUBYEAR > 2020",
        "count":5
      }
    }
  }'

# Search for authors
curl -X POST https://your-deployment.vercel.app/mcp \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer YOUR_OAUTH_ACCESS_TOKEN" \
  -d '{
    "jsonrpc":"2.0",
    "id":3,
    "method":"tools/call",
    "params":{
      "name":"search_authors",
      "arguments":{
        "author_name":"Einstein",
        "count":3
      }
    }
  }'
```

## Scopus Query Syntax

### Field Codes

- `TITLE()`: Search in title
- `AUTHOR-NAME()`: Search author name
- `AFFIL()`: Search affiliation
- `PUBYEAR`: Publication year
- `DOCTYPE()`: Document type (ar=article, re=review, cp=conference paper)
- `SUBJAREA()`: Subject area

### Examples

```
TITLE(deep learning) AND PUBYEAR > 2020
AUTHOR-NAME(Smith) AND AFFIL(MIT)
TITLE-ABS-KEY(cancer treatment) AND DOCTYPE(ar)
```

## API Limits

- Scopus API has rate limits based on your subscription tier
- Default search limit: 25 results per request
- Institutional access may be required for full-text access

## License

MIT

## Related Projects

- [OpenAlex MCP Server](https://github.com/ai4dl/openalex-mcp-vercel)
- [Model Context Protocol](https://modelcontextprotocol.io/)
