# Instrucciones para Agentes — Docs.ai MCP Server

## Contexto

Este servidor MCP expone la API de Docs.ai a agentes de IA. **Regla de oro**: Capa adaptadora delgada. No duplicar lógica de negocio; delegar a Docs.ai API (`/api/mcp/*`).

## Stack Tecnológico

- **Python 3.11+**
- **MCP SDK** (`mcp` package)
- **Starlette** (HTTP transport)
- **urllib** (HTTP client a Docs.ai - sin dependencias externas pesadas)
- **Docker** para despliegue

## Estructura del Código

```
server.py          # Punto de entrada único, 21 tools registradas
├── DocsAPI        # Cliente HTTP a Docs.ai API
├── StaticTokenVerifier  # Auth para streamable-http
├── Tools READ_ONLY (7): search, hierarchy, detail, list_projects, get_project_detail, get_project_timeline
├── Tools WRITE (14): CRUD library, cuaderno, tema, nota, task, finalize_task
```

## Reglas de Desarrollo

### 1. Capa Adaptadora Delgada
- **NO** implementar lógica de negocio aquí
- **SÍ** validar entrada (UUID, enums, formatos)
- **SÍ** delegar a `docs_api.request()` → Docs.ai `/api/mcp/*`
- **SÍ** manejar errores HTTP y convertirlos a `ValueError`/`RuntimeError`

### 2. Validaciones Estándar
```python
# UUID
uuid.UUID(value)  # Lanza ValueError si inválido

# Enums
if value not in ("todo", "doing", "done", "blocked"):
    raise ValueError("estado inválido")

# Fechas ISO
date.fromisoformat(value)  # Lanza ValueError si inválido

# Límites
if not 1 <= limit <= 50:
    raise ValueError("limit 1-50")
```

### 3. Patrones de Tools

**READ_ONLY** (búsqueda, listado, detalle):
```python
@mcp.tool(annotations=READ_ONLY)
async def tool_name(param: type) -> dict:
    return await asyncio.to_thread(docs_api.request, "/path", method="GET")
```

**WRITE** (creación, actualización, borrado):
```python
@mcp.tool(annotations=WRITE)
async def tool_name(param: type) -> dict:
    payload = {k: v for k, v in {...}.items() if v is not None}
    return await asyncio.to_thread(
        docs_api.request, "/path", method="POST/PATCH/DELETE", payload=payload
    )
```

### 4. Seguridad
- **NUNCA** loguear tokens, contenido de notas, prompts
- **SIEMPRE** validar UUIDs antes de enviar
- **SIEMPRE** usar `asyncio.to_thread` para llamadas bloqueantes (`urllib`)
- Token `DOCS_MCP_API_TOKEN` ≥ 32 chars ASCII
- Token `MCP_INBOUND_TOKEN` ≥ 32 chars (solo streamable-http)

### 5. Manejo de Errores
```python
try:
    return await asyncio.to_thread(docs_api.request, ...)
except urllib.error.HTTPError as exc:
    if exc.code == 401: raise RuntimeError("Token rechazado")
    if exc.code == 404: raise RuntimeError("No encontrado")
    if exc.code == 503: raise RuntimeError("API no configurada")
    raise RuntimeError(f"HTTP {exc.code}")
```

## Convenciones

- **Nombres tools**: snake_case (`list_projects`, `create_task`)
- **Parámetros**: snake_case, tipos anotados
- **Descripciones**: Imperativo, en español, claras
- **Anotaciones**: `READ_ONLY` / `WRITE` según mutación
- **Retorno**: `dict[str, Any]` (JSON serializable)

## Variables de Entorno Requeridas

| Variable | Descripción | Requerida |
|----------|-------------|-----------|
| `MCP_TRANSPORT` | `stdio` \| `streamable-http` | Sí (default: stdio) |
| `MCP_INBOUND_TOKEN` | Token para clientes (streamable-http) | Si streamable-http |
| `MCP_PUBLIC_URL` | URL pública para auth | Si streamable-http |
| `DOCS_API_BASE_URL` | URL base Docs.ai API | Sí |
| `DOCS_MCP_API_TOKEN` | Token para Docs.ai API | Sí |

## Testing

```bash
# Health check
curl http://localhost:5050/health

# Listar tools (requiere init MCP handshake)
python -c "
from server import mcp
import asyncio
asyncio.run(mcp.list_tools())
"

# Test tool directo
python -c "
from server import mcp
import asyncio
asyncio.run(mcp.call_tool('list_projects', {'limit': 5}))
"
```

## Despliegue

```bash
# Build
docker compose up -d --build

# Verificar
curl http://localhost:5050/health
docker logs mcp_server
```

## Referencias

- **Docs.ai API**: `/api/mcp/*` endpoints en `aiflux-docs`
- **MCP Spec**: https://modelcontextprotocol.io
- **MCP Python SDK**: https://github.com/modelcontextprotocol/python-sdk