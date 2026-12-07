# PROJECT_CONTEXT · geszoo_py

Documento de traspaso: decisiones tomadas y estado, para continuar sin reconstruirlas.
Rama de producción: **`main`**; cada cambio en una rama propia creada desde `main`.
Referencias: `jvbarber/geszoo` (PHP, legado), prototipo Flask de oct. 2026 (sustituido),
`jvbarber/federacio_py` (patrón técnico: TLS interno, roles BD, bloqueo WebSocket).

## Decisiones de diseño

- **Repositorio**: `geszoo_py` (vacío, recreado). El prototipo Flask anterior se descarta.
- **Frontal**: Caddy propio de la app (`front`) con certificado de la CA interna; el edge
  publica `geszoo.polsatecles.com` con su certificado público y llega por la red `proxy`
  a `https://geszoo-front:8443` (SNI `geszoo-front`). Sin nginx.
- **Individuo ↔ equipo**: un equipo **principal obligatorio** + equipos **compartidos**
  con acceso (M2M). Los cambios de equipo principal quedan en el histórico.
- **Roles**: globales (plantilla, los crea el admin global, las empresas los asignan) y
  **propios de cada empresa** (los crea su administrador, sin pasar de los permisos que
  él mismo tiene).
- **Permisos**: catálogo `modulo.accion` (`cuentas/catalogo.py`; acciones ver/crear/
  editar/borrar por módulo). Efectivos = roles + excepciones (conceder/denegar), con
  registro inmutable `CambioPermiso`. Admin global y admin de empresa: todo.
- **Ámbito**: `AmbitoUsuario` (uno o varios nodos: empresa/sede/división/departamento/
  equipo). Los modelos de negocio heredan `core.models.AsignadoOrganizacion` (columnas
  empresa, sede, division, departamento, equipo desnormalizadas) y se filtran con
  `cuentas.ambito.filtrar(qs, usuario, compartidos=...)`. Nunca se consulta sin filtrar.
- **Concurrencia**: (1) bloqueo lógico en Redis con latido por WebSocket (`edicion/`): A
  lo toma al abrir, se renueva cada 20 s, caduca a los 15 s de perder la conexión, se
  libera al guardar/cancelar; B consulta y ve «en edición» **sin saber quién** (solo el
  admin global lo ve en `/edicion/bloqueos/`). (2) `ModeloVersionado.guardar_versionado`:
  `SELECT ... FOR UPDATE` + comparación de `version` en transacción → `ConflictoVersion`.
- **Histórico**: datos maestros → `core.HistorialCambio` (foto JSON por versión, solo
  inserción, sin UPDATE/DELETE para el rol de la app). Diarios (alimentación, peso...)
  son registros fechados que no se sobrescriben.
- **Fotos/ficheros**: no los sirve Caddy; Django los entrega tras comprobar ámbito.
- **MFA**: TOTP (django-otp) obligatorio **solo para el superadministrador**. Para el
  resto está desactivado por defecto y lo activa el superadministrador usuario a usuario
  (`Usuario.mfa_obligatorio`, solo él ve ese interruptor); al desactivarlo se borran sus
  dispositivos. Exigido también en el WebSocket. Passkeys: pendiente.
- **Idiomas**: castellano (`es`), valencià (`ca`, como en federacio: los textos de Django
  salen del catálogo catalán y los de GesZoo de `locale/ca`, en valenciano) e inglés (`en`).
  Selector en la cabecera y en el acceso; el idioma se guarda en el usuario
  (`Usuario.idioma`) y en la cookie `gz_idioma`. Fechas dd/mm/aaaa en los tres
  (`geszoo/formats`). Mantenimiento: `bash scripts/i18n.sh` (makemessages) y
  `bash scripts/i18n.sh --compilar`; la imagen compila los .mo al construirse.
- **Datos**: no se importa nada del PHP. `python manage.py generar_demo` crea 5 años de
  datos FICTICIOS (ver más abajo); en producción exige `--forzar`.
