-- =============================================================================
--  Roles de PostgreSQL con el mínimo privilegio (auditoría A3).
--
--  Idempotente: se puede ejecutar en una base nueva o en una ya en producción tantas
--  veces como haga falta. Lo ejecuta el SUPERUSUARIO por el socket local del contenedor
--  (scripts/roles-bd.sh, o docker/postgres/10-roles.sh la primera vez que se crea la base).
--
--  Roles:
--    superusuario   el POSTGRES_USER de la imagen. Solo administración, solo por el socket
--                   local del contenedor (pg_hba rechaza cualquier conexión TCP suya).
--    :propietario   NOLOGIN. Dueño del esquema public y de todas las tablas. Nadie entra
--                   con él: se llega a él con SET ROLE.
--    :migrador      LOGIN. Solo lo usa el servicio «migrar» (migrate + privilegios_bd).
--                   Miembro de :propietario y con «SET role» por defecto, así que lo que
--                   crea (tablas, índices) queda a nombre de :propietario.
--    :app           LOGIN. El de web y tareas: SELECT/INSERT/UPDATE/DELETE sobre las tablas
--                   y nada más (ni DDL, ni TRUNCATE, ni crear objetos). En las tablas de
--                   solo inserción (auditoría, aceptaciones...) el comando privilegios_bd le
--                   quita UPDATE/DELETE después de cada migración.
--    :lectura       LOGIN solo por el socket local (pg_hba no lo deja entrar por TCP).
--                   pg_read_all_data: para copias (pg_dump) y consultas de diagnóstico.
--    :openbao_admin (si existe) deja de ser SUPERUSER: CREATEROLE con ADMIN OPTION sobre
--                   :app y :migrador, lo justo para rotar sus contraseñas.
--
--  Variables (psql -v): db propietario app migrador lectura
--  Entorno: ROLES_APP_CLAVE, ROLES_MIGRADOR_CLAVE (vacías = no se cambia la contraseña)
--                       extensiones (lista separada por comas, p. ej. «pg_trgm»)
--                       openbao_admin (vacío si no hay OpenBao)
-- =============================================================================
\set ON_ERROR_STOP on
SET client_min_messages = warning;

-- Los nombres se validan antes de nada: van en identificadores y en pg_hba.
SELECT bool_and(r ~ '^[a-z_][a-z0-9_]{1,62}$') AS nombres_ok
  FROM unnest(ARRAY[:'propietario', :'app', :'migrador', :'lectura']) AS r \gset
\if :nombres_ok
\else
\echo ERROR: los nombres de rol solo pueden llevar minúsculas, cifras y «_».
SELECT 1 / 0 AS nombre_de_rol_no_valido;
\endif

BEGIN;

-- 1. Roles --------------------------------------------------------------------
SELECT format('CREATE ROLE %I NOLOGIN', r) FROM unnest(ARRAY[:'propietario', :'app', :'migrador', :'lectura']) AS r
 WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) \gexec

ALTER ROLE :"propietario" NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
ALTER ROLE :"app"         LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT;
ALTER ROLE :"migrador"    LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS INHERIT;
ALTER ROLE :"lectura"     LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS INHERIT;

-- Las contraseñas llegan por variables de entorno (no en la línea de órdenes, que se ve
-- con «ps»): ROLES_APP_CLAVE y ROLES_MIGRADOR_CLAVE. Vacías = no se cambian.
\getenv app_clave ROLES_APP_CLAVE
\getenv migrador_clave ROLES_MIGRADOR_CLAVE
\if :{?app_clave}
\else
\set app_clave ''
\endif
\if :{?migrador_clave}
\else
\set migrador_clave ''
\endif
SELECT :'app_clave' <> '' AS con_clave_app, :'migrador_clave' <> '' AS con_clave_migrador \gset
\if :con_clave_app
ALTER ROLE :"app" PASSWORD :'app_clave';
\endif
\if :con_clave_migrador
ALTER ROLE :"migrador" PASSWORD :'migrador_clave';
\endif

