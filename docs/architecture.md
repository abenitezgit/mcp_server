# Arquitectura — Docs.ai MCP Server

## Visión General

El MCP Server actúa como **puente seguro** entre agentes de IA (OpenCode, Cursor, Claude Desktop) y la API interna de Docs.ai (`/api/mcp/*`).

```
┌─────────────────┐     JSON-RPC 2.0      ┌─────────────────┐     HTTP/REST      ┌─────────────────┐
│   Agente IA     │ ─────────────────────▶ │   MCP Server    │ ─────────────────▶ │   Docs.ai API   │
│  (OpenCode)     │ ◀───────────────────── │  (puerto 5050)  │ ◀───────────────── │  (puerto 5005)  │
└─────────────────┘   Bearer token          └─────────────────┘   Bearer token     └─────────────────┘
                            MCP_INBOUND_TOKEN                         DOCS_MCP_API_TOKEN
```

## Componentes

### 1. `DocsAPI` — Cliente HTTP
- **Ubicación**: `server.py` clase `DocsAPI`
- **Responsabilidad**: Llamadas HTTP a Docs.ai API
- **Autenticación**: Header `Authorization: Bearer <DOCS_MCP_API_TOKEN>`
- **Timeout**: 30s
- **Límite respuesta**: 5 MB
- **Validación**: HTTPS obligatorio fuera de localhost

### 2. `StaticTokenVerifier` — Auth Entrante
- **Ubicación**: `server.py` clase `StaticTokenVerifier`
- **Responsabilidad**: Verificar `MCP_INBOUND_TOKEN` en modo `streamable-http`
- **Mecanismo**: `hmac.compare_digest` (timing-safe)

### 3. Tools MCP (21 total)

| Categoría | Tools | Anotación |
|-----------|-------|-----------|
| **Proyectos** | `list_projects`, `get_project_detail`, `get_project_timeline` | `READ_ONLY` |
| **Tareas** | `create_task`, `update_task`, `delete_task`, `finalize_task` | `WRITE` |
| **Notas** | `search_notes`, `list_note_hierarchy`, `get_note_detail`, `create_nota`, `update_nota`, `delete_nota` | `READ_ONLY` / `WRITE` |
| **Bibliotecas** | `create_library`, `update_library`, `delete_library` | `WRITE` |
| **Cuadernos** | `create_cuaderno`, `update_cuaderno`, `delete_cuaderno` | `WRITE` |
| **Temas** | `create_tema`, `update_tema`, `delete_tema` | `WRITE` |

## Flujo de Datos

### Request (Agente → Docs.ai)
```
1. Agente llama tool MCP (ej. create_task)
2. MCP Server valida params (UUID, enums, fechas ISO)
3. DocsAPI.request() → HTTP POST a Docs.ai /api/mcp/projects/{id}/tasks
4. Docs.ai valida token, RLS, ownership, ejecuta service
5. Respuesta JSON → MCP Server → Agente
```

### Autenticación Dual

| Salto | Token | Header | Config |
|-------|-------|--------|--------|
| Agente → MCP | `MCP_INBOUND_TOKEN` | `Authorization: Bearer` | `.env` MCP Server |
| MCP → Docs.ai | `DOCS_MCP_API_TOKEN` | `Authorization: Bearer` | `.env` MCP Server = `MCP_API_TOKEN` Docs.ai |

## Seguridad

### Principios
- **Single-tenant**: Un `MCP_USER_ID` fijo en Docs.ai (configurado en `.env`)
- **RLS en Docs.ai**: Todas las queries filtradas por `user_id` via `init_rls()`
- **Tokens ≥ 32 chars**: Validados al iniciar
- **HTTPS obligatorio**: Fuera de localhost
- **No logs sensibles**: Ni tokens, ni contenido notas, ni prompts

### Headers de Seguridad (streamable-http)
- `enable_dns_rebinding_protection: true`
- `allowed_hosts`: lista explícita (dominio público + localhost)

## Transporte

### `stdio` (Default)
- Proceso hijo lanzado por cliente MCP
- Ideal para desarrollo local, CLI tools
- Sin auth entrante (confía en el proceso padre)

### `streamable-http` (Producción)
- Servidor HTTP persistente (puerto 5050)
- Requiere `MCP_INBOUND_TOKEN`
- Session management via `mcp-session-id` header
- Compatible con `mcp-remote` (OpenCode, Cursor)

## Configuración (.env)

```bash
# Transporte
MCP_TRANSPORT=streamable-http
MCP_HOST=127.0.0.1
MCP_PORT=5050
MCP_INBOUND_TOKEN=<32+ chars aleatorios>
MCP_PUBLIC_URL=https://mcp.aiflux.cloud

# Docs.ai API
DOCS_API_BASE_URL=http://127.0.0.1:5005
DOCS_MCP_API_TOKEN=<token de Docs.ai MCP_API_TOKEN>
```

## Despliegue en VPS (Docs.ai + MCP)

### Arquitectura VPS
```
Internet (Cloudflare Tunnel)
        │
        ▼
https://mcp.aiflux.cloud/mcp  ──▶  MCP Server (localhost:5050)
        │
        ▼ (interno, HTTP)
http://localhost:5005/api/mcp/*  ──▶  Docs.ai (localhost:5005)
        │
        ▼
PostgreSQL + MinIO
```

### Docker Compose (mcp_server)
```yaml
services:
  mcp:
    build: .
    environment:
      - MCP_TRANSPORT=streamable-http
      - MCP_INBOUND_TOKEN=${MCP_INBOUND_TOKEN}
      - MCP_PUBLIC_URL=https://mcp.aiflux.cloud
      - DOCS_API_BASE_URL=http://host.docker.internal:5005
      - DOCS_MCP_API_TOKEN=${DOCS_MCP_API_TOKEN}
    ports:
      - "5050:5050"
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:5050/health"]
      interval: 30s
```

## Manejo de Errores

| Error | Origen | Acción MCP Server |
|-------|--------|-------------------|
| 401 | Docs.ai | `RuntimeError("Token rechazado")` |
| 404 | Docs.ai | `RuntimeError("No encontrado")` |
| 503 | Docs.ai | `RuntimeError("API no configurada")` |
| Timeout/Red | urllib | `RuntimeError("No se pudo conectar")` |
| Validación params | Local | `ValueError` descriptivo |

## Extensibilidad

### Añadir Nueva Tool
1. Definir función `async` con validaciones
2. Decorar con `@mcp.tool(annotations=READ_ONLY|WRITE)`
3. Delegar a `docs_api.request("/api/mcp/nueva-ruta", ...)`
4. Test: `python -c "from server import mcp; import asyncio; asyncio.run(mcp.call_tool('nueva_tool', {...}))"`

### Añadir Nuevo Endpoint en Docs.ai
1. Service en `app/services/nuevo_service.py`
2. Endpoint en `app/routers/mcp_api.py`
3. Tool en `mcp_server/server.py`

## Monitoreo

```bash
# Health check
curl http://localhost:5050/health
# {"status": "ok", "transport": "streamable-http"}

# Logs
docker logs mcp_server -f

# Métricas básicas
# - Requests totales (via logs uvicorn)
# - Errores 5xx (via logs)
# - Latencia (via logs access)
```

## Referencias

- **MCP Spec**: https://modelcontextprotocol.io/specification
- **MCP Python SDK**: https://github.com/modelcontextprotocol/python-sdk
- **Docs.ai API**: `/api/mcp/*` en repo `aiflux-docs`
- **Deploy VPS**: `/root/proyectos/mcp_server` en `vps_1`