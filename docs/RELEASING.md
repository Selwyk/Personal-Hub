# Publicar una versión

Para cada versión que el propietario vaya a instalar:

1. Pruebas verdes y todo commiteado en main (ver DEVELOPMENT.md).
2. En `hub`, poner `release=vX.Y.Z-dockgeN` y hacer commit.
3. `git tag -a vX.Y.Z-dockgeN -m "..."` y `git push origin main vX.Y.Z-dockgeN`.
4. `python deploy/publish-images.py vX.Y.Z-dockgeN` (requiere `docker login ghcr.io` con
   `write:packages`; solo linux/amd64). Imprime los digests publicados.
5. `gh release create vX.Y.Z-dockgeN compose.yaml env.example hub --notes-file ...` con las
   instrucciones de instalación de docs/DOCKGE.md. `env.example` es una copia de `.env.example`:
   GitHub renombra los adjuntos que empiezan por punto.

Los tres paquetes de GHCR (api, web, tools) son públicos por decisión del propietario
(2026-12-02), así que las instalaciones no necesitan `docker login`. Una versión nueva de un
paquete ya público hereda esa visibilidad. Sigue sin haber licencia pública de redistribución.
