# Instalar el Monitor SUNAT en el servidor Toshiba

Guía paso a paso. Cada paso dice **qué hace**, **cómo comprobar que salió bien** y
**cómo deshacerlo**.

Lo que ya está probado (29/12/2026) y no hace falta repetir:

- Chromium con pantalla virtual (Xvfb) entra a SUNAT desde el servidor. Sin pantalla,
  SUNAT corta la conexión; con pantalla responde 200.
- Telegram envía desde el servidor.
- El cofre cifrado abre las 11 credenciales.
- Las 11 empresas se leyeron sin un solo fallo, entre 6 y 11 segundos cada una.

Lo que falta es solo dejarlo **permanente**: hoy corre a mano y no sobrevive a un
reinicio.

---

## 0. Antes de empezar

| Requisito | Comprobar |
|---|---|
| Tailscale encendido en la PC | `ping 100.71.255.53` |
| Acceso como `patrick` (tiene `sudo`) | `ssh patrick@100.71.255.53 whoami` |
| Puerto 8732 libre | lo revisa el propio instalador |
| LiciFast no se toca | usa el 8731; el instalador lo respeta |

> El instalador **se puede repetir sin miedo**. La primera pasada deja todo
> preparado y se detiene avisando qué falta; la segunda activa el servicio.

---

## 1. Empaquetar el código (en la PC)

Se empaqueta desde git, así solo viaja lo versionado y con finales de línea de Linux.

```powershell
cd "$env:USERPROFILE\Documents\PATRICK\GRUPO_ZARAGOZA\DESARROLLADOR-TECNOLOGÍA\PROYECTOS_ZARAGOZA\NOTIFICACIONES-SUNAT"
git -c core.autocrlf=false archive --format=tar.gz -o "$env:TEMP\sunat-monitor.tar.gz" HEAD robot servidor
```

**Comprobar:** el archivo pesa unos 350 KB.
**Deshacer:** borrar el `.tar.gz`. No toca el servidor.

---

## 2. Copiar al servidor

Va a la carpeta de `patrick`, **no** a la de `agente`: nunca se ejecuta con `sudo`
un archivo que esté en una carpeta donde el agente puede escribir.

```powershell
scp "$env:TEMP\sunat-monitor.tar.gz" patrick@100.71.255.53:/home/patrick/
```

**Deshacer:** `rm ~/sunat-monitor.tar.gz` en el servidor.

---

## 3. Descomprimir (en el servidor, como `patrick`)

```powershell
ssh patrick@100.71.255.53
```

Ya dentro del servidor:

```bash
mkdir -p ~/sunat-monitor-nuevo && tar -xzf ~/sunat-monitor.tar.gz -C ~/sunat-monitor-nuevo && ls ~/sunat-monitor-nuevo
```

**Comprobar:** tienen que aparecer las carpetas `robot` y `servidor`.
**Deshacer:** `rm -rf ~/sunat-monitor-nuevo`.

---

## 4. Primera pasada del instalador

Prepara el sistema: paquetes, usuario de servicio, carpetas, entorno de Python,
navegador y unidades de systemd. **Todavía no enciende nada**, porque aún faltan
los secretos.

```bash
cd ~/sunat-monitor-nuevo/servidor/despliegue && sudo bash instalar.sh
```

Va imprimiendo `BLOQUE-1-OK`, `BLOQUE-2-OK`… **Se detiene a preguntarte antes de
tocar el firewall** (bloque 9): respondé `s` para abrir el puerto 8732 **solo** en
la interfaz de Tailscale.

Al final debe decir:

```
BLOQUE-10-PENDIENTE. Falta:
  - variable PORTAL_PASSWORD en /etc/sunat-monitor/sunat-monitor.env
  - archivo /opt/sunat-monitor/data/credenciales.cifradas
  ...
```

**Eso es lo esperado, no un error.** Faltan los secretos y los datos.

**Deshacer todo lo hecho hasta aquí:**
```bash
cd ~/sunat-monitor-nuevo/servidor/despliegue && sudo bash desinstalar.sh
```

---

## 5. Completar los secretos

El archivo vive en `/etc/sunat-monitor/sunat-monitor.env`, con permiso 600: solo
`root` lo lee. **Nunca lo pegues en un chat ni lo muestres en pantalla.**

Primero generá el secreto de sesión del portal (sirve para que las sesiones
sobrevivan a un reinicio):

```bash
openssl rand -hex 32
```

Después abrilo y completá los valores:

```bash
sudo nano /etc/sunat-monitor/sunat-monitor.env
```

| Variable | Qué poner |
|---|---|
| `TG_TOKEN` | el token del bot de Telegram |
| `TG_CHAT_ID` | el identificador del grupo |
| `COFRE_PASSWORD` | la contraseña con la que cifraste `credenciales.cifradas` |
| `PORTAL_PASSWORD` | la clave de **la contadora** (solo consulta) |
| `ADMIN_PASSWORD` | **tu** clave (además puede pedir revisión y pausar) |
| `SESSION_SECRET` | lo que imprimió `openssl rand -hex 32` |
| `DATA_DIR` | `/opt/sunat-monitor/data` (ya viene puesto) |
| `HOST` | `100.71.255.53` (ya viene puesto) |
| `PORT` | `8732` (ya viene puesto) |

> `ADMIN_PASSWORD` **no puede ser igual** a `PORTAL_PASSWORD`: el portal lo avisa
> y no distingue los dos papeles. Las opcionales (`INTERVALO_MIN`, `HORAS_SESION`,
> `LIMITE_NOTIFICACIONES`, `COOKIE_SEGURA`) están comentadas al final con su
> valor por defecto; se pueden dejar así.

Guardar en nano: `Ctrl+O`, `Enter`, `Ctrl+X`.

