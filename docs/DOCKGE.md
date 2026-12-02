# Instalación manual con Dockge

Paquete de Personal Hub 1.2.0-dockge1. El propietario realiza estas operaciones en
su host; el agente solo construye y prueba localmente. No se necesita acceso SSH
del agente ni modificar código. Work Hub y cualquier instalación anterior quedan
fuera de estos pasos.

## Requisitos y contenido

Docker local rootful con su socket Unix, contenedores Linux, Compose moderno y Dockge. Ensayado en linux/amd64
y Compose 5.6.1; otro procesador requiere construir y validar sus imágenes desde
fuentes. Reserva inicial orientativa: 1 vCPU, 2 GiB de RAM y 10 GiB libres, más
espacio para copias y crecimiento. No es una medición de tu servidor.

El archivo tar.gz contiene una carpeta personal-hub-personal con compose.yaml,
.env.example, herramienta hub, imágenes locales en images.tar, manifiesto/hashes
y fuentes para reproducir la construcción. No incluye datos, perfiles o claves.
compose.yaml está expresado como JSON válido YAML 1.2, aceptado por Compose y
Dockge; no depende de instalar un parser YAML.

Servicios: db (PostgreSQL 18.6), migrate (trabajo de migración), api (backend) y
web (frontend). Solo db/api/web permanecen activos. No hay collector, scheduler,
IA o servicios de Work Hub. La herramienta temporal no es un servicio del stack.

## Instalación solo con el compose (recomendada)

Cada versión publica sus imágenes en GitHub Container Registry
(`ghcr.io/selwyk/personal-hub-{api,web,tools}:VERSIÓN`, públicas: sin `docker login`) y adjunta a su
release `compose.yaml`, `compose.proxy.yaml` y `env.example`. No hace falta nada más en el host.

1. En Dockge: **+ Compose**, nombre `personal-hub`, y pega el contenido de `compose.yaml`
   (o de `compose.proxy.yaml` si tu proxy inverso corre en Docker; ver más abajo).
2. En el editor de `.env` del stack pega `env.example` y pon `APP_PUBLIC_URL` (tu origen
   HTTPS exacto). Con `compose.proxy.yaml` pon también `HUB_PROXY_NETWORK` (la red Docker existente
   de tu proxy) y apunta el proxy a `http://personal-hub:8080`.
3. **Deploy.** El servicio `init` genera al primer arranque la identidad, los roles y las claves
   de la base de datos y los guarda en los volúmenes `config` y `nginx` del stack; los demás
   servicios esperan a que termine. Los arranques siguientes solo lo validan.
4. Crea el propietario (pide la contraseña por la terminal) y completa el alta MFA en el navegador:

       cd /opt/stacks/personal-hub
       docker compose run --rm --no-deps api python -m app.cli create-user

Reglas: `APP_PUBLIC_URL` y `APP_TIMEZONE` no se pueden cambiar tras el primer arranque (`init` lo
rechaza y no arranca nada). Si pierdes el volumen `config` pero queda el de la base de datos,
`init` también se niega a crear una identidad nueva sobre datos existentes.

**Actualizar:** pega el `compose.yaml` de la versión nueva (o pon `HUB_VERSION=vX.Y.Z-dockgeN` en
`.env`) y pulsa Deploy; las migraciones se aplican solas. Haz antes una copia (siguiente apartado).

**Copias** (`./backups` en la carpeta del stack; cifradas con la clave del volumen `config`):

    docker compose --profile tools run --rm backup
    docker compose --profile tools run --rm -T --no-deps --entrypoint sh backup         -c 'tar -cz -C /config .' > config-$(date +%F).tgz

Guarda el `.tgz` del volumen `config` fuera del host, en privado: contiene las claves y sin él
las copias cifradas no se pueden restaurar en otro host.

**Restaurar** (detiene la aplicación y vuelve a invalidar credenciales y sesiones):

    docker compose stop web api
    docker compose --profile tools run --rm restore personal-hub-FECHA.dump.enc
    docker compose run --rm --no-deps migrate
    docker compose run --rm --no-deps api python -m app.cli security invalidate-after-restore
    docker compose up -d

Ensayado con instalación nueva, create-user, segundo despliegue, rechazo de cambio de origen,
copia y restauración en ambos compose; la interfaz de Dockge, el proxy HTTPS real y el MFA no
se han probado. El método anterior con `sh hub init` (paquete completo, abajo) sigue disponible.