- **CSP estricta** (`script-src 'self'`, `style-src 'self'`): nada de JS ni `style=` en
  línea en las plantillas; los comportamientos van por atributos `data-*` en `static/js`.
- **Tabletas sin conexión** (lote 11, guía en `docs/TABLETAS.md`): PWA en `/movil/` (sin
  tiendas), tabletas **del equipo** compartidas; cada persona entra con su **PIN**. Sin
  conexión **solo se añaden datos** (nunca datos maestros) y lo anotado se corrige 7 días.
  Cola local con UUID por operación (idempotente), referencias a registros creados sin
  conexión (`ref`) y **conflicto** si el registro cambió (`base` = su `modificado`). La
  tableta descarga una foto completa de su equipo (no diferencial). Permisos nuevos:
  `observaciones.*` y `dispositivos.*`.

## Módulos y piezas clave

| App | Contenido |
| --- | --- |
| `core` | ModeloVersionado, HistorialCambio, AsignadoOrganizacion, `tablas.TablaRemota` (tablas con orden/filtro/paginación en servidor), vistas de alta genéricas, panel, `generar_demo` |
| `organizacion` | Empresa → Sede → División → Departamento → Equipo |
| `cuentas` | Usuario, Rol (global/empresa), Permiso (`catalogo.py`), excepciones, ámbitos, MFA, gestión de usuarios y roles, idioma |
| `edicion` | Bloqueo lógico (Redis + WebSocket), `VistaEdicionBloqueada`, recursos bloqueables |
| `individuos` | Ficha (foto servida por Django), identificaciones, equipo principal + compartidos, movimientos, gráficos, observaciones y fotos de registros (`FotoRegistro`: lesión, seguimiento u observación) |
| `alimentacion` | Alimentos, dietas versionadas con varias tomas, diario, **hoja diaria en vivo** (`/ws/hoja/`), tarea Celery que la genera con 4 días |
| `salud` | Ficha médica, revisiones, lesiones + seguimiento, peso + umbrales, pautas de medicación/suplementación (prolongar, modificar, cancelar, histórico, administración diaria) |
| `actividades` | Sesiones de actividad/entrenamiento con individuos y evaluación de conductas |
| `enriquecimiento` | Actividades por división/equipo (5 tipos), planes, generador de calendario (`generador.py`: proporcional/equitativo/personalizado, round-robin ponderado, sin repetir tipo seguido) |
| `instalaciones` | Animales / preparación / almacenamiento, parámetros configurables con rangos, controles, gráficos |
| `almacenes` | Movimientos (entrada, traspaso, salida, merma, ajuste) y stock calculado, sin permitir stock negativo |
| `movil` | Tabletas: `Dispositivo` (vinculación y token), `PinUsuario`, `OperacionSync`; API (`datos.py` foto del equipo, `operaciones.py` manejadores por tipo), gestión web y PWA (`static/movil/`: `almacen.js` IndexedDB, `sync.js` envío/descarga compartido con el service worker, `app.js` interfaz; textos en `movil/textos.py`) |

## Datos ficticios (`generar_demo`)

2 empresas (Parque Marino Mediterráneo con 2 sedes; Bioparque Montaña Verde), 10 equipos,
69 individuos de 10 especies, ~1,1 millones de filas en 5 años: ~509.000 registros de
alimentación, 16.500 pesos, 1.600 registros de salud, 92 lesiones, 165 pautas y 111.000
administraciones, 23.500 sesiones, 18.600 sesiones de enriquecimiento, 45.700 controles y
106.000 movimientos de almacén. Tarda unos 2 minutos. Usuarios de prueba (contraseña
`GesZoo-Demo-2026`): `superadmin@geszoo.demo`, `admin@pmm.demo`, `veterinaria@pmm.demo`,
`almacen@pmm.demo`, `coordinacion.N@…`, `consulta.N@…`, `cuidador.N@…` (el comando los lista).

