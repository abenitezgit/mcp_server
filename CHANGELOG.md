# 📋 CHANGELOG — Docs.ai MCP Server

Todas las modificaciones notables del servidor MCP de Docs.ai.

Formato basado en [Keep a Changelog](https://keepachangelog.com/es-ES/1.0.0/).

---

## [1.1.0] - 2026-12-10

### Added
- **Tools para Gestión de Proyectos y Tareas (7 nuevas)**:
  - `list_projects` — Lista proyectos con métricas derivadas (progreso, estado, prioridad, fecha límite)
  - `get_project_detail` — Detalle completo: proyecto, tareas+notas, enlaces, tecnologías, time entries
  - `get_project_timeline` — Timeline crudo (tareas con campos fecha inicio/fin_plan/fin_real)
  - `create_task` — Crear tarea en proyecto (validación prioridad, fechas, posición automática)
  - `update_task` — Actualizar tarea (título, estado, prioridad, fechas, posición, re-numeración automática)
  - `delete_task` — Eliminar tarea y sus notas en cascada
  - `finalize_task` — Marcar tarea completada (estado=done, fin_real=hoy, updated_at sellado)

### Documentation
- `README.md` — Documentación completa de uso, configuración, herramientas
- `AGENTS.md` — Instrucciones para agentes/desarrolladores
- `docs/architecture.md` — Documentación técnica de arquitectura, seguridad, despliegue

### Fixed
- Validación de parámetros en tools write (UUID, enums, fechas ISO, límites)
- Manejo de errores HTTP de Docs.ai API (401, 404, 503, timeout)
- Configuración de seguridad streamable-http (DNS rebinding protection, allowed_hosts)

---

## [1.0.0] - 2026-11-13

### Added
- Servidor MCP base para Docs.ai
- **Tools READ_ONLY (3)**:
  - `search_notes` — Búsqueda semántica de notas
  - `list_note_hierarchy` — Jerarquía completa (bibliotecas → cuadernos → temas/notas + proyectos → tareas/notas)
  - `get_note_detail` — Contenido completo de nota con ruta
- **Tools WRITE (11)**:
  - CRUD Bibliotecas: `create_library`, `update_library`, `delete_library`
  - CRUD Cuadernos/Proyectos: `create_cuaderno`, `update_cuaderno`, `delete_cuaderno`
  - CRUD Temas: `create_tema`, `update_tema`, `delete_tema`
  - CRUD Notas: `create_nota`, `update_nota`, `delete_nota`
- Transporte dual: `stdio` (local) y `streamable-http` (remoto)
- Autenticación Bearer token (single-tenant)
- Health check endpoint (`/health`)
- Docker + Docker Compose para despliegue

### Security
- Validación HTTPS obligatorio fuera de localhost
- Tokens ≥ 32 chars ASCII
- hmac.compare_digest para verificación timing-safe
- No logging de contenido sensible

---

## Referencias

- **Repositorio Docs.ai**: https://github.com/abenitezgit/aiflux-docs
- **MCP Spec**: https://modelcontextprotocol.io
- **Despliegue VPS**: `/root/proyectos/mcp_server` en vps_1