## 1. Preparar una carpeta nueva (alternativa: paquete completo)

Comprueba el SHA-256 del paquete y extráelo en tu directorio real de stacks. El
ejemplo usa la ruta predeterminada de Dockge. Nunca extraigas sobre otro stack,
un enlace simbólico o una instalación existente.

    sha256sum -c personal-hub-dockge-1.2.0-dockge1.tar.gz.sha256
    HUB_STACKS_DIR=/opt/stacks
    test ! -e "$HUB_STACKS_DIR/personal-hub-personal"
    test ! -L "$HUB_STACKS_DIR/personal-hub-personal"
    tar -xzf personal-hub-dockge-1.2.0-dockge1.tar.gz -C "$HUB_STACKS_DIR"
    cd "$HUB_STACKS_DIR/personal-hub-personal"
    cp .env.example .env

Usa el propietario que administra Dockge/Docker y pueda acceder a esa carpeta.
La herramienta no instala paquetes globales ni cambia el daemon. Requiere acceso
administrativo al socket Docker local, igual que Dockge. Se monta únicamente en
un contenedor temporal, junto a este stack; api/web/db nunca reciben el socket.
No ejecutes el paquete si no confías en su código e imágenes.

Edita .env, no el código:

| Variable | Uso |
| --- | --- |
| APP_PUBLIC_URL | Tu origen HTTPS definitivo, sin ruta ni barra final; cambia el ejemplo .invalid |
| APP_TIMEZONE | Europe/Madrid por defecto; decidir antes de introducir datos |
| HUB_PROXY_NETWORK | Nombre de una red Docker existente a la que ya esté unido tu proxy; recomendado para NPM |
| HUB_HTTP_BIND | 127.0.0.1 por defecto; solo se usa sin HUB_PROXY_NETWORK |
| HUB_HTTP_PORT | Puerto libre configurable, 15473 por defecto; solo sin red de proxy |
| HUB_API_IMAGE / HUB_WEB_IMAGE | Etiquetas locales del paquete; init las fija por ID de contenido |

No copies un .env profesional o legacy. No introduzcas contraseñas aquí. Identidad,
base, roles, contraseñas, TOTP_ENCRYPTION_KEY y clave de backup se generan de forma
independiente en private/. Tasks queda siempre habilitado. RP WebAuthn, orígenes y
cookie Secure se derivan del URL HTTPS. El formato rechaza variables desconocidas
y sustituciones de shell. COMPOSE_PROJECT_NAME se escribe automáticamente a partir
del nombre real de la carpeta para mantener coherencia con Dockge.

    sh hub load
    sh hub init

init no arranca servicios: rechaza un perfil o recursos previos con el mismo nombre,
genera claves nuevas, guarda archivos privados y crea el compose.yaml definitivo.
La segunda ejecución no regenera nada. Si una preparación parcial falla, conserva
la carpeta para diagnóstico; no borres ni reemplaces claves para hacerla pasar.
No pulses Deploy antes de init: faltarán los archivos privados necesarios.

## 2. Deploy y acceso HTTPS

En Dockge, usa «Scan Stacks Folder», abre la carpeta preparada y pulsa «Deploy».
Dockge debe poder acceder a esa ruta con el mismo montaje que el host. No basta
pegar el YAML sin los demás archivos del paquete. PostgreSQL espera su healthcheck,
migrate aplica Alembic con su rol propio y solo entonces arrancan API y web.
Un fallo de migración impide el arranque de la aplicación. El migrador termina con
código 0 y no es un fallo que aparezca detenido. Las migraciones históricas se
conservan; se aplican solo a la base nueva de este stack.

Con HUB_PROXY_NETWORK, solo web se une a esa red, con un alias único que muestran
init y `sh hub check`; no se publican puertos de aplicación en el host. En Nginx
Proxy Manager crea tú un Proxy Host para APP_PUBLIC_URL, upstream HTTP, ese alias y
puerto 8080. Configura certificado válido, Force SSL y la lista de dispositivos/IPs
autorizados. No cambies el Proxy Host de otra aplicación. Resuelve el nombre mediante
tu DNS existente; el paquete no modifica DNS, certificados, router o proxy.