## Estado por lotes

| Lote | Contenido | Estado |
| --- | --- | --- |
| 0 | Infraestructura Docker, CA interna, TLS en todos los tramos, scripts | escrito; `docker compose config` validado; **imagen sin construir** (la sesión no tiene Docker) |
| 1 | Organigrama, usuarios, roles, permisos, ámbitos, acceso, MFA, idiomas | hecho y probado |
| 2 | Interfaz Tabler, tablas remotas, bloqueo + versión | hecho y probado (tests de WebSocket incluidos) |
| 3–9 | Individuos, alimentación, salud, actividades, enriquecimiento, instalaciones, almacenes, gráficos, panel | hecho y probado con datos de 5 años |
| 10 | Despliegue real en el VPS | pendiente |
| 11 | Tabletas sin conexión (PWA `/movil/`) | hecho y probado (35 tests + recorrido en Chrome con corte de red) |

## Cómo se ha probado (sesión de creación)

Sin Docker ni red de paquetes: dependencias instaladas desde PyPI con el MCP del usuario
en un virtualenv (Python 3.13), PostgreSQL 16 y Redis locales. Verificado: `manage.py check`,
migraciones completas, 17 tests, `collectstatic` con ManifestStaticFilesStorage, recorrido
de todas las páginas con 7 usuarios de distintos roles/ámbitos (DEBUG off), flujos de
escritura (bloqueo, conflicto de versión, ámbitos, stock, dietas, pautas, usuarios), y
render en los tres idiomas. Frontend vendorizado (Tabler 1.7.5, Tabler Icons 3.53.0,
Tabulator 6.7.1, Chart.js 4.6.2; SHA-256 en `app/static/vendor/VERSIONES.txt`).
Sin probar aún: la imagen Docker, TLS interno real, Daphne y Celery en marcha, y el
aspecto en navegador.

### Lote 11 (2026-12-07)

Mismo entorno (dependencias por el MCP, PostgreSQL 16 y Redis locales). 35 tests (18 del
lote 11: vinculación, revocación, alcance del equipo, verificador del PIN, idempotencia,
conflictos, ventana de corrección, permisos, referencias entre operaciones, fotos). Recorrido
completo en Chrome sin cabeza (Playwright) con `generar_demo --anios 2`: vincular, PIN
erróneo y correcto, hoja diaria, **corte de red**, peso, observación con foto, control,
entrenamiento, recarga sin conexión (la aplicación abre desde el service worker y conserva
la cola), vuelta de la red y envío, peso duplicado bloqueado en la tableta, conflicto con
la web resuelto con «Mantener lo mío», y los tres idiomas según la persona. Sin probar:
tableta Android real, instalación desde Chrome y el envío en segundo plano (Background
Sync) con la aplicación cerrada. Los `.mo` se compilaron con un compilador propio
equivalente a msgfmt (la sesión no tenía gettext); conviene regenerarlos con
`bash scripts/i18n.sh --compilar`.

## Pendiente
- Construir y arrancar en Docker; desplegar en el VPS (`scripts/deploy.sh`, `scripts/edge_geszoo.sh`).
- Passkeys (además de TOTP) para el superadministrador.
- Revisión visual en móvil y escritorio.
- Probar las tabletas en un Android real (instalación, cámara, envío en segundo plano).
- `generar_demo --anios 1` falla (rango vacío al calcular nacimientos): usar 2 o más.

## Legado PHP: ideas a conservar

Hoja diaria generada por cron con 4 días de antelación (`anm_est_diario`), umbrales de
peso por individuo, lesiones con seguimiento, evaluación de comportamientos en
entrenos, personal por equipo, stock de alimento por equipo, generador de
enriquecimiento con 3 modos (proporcional al nº de actividades por tipo, equitativo por
tipo, personalizado), sin repetir tipo en días seguidos y con topes mensuales.
