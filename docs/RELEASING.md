# Publicar una versión

Para cada versión que el propietario vaya a instalar:

1. Pruebas verdes y todo commiteado en main (ver DEVELOPMENT.md).
2. Poner la misma etiqueta en `release=` de `hub` y en `RELEASE` de `deploy/standalone.py`, ejecutar
   `python deploy/standalone.py render` y hacer commit (un test comprueba que coinciden).
3. `git tag -a vX.Y.Z-dockgeN -m "..."` y `git push origin main vX.Y.Z-dockgeN`.
4. `python deploy/publish-images.py vX.Y.Z-dockgeN` (requiere `docker login ghcr.io` con
   `write:packages`; solo linux/amd64). Imprime los digests publicados.
5. `gh release create vX.Y.Z-dockgeN deploy/standalone/compose.yaml deploy/standalone/compose.proxy.yaml deploy/standalone/env.example --notes-file ...`
   con las instrucciones de «Instalación solo con el compose» (docs/DOCKGE.md). `env.example`
   no lleva punto: GitHub renombra los adjuntos que empiezan por punto.
6. Rehearsal: `python deploy/rehearse-standalone.py [compose.proxy.yaml]`
   (recursos Docker sintéticos nuevos, se eliminan al terminar).

Los tres paquetes de GHCR (api, web, tools) son públicos por decisión del propietario
(2026-12-02), así que las instalaciones no necesitan `docker login`. Una versión nueva de un
paquete ya público hereda esa visibilidad. Sigue sin haber licencia pública de redistribución.
