# PH-CORE-005 — Rechazos de upgrade que nombran el archivo

Las notas de v1.2.0-dockge1 indicaban como limitación que, si `upgrade` rechazaba un perfil modificado, el mensaje era genérico. Este encargo lo resuelve sin cambiar qué se acepta o se rechaza.

## Cambios

- `deploy/instances.py`: `ProfileMismatch` (subclase de `ValueError`) lleva solo el nombre fijo del archivo (`compose.yaml`, `nginx.conf`, `private/init.sql`) y si la comparación fue contra la huella registrada. El contenido ilegible cuenta como diferencia.
- `deploy/dockge.py`: `open_profile` traduce el rechazo a `SetupError` con tres casos: archivo modificado tras escribirlo la herramienta; difiere sin registro del original (editado o de una herramienta antigua); difiere de la plantilla nueva (ejecutar `sh hub upgrade`). Siempre añade que no se cambió nada ni se tocaron servicios.
- `backend/tests/test_dockge.py`: tres tests nuevos (nombre sin contenido; sin registro para `check` y `upgrade`) y uno ajustado.
- `docs/DOCKGE.md`: una línea sobre el archivo indicado.

## Pruebas

| Prueba | Entorno | Resultado |
|---|---|---|
| `tests/test_dockge.py` | VM aislada, Python 3.13, Docker simulado | 27/27 |
| Tests de instancias y operaciones + `ruff` | VM sin PostgreSQL | 80 pasan, 1 cubierto por la suite completa; ruff limpio |
| Suite completa `compose.test.yaml` | Docker Desktop del propietario | 221 passed, 1 aviso conocido |

No se ha repetido el ensayo real de `sh hub upgrade` con contenedores; el cambio solo afecta al texto y tipo de la excepción, cubierto por los tests.

## Publicación

Autorizada por el propietario el 2026-11-29: commit, push a main y tag `v1.2.0-dockge2` sin subir la versión interna (el paquete sigue llamándose 1.2.0-dockge1 hasta el próximo empaquetado). No incluye imágenes ni paquete. Sin despliegues.

## Verificación remota

El propietario hizo el push desde su equipo (el entorno del agente no permite subir a GitHub). `git ls-remote` el 2026-11-29: `main` = `475b67d`; `v1.2.0-dockge2` (tag anotado `1c62d3c`) → `475b67d`. Esta constancia se versiona en un commit posterior.
