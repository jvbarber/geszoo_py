# Tabletas sin conexión (lote 11)

Aplicación web instalable (PWA) en **`https://geszoo.polsatecles.com/movil/`** para anotar
datos junto al animal sin conexión. No pasa por ninguna tienda de aplicaciones: se instala
desde Chrome. Pensada para tabletas Android (también funciona en iPad con Safari).

## Puesta en marcha

1. **Cada persona crea su PIN** en la web: menú de la cuenta → «Mi PIN de tableta»
   (4–8 cifras; se rechazan los triviales como 1234 o 0000).
2. **Alta de la tableta** (permiso «Tabletas»): menú → Tabletas → «Nueva tableta», con un
   nombre y el **equipo** al que pertenece. Aparece un **código de vinculación**
   (`XXXXX-XXXXX`), válido 30 minutos y una sola vez.
3. **En la tableta**, con wifi: abrir Chrome en `…/movil/`, menú ⋮ → «Instalar
   aplicación» (o «Añadir a pantalla de inicio»), abrirla desde el icono y escribir el
   código. Descarga los datos del equipo.
4. Ya se puede trabajar sin conexión.

Conviene que las tabletas tengan **bloqueo de pantalla de Android** activado: los datos del
equipo quedan guardados en la tableta.

## Uso diario

- Pantalla «¿Quién eres?» → la persona toca su nombre y teclea su PIN. Todo lo que anote
  queda a su nombre. La tableta se bloquea sola tras 5 minutos sin uso
  (`MOVIL_BLOQUEO_MINUTOS`) y con el botón de la persona en la barra.
- Aparecen quienes tienen ámbito sobre el equipo de la tableta **y** han creado su PIN. Cada
  uno ve solo los módulos para los que tiene permiso.
- Sin conexión **solo se añaden datos**: los datos maestros (ficha del individuo, dietas,
  pautas, instalaciones, catálogos) no se pueden tocar. Lo anotado se puede **corregir o
  borrar durante 7 días** (`MOVIL_DIAS_CORRECCION`) con el permiso de editar/borrar.

| Módulo | Qué se hace en la tableta | Permiso |
| --- | --- | --- |
| Hoja diaria | Consumido por línea, «todo lo pautado», administración Sí/No (hoja de 2 días atrás a 3 adelante) | `alimentacion.editar`, `medicacion.editar` |
| Peso | Registrar y corregir (avisa si ya hay un peso ese día y si sale del umbral) | `peso.crear/editar/borrar` |
| Controles | Control de una instalación con sus parámetros (temperatura, cloro…), marca lo que sale de rango | `controles.*` |
| Actividades y entrenamientos | Sesión con participantes, valoración y evaluación de conductas | `actividades.*`, `entrenamientos.*` |
| Enriquecimiento | Realizada/no, respuesta 1–5, notas | `enriquecimiento.editar` |
| Lesiones | Nueva lesión, seguimiento (con alta), fotos | `fichas_medicas.crear/editar` |
| Observaciones | Observación con fotos | `observaciones.*` (permiso nuevo) |

## Sincronización

- La barra muestra si hay conexión, cuántas anotaciones esperan y la última sincronización.
- Con conexión se envía sola: al guardar, al volver la wifi, al abrir la aplicación y cada
  minuto si hay algo pendiente. Además, con la aplicación cerrada, Chrome Android puede
  enviar la cola en segundo plano cuando vuelve la conexión (Background Sync).
- Cada anotación lleva un identificador único: si la conexión se corta a mitad de envío y
  se reenvía, no se duplica nada.
- **Pendientes** (bandeja): lo que el servidor rechazó (p. ej. un dato no válido) se
  puede corregir o descartar; si otra persona cambió el mismo registro mientras tanto queda
  **en conflicto** y se elige «Mantener lo mío» o «Descartar».
- Los consumos y administraciones enviados aparecen al momento en la hoja diaria web.
- Las fotos se reducen en la tableta (1600 px) y el servidor las vuelve a codificar sin
  metadatos (sin GPS). Se ven en la ficha del individuo (pestaña Observaciones) y en la lesión.

## Gestión y seguridad

- En «Tabletas» se ve cada tableta, su último contacto, quién puede usarla y las últimas
  operaciones recibidas (aplicadas, rechazadas o en conflicto, con el motivo).
- **Tableta perdida**: «Revocar». Deja de poder enviar y descargar. Si aparece, «Volver a
  vincular» genera un código nuevo y lo que tuviera sin enviar se envía entonces.
- El token de la tableta solo se guarda resumido (SHA-256). El PIN nunca viaja ni se
  guarda en claro: la tableta recibe un verificador PBKDF2-SHA256 (210.000 iteraciones)
  para comprobarlo sin conexión; tras 5 fallos bloquea a esa persona 5 minutos. El PIN
  identifica a quien anota; la protección de los datos guardados en la tableta es el
  bloqueo de pantalla de Android.
- La API (`/movil/api/`) se autentica solo con el token del dispositivo (sin cookies) y el
  servidor vuelve a comprobar, operación a operación, persona, permisos, equipo y ventana
  de corrección.

## Ajustes (`.env`)

| Variable | Por defecto | |
| --- | --- | --- |
| `MOVIL_CODIGO_MINUTOS` | 30 | Validez del código de vinculación |
| `MOVIL_DIAS_CORRECCION` | 7 | Días durante los que se puede corregir lo anotado |
| `MOVIL_DIAS_ATRAS` / `MOVIL_DIAS_ADELANTE` | 2 / 3 | Días de hoja diaria y enriquecimiento que se descargan |
| `MOVIL_BLOQUEO_MINUTOS` | 5 | Bloqueo por inactividad |
| `MOVIL_FOTO_MAX_MB` | 6 | Tamaño máximo de una foto recibida |
