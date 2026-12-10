"""Read-only MCP server that delegates data access to Docs.ai's API.

Transport is selected with MCP_TRANSPORT:

* ``stdio`` (default) — local process launched by an MCP client.
* ``streamable-http`` — long-running HTTP service for remote clients. Requires
  ``MCP_INBOUND_TOKEN``: every request must carry ``Authorization: Bearer``
  or it is rejected with 401 before any tool can run.
"""

from __future__ import annotations

import asyncio
import hmac
import json
import logging
import os
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Any
from urllib.parse import urlsplit

from mcp.server import MCPServer
from mcp.server.auth.provider import AccessToken
from mcp.server.auth.settings import AuthSettings
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import AnyHttpUrl
from starlette.requests import Request
from starlette.responses import JSONResponse

logger = logging.getLogger("docsai_mcp")
MAX_RESPONSE_BYTES = 5 * 1024 * 1024

TRANSPORT = os.environ.get("MCP_TRANSPORT", "stdio").strip().lower()
INBOUND_TOKEN = os.environ.get("MCP_INBOUND_TOKEN", "").strip()
PUBLIC_URL = os.environ.get("MCP_PUBLIC_URL", "https://mcp.aiflux.cloud").strip()
MCP_HOST = os.environ.get("MCP_HOST", "127.0.0.1").strip()
MCP_PORT = int(os.environ.get("MCP_PORT", "5050"))


class DocsAPI:
    def __init__(self) -> None:
        self.base_url = os.environ.get(
            "DOCS_API_BASE_URL", "http://127.0.0.1:5005"
        ).rstrip("/")
        self.token = os.environ.get("DOCS_MCP_API_TOKEN", "").strip()

        parsed_url = urlsplit(self.base_url)
        local_hosts = {"localhost", "127.0.0.1", "::1"}
        if parsed_url.scheme != "https" and not (
            parsed_url.scheme == "http" and parsed_url.hostname in local_hosts
        ):
            raise RuntimeError("DOCS_API_BASE_URL debe usar HTTPS fuera de localhost")
        if parsed_url.username or parsed_url.password or not parsed_url.hostname:
            raise RuntimeError("DOCS_API_BASE_URL no es válida")
        if not self.token.isascii() or len(self.token) < 32:
            raise RuntimeError("DOCS_MCP_API_TOKEN debe tener al menos 32 caracteres ASCII")

    def request(self, path: str, *, method: str = "GET", payload: dict | None = None) -> Any:
        body = json.dumps(payload).encode("utf-8") if payload is not None else None
        request = urllib.request.Request(
            f"{self.base_url}{path}",
            data=body,
            method=method,
            headers={
                "Accept": "application/json",
                "Authorization": f"Bearer {self.token}",
                "Content-Type": "application/json",
            },
        )

        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                raw = response.read(MAX_RESPONSE_BYTES + 1)
                if len(raw) > MAX_RESPONSE_BYTES:
                    raise RuntimeError("La respuesta de Docs.ai excede el límite permitido")
                return json.loads(raw.decode("utf-8"))
        except urllib.error.HTTPError as exc:
            status_code = exc.code
            logger.warning("Docs.ai API returned HTTP %s", status_code)
            if status_code == 401:
                raise RuntimeError("Docs.ai rechazó el token MCP") from None
            if status_code == 404:
                raise RuntimeError("Docs.ai no encontró la nota solicitada") from None
            if status_code == 503:
                raise RuntimeError("La API MCP de Docs.ai no está configurada") from None
            raise RuntimeError(f"Docs.ai respondió con HTTP {status_code}") from None
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            logger.warning("Docs.ai API request failed (%s)", type(exc).__name__)
            raise RuntimeError("No se pudo conectar con Docs.ai") from None


docs_api = DocsAPI()


class StaticTokenVerifier:
    """TokenVerifier that accepts exactly one pre-shared bearer token."""

    def __init__(self, expected: str) -> None:
        self._expected = expected

    async def verify_token(self, token: str) -> AccessToken | None:
        if not token or not hmac.compare_digest(
            token.encode("utf-8"), self._expected.encode("utf-8")
        ):
            return None
        return AccessToken(token=token, client_id="opencode", scopes=[])


auth_kwargs: dict[str, Any] = {}
if TRANSPORT == "streamable-http":
    if len(INBOUND_TOKEN) < 32:
        raise RuntimeError(
            "MCP_INBOUND_TOKEN debe tener al menos 32 caracteres cuando MCP_TRANSPORT=streamable-http"
        )
    auth_kwargs = {
        "auth": AuthSettings(
            issuer_url=AnyHttpUrl(PUBLIC_URL),
            resource_server_url=AnyHttpUrl(PUBLIC_URL),
        ),
        "token_verifier": StaticTokenVerifier(INBOUND_TOKEN),
    }

