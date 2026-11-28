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
- **MFA**: TOTP (django-otp) obligatorio para administradores (y para todos con
  `MFA_OBLIGATORIO_TODOS=true`); exigido también en el WebSocket. Passkeys: pendiente.
- **Idioma**: castellano, todo con `gettext` para traducir más adelante.

## Estado por lotes

| Lote | Contenido | Estado |
| --- | --- | --- |
| 0 | Compose (certs, db, redis×2, migrar, web, tareas, planificador, front), Dockerfile, settings, scripts | hecho, sin ejecutar |
| 1 | Organigrama, usuarios, roles, permisos, ámbitos, login, contraseña olvidada, MFA | modelos, motor y acceso hechos; **faltan pantallas de usuarios y roles** |
| 2 | Interfaz Tabler, tablas (Tabulator), bloqueo + versión | base hecha (layout, `data-tabla`, `VistaEdicionBloqueada`) |
| 3 | Individuos: ficha, foto, especie, identificaciones, equipo principal + compartidos | pendiente |
| 4 | Alimentos, dietas versionadas con tomas, diario de alimentación, hoja diaria (Celery) | pendiente |
| 5 | Ficha médica, revisiones, lesiones, medicación/suplementación, peso + umbrales | pendiente |
| 6 | Actividades/sesiones, entrenamientos, enriquecimiento + generador de calendario | pendiente |
| 7 | Instalaciones (animales, preparación, almacenamiento) con parámetros configurables | pendiente |
| 8 | Almacenes y movimientos de alimento, stock | pendiente |
| 9 | Gráficos (dieta, peso, kcal) y panel | pendiente |
| 10 | Despliegue real en el VPS | pendiente |

## Pendiente de verificar (no se pudo ejecutar en la sesión de creación)

La sesión no podía instalar paquetes ni arrancar Docker. Antes de desplegar:
1. `bash scripts/vendorizar_frontend.sh` y commitear `app/static/vendor/`.
2. `bash scripts/migraciones.sh` y commitear las migraciones iniciales
   (`core`, `organizacion`, `cuentas`).
3. `docker compose up -d --build` y `... -e GESZOO_TESTS=1 web python manage.py test`.

## Legado PHP: ideas a conservar

Hoja diaria generada por cron con 4 días de antelación (`anm_est_diario`), umbrales de
peso por individuo, lesiones con seguimiento, evaluación de comportamientos en
entrenos, personal por equipo, stock de alimento por equipo, generador de
enriquecimiento con 3 modos (proporcional al nº de actividades por tipo, equitativo por
tipo, personalizado), sin repetir tipo en días seguidos y con topes mensuales.