Sin red compartida, web publica HUB_HTTP_BIND:HUB_HTTP_PORT. Un NPM en contenedor
no puede alcanzar el 127.0.0.1 del host usando su propio localhost. Selecciona una
IP de interfaz del host alcanzable por el proxy y limita acceso con tu red/firewall;
usar 0.0.0.0 expone el puerto en todas sus interfaces. El puerto ofrece HTTP solo
para el proxy: el navegador debe entrar por APP_PUBLIC_URL HTTPS para MFA y cookies
seguras. La variante de red compartida evita esa publicación.

    sh hub verify

verify comprueba identidad, roles, imágenes, montajes, redes, volumen y políticas del
stack. No valida por sí mismo DNS/certificado/ACL de tu proxy o dispositivos físicos.

## 3. Primer usuario y MFA

En terminal del host dentro de la carpeta preparada:

    sh hub create-user

Introduce usuario y una contraseña propia de al menos 15 caracteres, dos veces.
La contraseña se pide por terminal, no por argumento, .env o logs. Alternativa desde
la consola del servicio api en Dockge: `python -m app.cli create-user`. Se rechaza
crear otro propietario si ya existe. No hay usuario ni contraseña universal.

Abre APP_PUBLIC_URL. El primer acceso exige configurar TOTP con tu autenticador o
una llave WebAuthn compatible. Guarda los códigos de recuperación antes de continuar.
Sin MFA no hay acceso a Tareas/Diario. No fotografíes ni pegues QR, claves o códigos
en informes. La inscripción física y custodia pertenecen al propietario.

Las comprobaciones funcionales manuales se limitan a crear una tarea, editar título/
prioridad/vencimiento y completarla/reabrirla. El paquete no declara esas acciones
aceptadas hasta que tú las confirmes. No ejecutes fixtures, pytest o seed contra tu
instalación de uso diario.

## Persistencia, claves y red

El volumen PROYECTO_database pertenece solo a este stack y persiste recreaciones.
Base y roles llevan UUID propio; app no puede crear tablas/truncar ni cambiar la
identidad. Solo migrate recibe el rol DDL. No se publica PostgreSQL ni la API. La
red data es interna; edge pertenece al stack. No hay nombres globales container_name.

private/ y backups/ quedan privados (700; credenciales/clave 600). nginx.conf no
contiene secretos: es legible por el UID nginx del contenedor, dentro del directorio
de stack 700. El SQL inicial se copia de un bind de solo lectura a un archivo interno
600 propiedad de postgres antes de bajar privilegios; no se abren permisos de las
claves del host. db/api/web tienen reinicio unless-stopped y rotación de logs 10m × 3.

Conserva profile instance.json, compose.yaml, nginx.conf, .env y private/ fuera de Git.
No cambies UUID, nombres de roles, clave TOTP o comentario de identidad para evitar
un error. No generes un perfil nuevo para restaurar una identidad antigua.

## Backup y recuperación

    sh hub backup --file personal-AAAAMMDD-HHMMSS.enc

Crea backups/ARCHIVO.enc y .enc.json sin sobrescribir. Usa pg_dump consistente y
cifrado autenticado Fernet con clave exclusiva, identidad y SHA-256. Incluye usuario,
factores, Tareas, catálogos y Diario de esta base, nunca datos de otras instancias.
El dump plaintext temporal se guarda únicamente bajo private/ y se limpia después.
Límite actual: dump 512 MiB, cifrado 700 MiB en restore; no se ha implementado cifrado
en flujo. No quitar solo el límite: el cifrado completo necesita RAM adicional.

Integra las parejas completas .enc/.enc.json, solo tras éxito, en tu mecanismo de
backup existente. Propón ejecución diaria y antes de actualizar; el paquete no
instala timers, borra copias ni envía archivos a terceros. Respaldar el volumen
PostgreSQL en caliente sin pg_dump no sustituye este procedimiento. Copiar al mismo
disco/host no protege frente a su pérdida total. La compatibilidad y custodia reales
de tu sistema de backups deben comprobarse durante tu instalación.

Custodia por separado backup.key, la clave TOTP y perfil/roles completos en tu medio
privado cifrado u offline. Las claves no viajan dentro del ciphertext. Necesitas las
claves que correspondan a esa copia; conserva también imágenes/versiones probadas.

    sh hub check
    sh hub restore --file personal-AAAAMMDD-HHMMSS.enc --confirm-instance UUID_EXACTO

