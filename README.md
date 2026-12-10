# Docs.ai MCP Server

Servidor MCP (Model Context Protocol) que expone la funcionalidad de gestión de proyectos, tareas y notas de **Docs.ai** a agentes de IA (OpenCode, Cursor, Claude, etc.).

## 🚀 Características

- **Proyectos**: Listar, ver detalle, timeline
- **Tareas**: CRUD completo (crear, actualizar, finalizar, eliminar)
- **Notas**: Búsqueda semántica, jerarquía, detalle, CRUD
- **Bibliotecas/Cuadernos/Temas**: CRUD completo
- **Autenticación**: Bearer token (single-tenant)
- **Transporte**: Streamable HTTP (para clientes remotos) / stdio (local)

## 📋 Tools Disponibles (21 total)

### Proyectos y Tareas (7)
| Tool | Descripción |
|------|-------------|
| `list_projects` | Lista proyectos con métricas (progreso, estado, prioridad) |
| `get_project_detail` | Detalle completo: tareas+notas, enlaces, tecnologías, time entries |
| `get_project_timeline` | Timeline crudo (tareas con fechas inicio/fin) |
| `create_task` | Crear tarea en proyecto |
| `update_task` | Actualizar tarea (estado, prioridad, fechas, posición) |
| `delete_task` | Eliminar tarea y sus notas (cascada) |
| `finalize_task` | Marcar tarea como finalizada (done + fin_real=hoy) |

### Notas y Jerarquía (7)
| Tool | Descripción |
|------|-------------|
| `search_notes` | Búsqueda semántica de notas |
| `list_note_hierarchy` | Jerarquía completa: bibliotecas → cuadernos → temas/notas + proyectos → tareas/notas |
| `get_note_detail` | Contenido completo de una nota |
| `create_nota` | Crear nota en tema XOR tarea |
| `update_nota` | Actualizar nota (título, contenido, tags) |
| `delete_nota` | Eliminar nota y adjuntos |

### Bibliotecas/Cuadernos/Temas (7)
| Tool | Descripción |
|------|-------------|
| `create_library` / `update_library` / `delete_library` | CRUD bibliotecas |
| `create_cuaderno` / `update_cuaderno` / `delete_cuaderno` | CRUD cuadernos/proyectos |
| `create_tema` / `update_tema` / `delete_tema` | CRUD temas |

## ⚙️ Configuración

Variables de entorno (`.env`):

```bash
# Transporte MCP
MCP_TRANSPORT=streamable-http  # o "stdio"
MCP_HOST=127.0.0.1
MCP_PORT=5050
MCP_INBOUND_TOKEN=<token-seguro-32-chars-min>  # Requerido para streamable-http
MCP_PUBLIC_URL=https://mcp.aiflux.cloud

# Conexión a Docs.ai API
DOCS_API_BASE_URL=http://127.0.0.1:5005
DOCS_MCP_API_TOKEN=<token-docs-ai-32-chars-min>
```

## 🐳 Despliegue con Docker

```bash
# Build y start
docker compose up -d --build

# Logs
docker compose logs -f

# Health check
curl http://localhost:5050/health
```

## 🔧 Desarrollo Local

```bash
# Instalar dependencias
pip install -r requirements.txt

# Modo stdio (para testing local)
MCP_TRANSPORT=stdio python server.py

# Modo HTTP
MCP_TRANSPORT=streamable-http python server.py
```

## 🔐 Autenticación

- **MCP Server → Docs.ai**: Bearer token `DOCS_MCP_API_TOKEN` (configurado en Docs.ai como `MCP_API_TOKEN`)
- **Cliente → MCP Server**: Bearer token `MCP_INBOUND_TOKEN` (solo en modo `streamable-http`)
- **Single-tenant**: Un único usuario Docs.ai (`MCP_USER_ID` en Docs.ai)

## 📡 Endpoints MCP

| Endpoint | Método | Descripción |
|----------|--------|-------------|
| `/health` | GET | Health check público |
| `/mcp` | POST | JSON-RPC 2.0 (streamable-http) |

## 🔗 Integración con OpenCode

En `~/.config/opencode/mcp.json`:

```json
{
  "mcpServers": {
    "docsai": {
      "command": "npx",
      "args": ["mcp-remote", "https://mcp.aiflux.cloud/mcp", "--header", "Authorization: Bearer <TU_MCP_INBOUND_TOKEN>"]
    }
  }
}
```

O si corres localmente en stdio:

```json
{
  "mcpServers": {
    "docsai": {
      "command": "python",
      "args": ["/path/to/mcp_server/server.py"],
      "env": {
        "MCP_TRANSPORT": "stdio",
        "DOCS_API_BASE_URL": "http://localhost:5005",
        "DOCS_MCP_API_TOKEN": "<token>"
      }
    }
  }
}
```

## 🏗️ Arquitectura

```
Agente (OpenCode/Cursor)
        │
        ▼ (JSON-RPC 2.0 + Bearer token)
MCP Server (puerto 5050)
        │
        ▼ (HTTP + Bearer token)
Docs.ai API (/api/mcp/*)
        │
        ▼ (SQLModel + AsyncSession + RLS)
PostgreSQL
```

## 📁 Estructura del Proyecto

```
mcp_server/
├── server.py           # Servidor MCP principal (21 tools)
├── Dockerfile          # Imagen Docker
├── docker-compose.yml  # Orquestación
├── requirements.txt    # Dependencias Python
├── .env                # Variables de entorno (no versionar)
├── .gitignore
└── docs/
    └── architecture.md # Documentación técnica
```

## 📝 Licencia

Privado - Docs.ai ecosystem