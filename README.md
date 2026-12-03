# Personal Hub

Aplicación personal del propietario, independiente de empresas y proveedores. Versión del código: 1.2.0.
React/TypeScript/Vite y FastAPI/SQLAlchemy/Alembic/PostgreSQL. API /api/v1, MFA, Diario, Project/Tag y Tareas.
No contiene Activity Collector profesional ni requiere Azure DevOps. Calendario de eventos, alarmas y asistente siguen siendo futuros.

Instalación manual con Docker/Dockge: [guía completa](docs/DOCKGE.md). Imágenes por versión en
ghcr.io/selwyk/personal-hub-*; cada release adjunta compose.yaml (db + app) y env.example: se instala pegando el compose en Dockge.
El paquete incluye compose.yaml, .env.example, imágenes locales y fuentes; prepara
una identidad y claves nuevas con `sh hub init`, y después se despliega desde Dockge.
No se necesita acceso del agente al servidor ni publicar imágenes en un registro.

Documentación:
- docs/ARCHITECTURE.md: responsabilidades y datos.
- docs/DEVELOPMENT.md: instalación y pruebas independientes.
- docs/DEPLOYMENT.md: preparación, seguridad y recuperación.
- docs/DOCKGE.md: instalar, crear el propietario/MFA, actualizar y hacer backups.
- docs/ROADMAP.md: evolución y pendientes.
- docs/decisions/0001-repository-separation.md: decisiones de extracción.
- docs/UPSTREAM.md: traslado manual de cambios genéricos.
- CONTRACT.md y AGENTS.md: contrato aplicable.

Repositorio: [Selwyk/Personal-Hub](https://github.com/Selwyk/Personal-Hub). No contiene datos ni secretos de instalaciones existentes. No se ha elegido una licencia pública; la visibilidad del código no concede por sí misma una licencia de redistribución.

[Transición](docs/TRANSITION.md) · [Desarrollo](docs/DEVELOPMENT.md) · [Preparación y recuperación](docs/DEPLOYMENT.md) · [Contenido publicado](docs/PUBLICATION.md)

Este repositorio es la fuente principal de Personal Hub; Work Hub evoluciona en su propio árbol. El propietario dio por aceptada la instalación real de v1.2.0-dockge5 el 2026-12-03 (declaración suya, sin verificación del agente).