mcp = MCPServer("Docs.ai", **auth_kwargs)
READ_ONLY = ToolAnnotations(
    read_only_hint=True,
    destructive_hint=False,
    idempotent_hint=True,
    open_world_hint=False,
)
WRITE = ToolAnnotations(
    read_only_hint=False,
    destructive_hint=True,
    idempotent_hint=False,
    open_world_hint=False,
)


@mcp.custom_route("/health", methods=["GET"])
async def health(request: Request) -> JSONResponse:
    """Liveness probe; intentionally public (no note data)."""
    return JSONResponse({"status": "ok", "transport": TRANSPORT})


@mcp.tool(annotations=READ_ONLY)
async def search_notes(
    query: str,
    limit: int = 5,
    library_uuid: str | None = None,
    cuaderno_uuid: str | None = None,
    tema_uuid: str | None = None,
) -> dict[str, Any]:
    """Busca notas propias por significado y devuelve resúmenes con su ruta."""
    query = query.strip()
    if len(query) < 2:
        raise ValueError("La consulta debe tener al menos dos caracteres")
    if not 1 <= limit <= 20:
        raise ValueError("limit debe estar entre 1 y 20")

    filters = {
        "library_uuid": library_uuid,
        "cuaderno_uuid": cuaderno_uuid,
        "tema_uuid": tema_uuid,
    }
    for value in filters.values():
        if value is not None:
            uuid.UUID(value)

    payload = {"query": query, "limit": limit, **filters}
    return await asyncio.to_thread(
        docs_api.request,
        "/api/mcp/search",
        method="POST",
        payload=payload,
    )


@mcp.tool(annotations=READ_ONLY)
async def list_note_hierarchy() -> dict[str, Any]:
    """Lista las bibliotecas, cuadernos, temas y títulos de notas disponibles."""
    return await asyncio.to_thread(docs_api.request, "/api/mcp/hierarchy")


@mcp.tool(annotations=READ_ONLY)
async def get_note_detail(note_id: str, max_chars: int = 30000) -> dict[str, Any]:
    """Recupera el texto de una nota propia cuando su resumen no basta."""
    note_uuid = uuid.UUID(note_id)
    if not 1000 <= max_chars <= 100000:
        raise ValueError("max_chars debe estar entre 1000 y 100000")
    query = urllib.parse.urlencode({"max_chars": max_chars})
    return await asyncio.to_thread(
        docs_api.request,
        f"/api/mcp/notes/{note_uuid}?{query}",
    )


@mcp.tool(annotations=WRITE)
async def create_library(name: str, icon: str = "folder", color: str = "#3b82f6") -> dict[str, Any]:
    """Crea una nueva biblioteca (categoría)."""
    name = name.strip()
    if not name:
        raise ValueError("El nombre no puede estar vacío")
    if len(name) > 100:
        raise ValueError("Nombre demasiado largo (máx 100 caracteres)")
    if not color.startswith("#") or len(color) != 7:
        raise ValueError("Color debe ser hexadecimal #RRGGBB")

    payload = {"name": name, "icon": icon, "color": color}
    return await asyncio.to_thread(
        docs_api.request,
        "/api/mcp/create_library",
        method="POST",
        payload=payload,
    )


@mcp.tool(annotations=WRITE)
async def create_cuaderno(
    name: str,
    library_uuid: str,
    type: str = "cuaderno",
    description: str | None = None,
    priority: str = "media",
) -> dict[str, Any]:
    """Crea un nuevo cuaderno o proyecto dentro de una biblioteca."""
    name = name.strip()
    if not name:
        raise ValueError("El nombre no puede estar vacío")
    if len(name) > 200:
        raise ValueError("Nombre demasiado largo (máx 200 caracteres)")
    uuid.UUID(library_uuid)  # validar
    if type not in ("cuaderno", "proyecto"):
        raise ValueError("type debe ser 'cuaderno' o 'proyecto'")
    if priority not in ("baja", "media", "alta"):
        raise ValueError("priority debe ser 'baja', 'media' o 'alta'")

    payload = {
        "name": name,
        "library_uuid": library_uuid,
        "type": type,
        "description": description,
        "priority": priority,
    }
    return await asyncio.to_thread(
        docs_api.request,
        "/api/mcp/create_cuaderno",
        method="POST",
        payload=payload,
    )


