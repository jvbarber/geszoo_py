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

## Módulos y piezas clave

| App | Contenido |
| --- | --- |
| `core` | ModeloVersionado, HistorialCambio, AsignadoOrganizacion, `tablas.TablaRemota` (tablas con orden/filtro/paginación en servidor), vistas de alta genéricas, panel, `generar_demo` |
| `organizacion` | Empresa → Sede → División → Departamento → Equipo; **Personal** por equipo (ficha con o sin usuario de la app) |
| `cuentas` | Usuario, Rol (global/empresa), Permiso (`catalogo.py`), excepciones, ámbitos, MFA, gestión de usuarios y roles, idioma |
| `edicion` | Bloqueo lógico (Redis + WebSocket), `VistaEdicionBloqueada`, recursos bloqueables |
| `individuos` | Ficha (foto servida por Django), identificaciones, equipo principal + compartidos, movimientos, gráficos |
| `alimentacion` | Alimentos, dietas versionadas con varias tomas, diario, **hoja diaria en vivo** (`/ws/hoja/`), tarea Celery que la genera con 4 días |
| `salud` | Ficha médica, revisiones, lesiones + seguimiento, peso + umbrales, pautas de medicación/suplementación (prolongar, modificar, cancelar, histórico, administración diaria) |
| `diario` | **Diario de entrenos/actividades** como en el PHP: sesiones por individuo y día (hora de inicio, duración, comentario con formato saneado en `core/html_seguro.py`, entrenadores obligatorios del personal del equipo con mínimo ≥1 y máximo, «guardar y seguir con el siguiente individuo»). Bloques global/control/social/individual/salud/alimentación con comportamientos valorados con un número (mín./máx./incremento). Configuración heredada departamento → equipo → individuo (`configuracion.resolver`), editable con `diario_config.*` (supervisores y por encima). Gráficos semanales por bloque en la ficha |
| Exportación | `core/exportar.py`: CSV (BOM, «;») e informes PDF con ReportLab (cabecera con empresa y filtros, indicadores, gráficos de líneas/barras, tablas, pie con fecha y página). Toda `TablaRemota` exporta con `?exportar=csv|pdf` respetando filtros y orden de Tabulator; las vistas visuales tienen su propio informe. Botón «Imprimir» con hoja de estilos de impresión. Informe PDF del individuo (`/individuos/<id>/informe/`) para veterinarios externos e informe de controles por instalación para inspecciones |
| Vistas visuales | Salud (`/salud/`: resumen, medicación en tarjetas, pesos en tarjetas con minigráfica y umbral, «Pesar equipo», gráficos de peso, lesiones, registros), consumo de alimento (`/alimentacion/analisis/`, tarjeta hoy/ayer en «Hoy»), enriquecimiento (calendario, registro del día, por individuo), controles e instalaciones en tarjetas, alimentos en tarjetas con stock y días de cobertura. `core.vistas.visual_o_tabla`: misma URL, tarjetas por defecto y tabla con `?vista=tabla` |
| Comida en el entreno | `diario.AlimentoSesion`: gramos dados en una sesión de una toma pautada o como extra (toma «Entreno»); suma/resta en `RegistroAlimentacion.consumido_g`, avisa en vivo a la hoja de alimentación y se descuenta al borrar la sesión |
| `actividades` | Retirada: sustituida por `diario` (la app queda solo por su migración 0003 que borra las tablas) |
| `enriquecimiento` | Actividades por división/equipo (5 tipos), planes, generador de calendario (`generador.py`: proporcional/equitativo/personalizado, round-robin ponderado, sin repetir tipo seguido) |
| `instalaciones` | Animales / preparación / almacenamiento, parámetros configurables con rangos, controles, gráficos |
| `almacenes` | Movimientos (entrada, traspaso, salida, merma, ajuste) y stock calculado, sin permitir stock negativo |

## Datos ficticios (`generar_demo`)

2 empresas (Parque Marino Mediterráneo con 2 sedes; Bioparque Montaña Verde), 10 equipos,
69 individuos de 10 especies, ~1,1 millones de filas en 5 años: ~509.000 registros de
alimentación, 16.500 pesos, 1.600 registros de salud, 92 lesiones, 165 pautas y 111.000
administraciones, ~87.000 sesiones del diario (390.000 valoraciones de comportamientos, 185.000 participaciones de entrenadores), 42 fichas de personal, configuración del diario por departamento con excepciones por equipo e individuo, 18.600 sesiones de enriquecimiento, 45.700 controles y
106.000 movimientos de almacén. Tarda unos 2 minutos. Usuarios de prueba (contraseña
`GesZoo-Demo-2026`): `superadmin@geszoo.demo`, `admin@pmm.demo`, `veterinaria@pmm.demo`,
`almacen@pmm.demo`, `coordinacion.N@…`, `supervision.N@…` (rol Supervisor/a: configura el diario de su departamento), `consulta.N@…`, `cuidador.N@…` (el comando los lista; los N cambian al regenerar).

## Estado por lotes

| Lote | Contenido | Estado |
| --- | --- | --- |
| 0 | Infraestructura Docker, CA interna, TLS en todos los tramos, scripts | escrito; `docker compose config` validado; **imagen sin construir** (la sesión no tiene Docker) |
| 1 | Organigrama, usuarios, roles, permisos, ámbitos, acceso, MFA, idiomas | hecho y probado |
| 2 | Interfaz Tabler, tablas remotas, bloqueo + versión | hecho y probado (tests de WebSocket incluidos) |
| 3–9 | Individuos, alimentación, salud, actividades, enriquecimiento, instalaciones, almacenes, gráficos, panel | hecho y probado con datos de 5 años |
| 10 | Despliegue real en el VPS | Caddy interno funcionando; falta el registro DNS A de geszoo.polsatecles.com |
| 11 | Diario de entrenos como el PHP + personal por equipo + rediseño visual (tema verde azulado, menú agrupado, barra inferior en móvil, panel «Hoy», tarjetas de individuos, ficha con cabecera e indicadores, editor de texto con formato) | hecho; 24 tests, recorridos de lectura y escritura, capturas con Playwright en escritorio y móvil |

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

## Cambios de despliegue

- El healthcheck de Django pasa de `/salud/` a `/salud-web/` (la sección Salud usa `/salud/`); `docker-compose.yml` ya está actualizado.
- Nueva dependencia: `reportlab` (en `requirements.txt`; se instala al construir la imagen).

## Pendiente
- Construir y arrancar en Docker; desplegar en el VPS (`scripts/deploy.sh`, `scripts/edge_geszoo.sh`).
- Passkeys (además de TOTP) para el superadministrador.
- Revisar con usuarios reales el diario (bloques y comportamientos de cada departamento).

## Legado PHP: ideas a conservar

Hoja diaria generada por cron con 4 días de antelación (`anm_est_diario`), umbrales de
peso por individuo, lesiones con seguimiento, evaluación de comportamientos en
entrenos, personal por equipo, stock de alimento por equipo, generador de
enriquecimiento con 3 modos (proporcional al nº de actividades por tipo, equitativo por
tipo, personalizado), sin repetir tipo en días seguidos y con topes mensuales.