---

## 6. Subir los datos

Dos archivos que **no viajan en el paquete** porque llevan información de las
empresas:

| Archivo | Qué es |
|---|---|
| `REGISTRO-NOTIFICACIONES-SUNAT.xlsx` | la lista de las 11 empresas y el historial |
| `credenciales.cifradas` | el cofre con los usuarios y claves SOL |

Si ya los subiste a `~/proyectos/sunat-monitor/datos/` (para las pruebas),
basta moverlos:

```bash
sudo cp ~/proyectos/sunat-monitor/datos/REGISTRO-NOTIFICACIONES-SUNAT.xlsx ~/proyectos/sunat-monitor/datos/credenciales.cifradas /opt/sunat-monitor/data/
```

Si no, copialos desde la PC:

```powershell
scp "$env:USERPROFILE\Documents\PATRICK\GRUPO_ZARAGOZA\DESARROLLADOR-TECNOLOGÍA\PROYECTOS_ZARAGOZA\NOTIFICACIONES-SUNAT\REGISTRO-NOTIFICACIONES-SUNAT.xlsx" patrick@100.71.255.53:/home/patrick/
```

y luego, en el servidor, `sudo cp ~/REGISTRO-NOTIFICACIONES-SUNAT.xlsx /opt/sunat-monitor/data/`.

El instalador les corrige dueño y permisos solo (640, usuario `sunatmon`).

### Llevar el historial ya acumulado (opcional pero recomendable)

Si querés que arranque sabiendo lo que ya avisó, copiá también la base de las
pruebas, y así no vuelve a anunciar notificaciones viejas:

```bash
sudo cp ~/proyectos/sunat-monitor/datos/monitor.db /opt/sunat-monitor/data/
```

Sin esto igual funciona: la primera vuelta de cada empresa es **silenciosa** y solo
registra, sin avisar.

---

## 7. Segunda pasada del instalador

Ahora sí enciende el portal y el temporizador.

```bash
cd ~/sunat-monitor-nuevo/servidor/despliegue && sudo bash instalar.sh
```

Tiene que terminar con `BLOQUE-10-OK` y `BLOQUE-11-OK`, y mostrar la próxima
ejecución del temporizador.

**Deshacer:**
```bash
sudo systemctl disable --now sunat-monitor.timer sunat-monitor-web.service
```

---

## 8. Comprobar que quedó vivo

```bash
systemctl list-timers sunat-monitor.timer --no-pager
```

```bash
curl -s http://100.71.255.53:8732/api/salud
```

```bash
sudo systemctl start sunat-monitor.service && sleep 90 && sudo journalctl -u sunat-monitor -n 25 --no-pager
```

Y desde la PC, en el navegador: **http://100.71.255.53:8732/**
(solo funciona con Tailscale encendido).

Comprobación de que el aislamiento sirve: desde un celular **sin** Tailscale, en
la red de casa, esa dirección **no** debe abrir.

---

## 9. Cómo funciona una vez instalado

El temporizador **despierta cada 5 minutos**, pero no revisa en cada despertar:

| Situación | Qué hace |
|---|---|
| Pasaron 30 minutos | revisa las 11 empresas |
| Pulsaste «Revisar ahora» en el portal | revisa aunque no toque |
| El automático está en pausa y nadie pidió nada | sale en milisegundos |

Un despertar en vacío **no abre el navegador**: solo lee dos archivos pequeños.
Por eso el botón del portal responde en pocos minutos sin que la web tenga permiso
para ejecutar procesos.

La contadora entra al portal con `PORTAL_PASSWORD` y solo consulta. Con
`ADMIN_PASSWORD` aparece además la pestaña **Acciones**.

---

## 10. Operación diaria

| Para qué | Comando |
|---|---|
| Ver si está sano | `systemctl is-active sunat-monitor.timer sunat-monitor-web` |
| Ver la última revisión | `sudo journalctl -u sunat-monitor -n 30 --no-pager` |
| Forzar una revisión | `sudo systemctl start sunat-monitor.service` |
| Ver el portal | `sudo journalctl -u sunat-monitor-web -n 30 --no-pager` |
| Actualizar el código | repetir pasos 1–3 y `sudo bash actualizar.sh` |

`actualizar.sh` hace **respaldo antes de tocar nada** y deja la versión previa en
`app.anterior`, así se puede volver atrás.

---

## 11. Si algo falla

| Síntoma | Causa probable | Qué mirar |
|---|---|---|
| `BLOQUE-10-PENDIENTE` otra vez | falta una variable o un archivo | la lista que imprime dice cuál |
| El portal no abre | Tailscale apagado, o el servicio caído | `sudo journalctl -u sunat-monitor-web -n 50` |
| `ERR_CONNECTION_RESET` en el registro | el navegador corrió sin pantalla | que el `ExecStart` tenga `xvfb-run` |
| «no pude verificar» en varias empresas | SUNAT lento o caído | se reintenta solo en la próxima vuelta |
| No llega nada por Telegram | token o grupo mal | `sudo -u sunatmon ... robot.py --prueba-telegram` |

El servicio **no** se marca como fallido porque una empresa no cargue: eso es
normal y se reintenta. El código de error queda reservado para «no pude ni
empezar», así `systemctl --failed` sigue sirviendo para detectar problemas de
verdad.

---

## 12. Desinstalar

```bash
cd ~/sunat-monitor-nuevo/servidor/despliegue && sudo bash desinstalar.sh
```

Quita unidades, código, entorno de Python, navegador y la regla del firewall.
**Conserva** los datos, los respaldos, los secretos y el usuario `sunatmon`;
borrarlos es un paso aparte que el guion pide confirmar, porque es permanente.

No toca LiciFast ni los paquetes del sistema.