-- El migrador actúa siempre como propietario: lo que crea es del propietario, no suyo.
GRANT :"propietario" TO :"migrador" WITH INHERIT TRUE, SET TRUE;
ALTER ROLE :"migrador" SET role = :'propietario';
-- Lectura de todas las tablas para copias y diagnóstico (rol predefinido de PG14+).
GRANT pg_read_all_data TO :"lectura" WITH INHERIT TRUE;
ALTER ROLE :"lectura" SET default_transaction_read_only = on;

-- Límites del rol de la aplicación (holgados respecto al pool de web + tareas).
ALTER ROLE :"app" CONNECTION LIMIT 60;
ALTER ROLE :"migrador" CONNECTION LIMIT 5;
ALTER ROLE :"lectura" CONNECTION LIMIT 5;

-- 2. Base de datos ------------------------------------------------------------
REVOKE ALL ON DATABASE :"db" FROM PUBLIC;
GRANT CONNECT, TEMPORARY ON DATABASE :"db" TO :"app", :"migrador", :"lectura";

-- Extensiones que la aplicación necesita (CREATE EXTENSION exige privilegios que el
-- migrador no tiene; Django solo las crea si no existen, así que basta con tenerlas).
SELECT format('CREATE EXTENSION IF NOT EXISTS %I SCHEMA public', e)
  FROM unnest(string_to_array(:'extensiones', ',')) AS e WHERE trim(e) <> '' \gexec

-- 3. Esquema y dueño de los objetos ------------------------------------------
ALTER SCHEMA public OWNER TO :"propietario";
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO :"app", :"lectura";

-- Tablas, vistas y secuencias sueltas de public que aún sean de otro rol (en una base
-- creada antes de este cambio, todo era del superusuario). Se excluyen los objetos que
-- pertenecen a extensiones. Las secuencias de columnas identity/serial cambian con su tabla.
SELECT format('ALTER %s %s OWNER TO %I',
              CASE c.relkind WHEN 'S' THEN 'SEQUENCE' WHEN 'v' THEN 'VIEW'
                             WHEN 'm' THEN 'MATERIALIZED VIEW' ELSE 'TABLE' END,
              c.oid::regclass, :'propietario')
  FROM pg_class c
  JOIN pg_namespace n ON n.oid = c.relnamespace AND n.nspname = 'public'
 WHERE c.relkind IN ('r', 'p', 'v', 'm', 'S', 'f')
   AND c.relowner <> (SELECT oid FROM pg_roles WHERE rolname = :'propietario')
   AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.classid = 'pg_class'::regclass
                     AND d.objid = c.oid AND d.deptype IN ('e', 'a', 'i'))
 ORDER BY c.relkind = 'S', c.oid \gexec

-- 4. Privilegios de la aplicación ---------------------------------------------
-- Sobre las tablas que ya existen los concede (y quita los de las tablas de solo
-- inserción) el comando «manage.py privilegios_bd», que el servicio «migrar» ejecuta
-- después de cada migrate: así una tabla inmutable nunca queda con UPDATE/DELETE.
-- Aquí solo los privilegios por defecto de lo que cree el propietario a partir de ahora.
ALTER DEFAULT PRIVILEGES FOR ROLE :"propietario" IN SCHEMA public
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO :"app";
ALTER DEFAULT PRIVILEGES FOR ROLE :"propietario" IN SCHEMA public
  GRANT USAGE, SELECT ON SEQUENCES TO :"app";

-- 5. OpenBao: de superusuario a «solo puede cambiar contraseñas de app y migrador» ----
SELECT :'openbao_admin' <> '' AND EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'openbao_admin') AS con_openbao \gset
\if :con_openbao
ALTER ROLE :"openbao_admin" NOSUPERUSER CREATEROLE NOCREATEDB NOREPLICATION NOBYPASSRLS;
GRANT :"app" TO :"openbao_admin" WITH ADMIN TRUE, INHERIT FALSE, SET FALSE;
GRANT :"migrador" TO :"openbao_admin" WITH ADMIN TRUE, INHERIT FALSE, SET FALSE;
GRANT CONNECT ON DATABASE :"db" TO :"openbao_admin";
\endif

COMMIT;

\echo Roles y privilegios aplicados.
