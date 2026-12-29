# Despliegue del Monitor SUNAT en el servidor

Portal: `http://100.71.255.53:8732/` (solo por Tailscale). Revision cada 30 minutos.
LiciFast (puerto 8731) no se toca.

## 1. Subir el codigo desde la PC (Git Bash, sin sudo)

En la raiz del proyecto. Cambia `<tu-usuario>` por tu usuario del servidor (no `agente`):

    tar --exclude=__pycache__ --exclude=data --exclude=logs --exclude=images --exclude='*.cifradas' \
        --exclude='*.xlsx' --exclude='*.env' -czf /tmp/sunat-monitor.tar.gz robot servidor
    scp /tmp/sunat-monitor.tar.gz <tu-usuario>@100.71.255.53:

En el servidor:

    rm -rf ~/sunat-subida && mkdir -m 700 ~/sunat-subida
    tar -xzf ~/sunat-monitor.tar.gz -C ~/sunat-subida

Revertir: `rm -rf ~/sunat-subida ~/sunat-monitor.tar.gz`.

## 2. Primera instalacion

    cd ~/sunat-subida/servidor/despliegue
    sudo bash instalar.sh

Hace los bloques 1 a 9 y se detiene en `BLOQUE-10-PENDIENTE`. Pide escribir `SI` antes de tocar el firewall.

## 3. Completar secretos

    sudoedit /etc/sunat-monitor/sunat-monitor.env

Revertir: borrar el valor. No copies este archivo a ningun otro sitio.

## 4. Subir los datos privados

En la PC: genera el cofre (`python robot/cofre.py exportar`; anota la contrasena, va en
`COFRE_PASSWORD`) y copia los dos archivos:

    scp robot/credenciales.cifradas REGISTRO-NOTIFICACIONES-SUNAT.xlsx <tu-usuario>@100.71.255.53:

En el servidor:

    sudo install -o sunatmon -g sunatmon -m 640 ~/credenciales.cifradas /opt/sunat-monitor/data/
    sudo install -o sunatmon -g sunatmon -m 640 ~/REGISTRO-NOTIFICACIONES-SUNAT.xlsx /opt/sunat-monitor/data/
    rm ~/credenciales.cifradas ~/REGISTRO-NOTIFICACIONES-SUNAT.xlsx

Opcional, para conservar la memoria de lo ya visto: subir igual `robot/data/monitor.db`
(con el monitor de la PC cerrado). Sin ella, la primera revision registra todo sin avisar.

Revertir: `sudo rm /opt/sunat-monitor/data/<archivo>`.

## 5. Activar

    cd ~/sunat-subida/servidor/despliegue
    sudo bash instalar.sh

Debe terminar en `BLOQUE-11-OK`. Luego una revision de prueba:

    sudo systemctl start sunat-monitor.service
    sudo tail -n 60 /opt/sunat-monitor/data/logs/robot.log
    journalctl -u sunat-monitor -n 30

Si alguna empresa falla, la unidad queda en `failed` (el robot devuelve 1); el timer sigue funcionando.
Antes de activar, apaga la tarea programada de la PC para no tener dos monitores a la vez.

Revertir: `sudo systemctl disable --now sunat-monitor.timer sunat-monitor-web.service`.

## Que comprueba cada bloque de instalar.sh

| Bloque | Hace y comprueba | Como revertir |
|---|---|---|
| 1 | Codigo presente, python3.14, venv/xvfb/xauth/curl (los instala), zona horaria, puerto 8732 libre | nada |
| 2 | Usuario `sunatmon` sin shell | `sudo userdel sunatmon` |
| 3 | Carpetas y permisos | `desinstalar.sh` |
| 4 | Codigo en `app` (solo lectura); anterior en `app.anterior` | `actualizar.sh --revertir` |
| 5 | venv y librerias | `sudo rm -rf /opt/sunat-monitor/venv` |
| 6 | Chromium y prueba real en Xvfb como `sunatmon` | `sudo rm -rf /opt/sunat-monitor/pw-browsers` |
| 7 | `.env` con secretos vacios, 600 root:sunatmon; no pisa uno existente | `sudo rm /etc/sunat-monitor/sunat-monitor.env` |
| 8 | Unidades systemd, `systemd-analyze verify` | `sudo rm /etc/systemd/system/sunat-monitor*; sudo systemctl daemon-reload` |
| 9 | Regla ufw en tailscale0, con confirmacion | `sudo ufw delete allow in on tailscale0 to any port 8732 proto tcp` |
| 10 | Variables y archivos completos; activa portal y timer | `sudo systemctl disable --now sunat-monitor.timer sunat-monitor-web.service` |
| 11 | Unidades existen, timer programado, portal responde | nada |

## Actualizar

Repite el paso 1 y:

    cd ~/sunat-subida/servidor/despliegue && sudo bash actualizar.sh

Respalda `data` en `/opt/sunat-monitor/respaldos`, cambia el codigo y verifica.
Revertir: `sudo bash actualizar.sh --revertir` (codigo; las librerias quedan en su version nueva).
Si cambia la plantilla de variables, anade las nuevas a mano: el `.env` no se toca.

## Desinstalar

    sudo bash desinstalar.sh

Conserva datos, respaldos, secretos y usuario salvo que escribas `BORRAR DATOS`.

## Portal

La unidad arranca `app:app` desde `app/servidor/portal`. Se puede cambiar con `PORTAL_APP` y
`PORTAL_DIR` en el `.env`. Librerias: la lista de `comun.sh` mas `servidor/portal/requirements.txt`.

El portal no lanza el robot: deja `solicitud.json` y `automatico.json` en la carpeta de datos.
Esos botones solo tienen efecto si la version de `robot.py` desplegada lee esos archivos.