@mcp.tool(annotations=WRITE)
async def create_tema(name: str, cuaderno_uuid: str) -> dict[str, Any]:
    """Crea un nuevo tema dentro de un cuaderno (solo tipo cuaderno)."""
    name = name.strip()
    if not name:
        raise ValueError("El nombre no puede estar vacío")
    if len(name) > 100:
        raise ValueError("Nombre demasiado largo (máx 100 caracteres)")
    uuid.UUID(cuaderno_uuid)  # validar

    payload = {"name": name, "cuaderno_uuid": cuaderno_uuid}
    return await asyncio.to_thread(
        docs_api.request,
        "/api/mcp/create_tema",
        method="POST",
        payload=payload,
    )


@mcp.tool(annotations=WRITE)
async def create_nota(
    title: str = "Sin título",
    content: str | None = None,
    tema_uuid: str | None = None,
    tarea_uuid: str | None = None,
) -> dict[str, Any]:
    """Crea una nueva nota en un tema XOR tarea. Contenido en texto plano."""
    title = title.strip()
    if not title:
        raise ValueError("El título no puede estar vacío")
    if len(title) > 500:
        raise ValueError("Título demasiado largo (máx 500 caracteres)")
    if (tema_uuid is None) == (tarea_uuid is None):
        raise ValueError("Indica tema_uuid o tarea_uuid (exactamente uno)")
    if tema_uuid:
        uuid.UUID(tema_uuid)
    if tarea_uuid:
        uuid.UUID(tarea_uuid)

    payload = {
        "title": title,
        "content": content,
        "tema_uuid": tema_uuid,
        "tarea_uuid": tarea_uuid,
    }
    return await asyncio.to_thread(
        docs_api.request,
        "/api/mcp/create_nota",
        method="POST",
        payload=payload,
    )


@mcp.tool(annotations=WRITE)
async def update_library(
    library_uuid: str,
    name: str | None = None,
    icon: str | None = None,
    color: str | None = None,
) -> dict[str, Any]:
    """Actualiza una biblioteca (categoría)."""
    uuid.UUID(library_uuid)  # validar
    if name is not None:
        name = name.strip()
        if not name:
            raise ValueError("El nombre no puede estar vacío")
        if len(name) > 100:
            raise ValueError("Nombre demasiado largo (máx 100 caracteres)")
    if color is not None and (not color.startswith("#") or len(color) != 7):
        raise ValueError("Color debe ser hexadecimal #RRGGBB")

    payload = {k: v for k, v in {"name": name, "icon": icon, "color": color}.items() if v is not None}
    return await asyncio.to_thread(
        docs_api.request,
        f"/api/mcp/update_library/{library_uuid}",
        method="PATCH",
        payload=payload,
    )


@mcp.tool(annotations=WRITE)
async def delete_library(library_uuid: str) -> dict[str, Any]:
    """Elimina una biblioteca (categoría) y todo su contenido (cascada)."""
    uuid.UUID(library_uuid)  # validar
    return await asyncio.to_thread(
        docs_api.request,
        f"/api/mcp/delete_library/{library_uuid}",
        method="DELETE",
        payload=None,
    )


@mcp.tool(annotations=WRITE)
async def update_cuaderno(
    cuaderno_uuid: str,
    name: str | None = None,
    description: str | None = None,
    estado: str | None = None,
    priority: str | None = None,
) -> dict[str, Any]:
    """Actualiza un cuaderno o proyecto."""
    uuid.UUID(cuaderno_uuid)  # validar
    if name is not None:
        name = name.strip()
        if not name:
            raise ValueError("El nombre no puede estar vacío")
        if len(name) > 200:
            raise ValueError("Nombre demasiado largo (máx 200 caracteres)")
    if estado is not None and estado not in ("activo", "pausado", "terminado", "archivado"):
        raise ValueError("estado debe ser 'activo', 'pausado', 'terminado' o 'archivado'")
    if priority is not None and priority not in ("baja", "media", "alta"):
        raise ValueError("priority debe ser 'baja', 'media' o 'alta'")

    payload = {k: v for k, v in {"name": name, "description": description, "estado": estado, "priority": priority}.items() if v is not None}
    return await asyncio.to_thread(
        docs_api.request,
        f"/api/mcp/update_cuaderno/{cuaderno_uuid}",
        method="PATCH",
        payload=payload,
    )


