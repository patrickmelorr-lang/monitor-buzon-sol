# Portal web del Monitor de Notificaciones SUNAT

Reemplaza al panel de escritorio (`robot/panel.py`) ahora que el monitor corre en un
servidor Ubuntu sin escritorio. Lo usan dos personas: la contadora (consulta) y el
administrador (consulta + dos acciones).

## Qué hace y qué no hace

| Hace | No hace |
|---|---|
| Lee `monitor.db` en **solo lectura** | Escribir en la base: eso es del robot |
| Deja una orden en `solicitud.json` | Ejecutar el robot, abrir Chromium, tocar las claves SOL |
| Enciende o apaga la revisión automática (`automatico.json`) | Guardar usuarios, correos ni credenciales |

«Revisar ahora» no lanza nada: escribe la petición y el *timer* de systemd la recoge en
su próximo tic. Así nunca hay dos revisiones pisándose, y el portal puede correr como un
usuario sin permisos sobre el robot.

## Archivos

```
servidor/portal/
├── app.py                   rutas y arranque
├── ajustes.py               variables de entorno
├── datos.py                 lectura de monitor.db (solo lectura)
├── senales.py               solicitud.json y automatico.json (lo único que se escribe)
├── seguridad.py             contraseña, papeles y cookie de sesión
├── crear_base_de_prueba.py  base de mentira para probar en local
├── requirements.txt
├── plantillas/              base · login · panel · notificaciones · acciones · error
└── estaticos/estilo.css     CSS propio, sin frameworks ni CDNs
```

## Variables de entorno

| Variable | Obligatoria | Por omisión | Para qué |
|---|---|---|---|
| `DATA_DIR` | recomendada | `robot/data` del repositorio | Carpeta donde vive `monitor.db` |
| `PORTAL_PASSWORD` | **sí** | — | Contraseña de consulta (la contadora) |
| `ADMIN_PASSWORD` | no | — | Contraseña de administrador. Sin ella nadie ve «Acciones» |
| `SESSION_SECRET` | **sí en el servidor** | una al azar | Firma la cookie. Si falta, cada reinicio cierra las sesiones |
| `HOST` | no | `127.0.0.1` | Escuchar solo en local; se publica con nginx delante |
| `PORT` | no | `8732` | Puerto |
| `INTERVALO_MIN` | no | `30` | Cada cuánto corre el *timer*; solo sirve para estimar la próxima vuelta |
| `COOKIE_SEGURA` | no | `no` | `si` cuando se sirva por HTTPS |
| `HORAS_SESION` | no | `12` | Cuánto dura la sesión |
| `LIMITE_NOTIFICACIONES` | no | `300` | Filas como máximo en la tabla |

`ADMIN_PASSWORD` no puede ser igual a `PORTAL_PASSWORD`: el portal lo avisa en la
pantalla de entrada.

## Probar en local (Windows o Linux)

```bash
cd servidor/portal
python -m venv .venv
.venv/Scripts/activate          # Linux/macOS:  source .venv/bin/activate
pip install -r requirements.txt

# 1) una base de mentira, con datos inventados (RUC que empiezan por 99)
python crear_base_de_prueba.py ../../.pruebas-portal

# 2) el portal contra esa base
DATA_DIR=../../.pruebas-portal PORTAL_PASSWORD=lectora ADMIN_PASSWORD=jefe \
SESSION_SECRET=cualquier-cosa-larga python app.py
```

En PowerShell las variables van antes, una por línea:

```powershell
$env:DATA_DIR = "..\..\.pruebas-portal"
$env:PORTAL_PASSWORD = "lectora"
$env:ADMIN_PASSWORD  = "jefe"
$env:SESSION_SECRET  = "cualquier-cosa-larga"
python app.py
```

Abrir <http://127.0.0.1:8732>. Con `lectora` se ve el panel y las notificaciones; con
`jefe` aparece además la pestaña **Acciones**.

Importante: hay que arrancar **desde la carpeta `servidor/portal`**, porque los módulos
se importan por su nombre (`import datos`). Con uvicorn directamente:

```bash
cd servidor/portal
uvicorn app:app --host 127.0.0.1 --port 8732
```

La base de prueba se puede borrar entera; no toca nada del robot.

## Pantallas

- **Panel** (`/`) — última y próxima revisión, cuatro cifras de resumen y la tabla de
  empresas: alias, RUC con solo los 4 últimos dígitos, estado de la última revisión,
  cuántas había en el buzón, cuántas nuevas y la hora. Arriba van las que tienen
  novedades o alguna falla.
- **Notificaciones** (`/notificaciones`) — prioridad, empresa, fecha de depósito, tipo,
  número y cuándo se detectó, con filtro por empresa y por prioridad.
- **Acciones** (`/acciones`, solo administrador) — «Revisar ahora» y el interruptor de
  la revisión automática.
- **`/api/salud`** — única ruta sin sesión. Devuelve 200 si la base se lee y 503 si no.
  No revela ningún dato de las empresas; sirve para vigilar el servicio.

## En el servidor (resumen)

- Escuchar en `127.0.0.1:8732` y publicar con nginx y TLS; con TLS, `COOKIE_SEGURA=si`.
- Las variables van en un `EnvironmentFile=` que solo lea el usuario del servicio
  (`chmod 600`). Ninguna contraseña entra al repositorio.
- El usuario del portal necesita **lectura** sobre `DATA_DIR/monitor.db` (y sobre
  `monitor.db-wal` y `-shm`, que SQLite crea al lado) y **escritura** solo sobre la
  carpeta, para los dos archivos de señal.
- `SESSION_SECRET` se genera una vez: `python -c "import secrets; print(secrets.token_urlsafe(32))"`.

## Lo que falta del lado del robot

El portal deja la orden escrita; el robot todavía tiene que leerla:

1. Al arrancar, mirar `DATA_DIR/automatico.json`; si `activo` es `false`, salir sin
   revisar. Si el archivo no existe, se considera activo.
2. Al arrancar, mirar `DATA_DIR/solicitud.json`; si hay una petición sin atender,
   revisar aunque sea fuera de hora y luego borrar el archivo (o rellenar `atendido`
   con la fecha, que es lo que el portal muestra como «ya atendida»).