Deshabilita antes únicamente el Proxy Host personal y evita escrituras concurrentes.
El UUID se muestra en check. Restore rechaza otra identidad/dominio, hash erróneo o
clave incorrecta antes de modificar el destino. Detiene web/api, restaura en una
transacción, migra e invalida sesiones/tokens; hace falta volver a entrar con MFA.
Se perderán cambios posteriores a la copia: elige conscientemente la copia correcta.
Un fallo mantiene la entrada detenida. No pulses Deploy para eludirlo.

Para recuperación en un host limpio, necesitas los archivos privados originales,
misma ruta/perfil/identidad, roles y claves, imágenes compatibles y un volumen nuevo
exclusivo. No ejecutes init. Mantén la entrada cerrada, inicia solo db con
`docker compose up -d --wait db`, restaura y verifica antes de abrir el proxy. Cambiar
origen/ruta requiere revisión del RP/configuración; no se automatiza recuperación
en otro host ni se acredita custodia física mediante el ensayo local.

## Actualizar

No uses el botón «Update/Pull» de Dockge con IDs locales: no hay imágenes publicadas
en un registro. Tampoco extraigas una nueva versión sobre el stack activo.

1. Crea y comprueba una copia con la versión actual.
2. Extrae el nuevo paquete en otra carpeta, ejecuta allí `sh hub load` y conserva esa
   carpeta como fuentes/manifiesto de la nueva versión. Si construyes, `sh hub build`
   se ejecuta en esa carpeta nueva, no con fuentes antiguas del stack activo.
3. Copia solo los nuevos hub y tools-image.txt al stack activo. Ajusta HUB_API_IMAGE
   y HUB_WEB_IMAGE de su .env a las nuevas etiquetas. Conserva .env, private/, perfiles,
   compose.yaml y volumen existentes; no vuelvas a ejecutar init.
4. Dentro del stack activo ejecuta `sh hub upgrade`. Crea otra copia antes de parar
   la aplicación, guarda el manifiesto/Compose/nginx.conf anteriores, actualiza imágenes/puerto/red
   configurados, migra y recrea la web para renovar su resolución del backend. Verifica
   salud e identidad. Origen y zona horaria no se cambian automáticamente.

instance.json guarda la huella de compose.yaml, nginx.conf y private/init.sql. Así
upgrade reconoce un perfil sin modificar aunque la versión nueva genere otra
plantilla, y rechaza uno editado a mano, indicando el archivo afectado. Si la plantilla cambia, check, verify,
backup y restore de la herramienta nueva rechazan el perfil hasta completar upgrade.
Un perfil preparado sin esas huellas solo puede actualizarse si la plantilla no ha
cambiado; esa actualización las añade.

Si una migración o comprobación falla, web/api quedan detenidos. Conserva copia y
metadatos previos bajo private/update-*. No se hace downgrade de esquema automático;
la recuperación debe usar copia e imágenes compatibles y una revisión de versiones.
No uses down -v, prune ni eliminar volúmenes para resolver un fallo.

## Construcción reproducible y límites

En las fuentes del paquete, `sh hub build` construye API, web y herramienta con
Dockerfiles/locks propios y bases fijadas por digest. Descarga PostgreSQL por digest
y le asigna una etiqueta exclusiva de Personal; no sustituye las de otras apps.
Necesita Internet para dependencias/bases públicas. Una vez cargadas las imágenes,
las funciones esenciales y las operaciones del paquete no requieren un proveedor
externo. No hay push ni publicación automática.

La construcción completa del paquete se automatiza en deploy/package-dockge.py;
crea una salida nueva, imágenes.tar, manifiesto/hash y tar.gz. No copia .runtime,
expedientes privados, node_modules, datos o claves. Los avisos npm dev heredados,
deprecación TestClient y límite del lock completo Windows siguen documentados en
el expediente. No se ha hecho un escaneo completo de capas/host ni pruebas en tu
HomeLab. Las pruebas reales de esta entrega usan únicamente instancias sintéticas.

Referencias: [Dockge](https://github.com/louislam/dockge),
[orden y salud Compose](https://docs.docker.com/compose/how-tos/startup-order/),
[guardar imágenes locales](https://docs.docker.com/reference/cli/docker/image/save/).