@mcp.tool(annotations=WRITE)
async def delete_cuaderno(cuaderno_uuid: str) -> dict[str, Any]:
    """Elimina un cuaderno/proyecto y todo su contenido (cascada)."""
    uuid.UUID(cuaderno_uuid)  # validar
    return await asyncio.to_thread(
        docs_api.request,
        f"/api/mcp/delete_cuaderno/{cuaderno_uuid}",
        method="DELETE",
        payload=None,
    )


@mcp.tool(annotations=WRITE)
async def update_tema(tema_uuid: str, name: str | None = None) -> dict[str, Any]:
    """Actualiza un tema."""
    uuid.UUID(tema_uuid)  # validar
    if name is not None:
        name = name.strip()
        if not name:
            raise ValueError("El nombre no puede estar vacío")
        if len(name) > 100:
            raise ValueError("Nombre demasiado largo (máx 100 caracteres)")

    payload = {"name": name} if name is not None else {}
    return await asyncio.to_thread(
        docs_api.request,
        f"/api/mcp/update_tema/{tema_uuid}",
        method="PATCH",
        payload=payload,
    )


@mcp.tool(annotations=WRITE)
async def delete_tema(tema_uuid: str) -> dict[str, Any]:
    """Elimina un tema y sus notas (cascada)."""
    uuid.UUID(tema_uuid)  # validar
    return await asyncio.to_thread(
        docs_api.request,
        f"/api/mcp/delete_tema/{tema_uuid}",
        method="DELETE",
        payload=None,
    )


@mcp.tool(annotations=WRITE)
async def update_nota(
    note_id: str,
    title: str | None = None,
    content: str | None = None,
    tags: list[str] | None = None,
) -> dict[str, Any]:
    """Actualiza una nota (título, contenido, tags). Contenido en texto plano."""
    uuid.UUID(note_id)  # validar
    if title is not None:
        title = title.strip()
        if not title:
            raise ValueError("El título no puede estar vacío")
        if len(title) > 500:
            raise ValueError("Título demasiado largo (máx 500 caracteres)")
    if tags is not None:
        if len(tags) > 50:
            raise ValueError("Demasiados tags (máx 50)")
        for t in tags:
            if len(t) > 50:
                raise ValueError("Tag demasiado largo (máx 50 caracteres)")

    payload = {k: v for k, v in {"title": title, "content": content, "tags": tags}.items() if v is not None}
    return await asyncio.to_thread(
        docs_api.request,
        f"/api/mcp/update_nota/{note_id}",
        method="PATCH",
        payload=payload,
    )


@mcp.tool(annotations=WRITE)
async def delete_nota(note_id: str) -> dict[str, Any]:
    """Elimina una nota y sus adjuntos/imágenes inline."""
    uuid.UUID(note_id)  # validar
    return await asyncio.to_thread(
        docs_api.request,
        f"/api/mcp/delete_nota/{note_id}",
        method="DELETE",
        payload=None,
    )


# --- Project/Task tools ---

@mcp.tool(annotations=READ_ONLY)
async def list_projects(limit: int = 50) -> dict[str, Any]:
    """Lista proyectos del usuario con métricas (progreso, estado, prioridad)."""
    if not 1 <= limit <= 50:
        raise ValueError("limit debe estar entre 1 y 50")
    return await asyncio.to_thread(
        docs_api.request,
        f"/api/mcp/projects?limit={limit}",
    )


@mcp.tool(annotations=READ_ONLY)
async def get_project_detail(project_id: str) -> dict[str, Any]:
    """Devuelve el detalle completo de un proyecto: tareas con notas, enlaces, tecnologías, time entries."""
    uuid.UUID(project_id)  # validar
    return await asyncio.to_thread(
        docs_api.request,
        f"/api/mcp/projects/{project_id}",
    )


@mcp.tool(annotations=READ_ONLY)
async def get_project_timeline(project_id: str) -> list[dict[str, Any]]:
    """Devuelve tareas con campos de fecha para timeline crudo (el cliente decide cómo renderizar)."""
    uuid.UUID(project_id)  # validar
    return await asyncio.to_thread(
        docs_api.request,
        f"/api/mcp/projects/{project_id}/timeline",
    )


@mcp.tool(annotations=WRITE)
async def create_task(
    project_id: str,
    titulo: str,
    prioridad: str = "media",
    inicio: str | None = None,
    fin_plan: str | None = None,
) -> dict[str, Any]:
    """Crea una nueva tarea en un proyecto."""
    uuid.UUID(project_id)  # validar
    titulo = titulo.strip()
    if not titulo:
        raise ValueError("El título no puede estar vacío")
    if len(titulo) > 500:
        raise ValueError("Título demasiado largo (máx 500 caracteres)")
    if prioridad not in ("baja", "media", "alta"):
        raise ValueError("priority debe ser 'baja', 'media' o 'alta'")
    if inicio is not None:
        # Validar formato fecha ISO
        try:
            from datetime import date
            date.fromisoformat(inicio)
        except ValueError:
            raise ValueError("inicio debe ser fecha ISO YYYY-MM-DD")
    if fin_plan is not None:
        try:
            from datetime import date
            date.fromisoformat(fin_plan)
        except ValueError:
            raise ValueError("fin_plan debe ser fecha ISO YYYY-MM-DD")

    payload = {
        "titulo": titulo,
        "prioridad": prioridad,
    }
    if inicio is not None:
        payload["inicio"] = inicio
    if fin_plan is not None:
        payload["fin_plan"] = fin_plan

    return await asyncio.to_thread(
        docs_api.request,
        f"/api/mcp/projects/{project_id}/tasks",
        method="POST",
        payload=payload,
    )


@mcp.tool(annotations=WRITE)
async def update_task(
    project_id: str,
    task_id: str,
    titulo: str | None = None,
    estado: str | None = None,
    prioridad: str | None = None,
    inicio: str | None = None,
    fin_plan: str | None = None,
    posicion: int | None = None,
) -> dict[str, Any]:
    """Actualiza una tarea (título, estado, prioridad, fechas, posición)."""
    uuid.UUID(project_id)  # validar
    uuid.UUID(task_id)  # validar
    if titulo is not None:
        titulo = titulo.strip()
        if not titulo:
            raise ValueError("El título no puede estar vacío")
        if len(titulo) > 500:
            raise ValueError("Título demasiado largo (máx 500 caracteres)")
    if estado is not None and estado not in ("todo", "doing", "done", "blocked"):
        raise ValueError("estado debe ser 'todo', 'doing', 'done' o 'blocked'")
    if prioridad is not None and prioridad not in ("baja", "media", "alta"):
        raise ValueError("priority debe ser 'baja', 'media' o 'alta'")
    if inicio is not None:
        try:
            from datetime import date
            date.fromisoformat(inicio)
        except ValueError:
            raise ValueError("inicio debe ser fecha ISO YYYY-MM-DD")
    if fin_plan is not None:
        try:
            from datetime import date
            date.fromisoformat(fin_plan)
        except ValueError:
            raise ValueError("fin_plan debe ser fecha ISO YYYY-MM-DD")
    if posicion is not None and posicion < 0:
        raise ValueError("posicion debe ser >= 0")

    payload = {k: v for k, v in {
        "titulo": titulo,
        "estado": estado,
        "prioridad": prioridad,
        "inicio": inicio,
        "fin_plan": fin_plan,
        "posicion": posicion,
    }.items() if v is not None}

    return await asyncio.to_thread(
        docs_api.request,
        f"/api/mcp/projects/{project_id}/tasks/{task_id}",
        method="PATCH",
        payload=payload,
    )


@mcp.tool(annotations=WRITE)
async def delete_task(project_id: str, task_id: str) -> dict[str, Any]:
    """Elimina una tarea y sus notas (cascada)."""
    uuid.UUID(project_id)  # validar
    uuid.UUID(task_id)  # validar
    return await asyncio.to_thread(
        docs_api.request,
        f"/api/mcp/projects/{project_id}/tasks/{task_id}",
        method="DELETE",
        payload=None,
    )


@mcp.tool(annotations=WRITE)
async def finalize_task(project_id: str, task_id: str) -> dict[str, Any]:
    """Marca una tarea como finalizada (estado=done, fin_real=hoy)."""
    uuid.UUID(project_id)  # validar
    uuid.UUID(task_id)  # validar
    return await asyncio.to_thread(
        docs_api.request,
        f"/api/mcp/projects/{project_id}/tasks/{task_id}/finalize",
        method="POST",
        payload=None,
    )


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    if TRANSPORT == "streamable-http":
        if MCP_HOST not in {"127.0.0.1", "localhost", "::1"}:
            raise RuntimeError("MCP_HOST debe ser loopback; expón vía túnel o proxy")
        mcp.run(
            transport="streamable-http",
            host=MCP_HOST,
            port=MCP_PORT,
            transport_security=TransportSecuritySettings(
                enable_dns_rebinding_protection=True,
                allowed_hosts=[
                    "mcp.aiflux.cloud",
                    "localhost",
                    "localhost:*",
                    "127.0.0.1",
                    "127.0.0.1:*",
                ],
            ),
        )
    else:
        mcp.run(transport="stdio")
