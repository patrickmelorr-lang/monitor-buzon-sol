"""Rutas y constantes del monitor de Buzón SOL.

Las rutas se pueden mover con variables de entorno. Hace falta en el servidor: el
servicio corre con un usuario que **no puede escribir en la carpeta del código** (está
montada como solo lectura, a propósito), así que los datos viven aparte.

    DATA_DIR  dónde van la base, el estado y el Excel   (por defecto: robot/data)
    LOG_DIR   dónde van los registros                   (por defecto: robot/logs)
    COFRE     ruta del archivo de credenciales cifradas (por defecto: robot/)
"""

from __future__ import annotations
import os
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent          # carpeta NOTIFICACIONES-SUNAT
ROBOT = Path(__file__).resolve().parent

DIR_DATOS = Path(os.environ.get("DATA_DIR") or (ROBOT / "data"))
DIR_LOGS = Path(os.environ.get("LOG_DIR") or (ROBOT / "logs"))

EXCEL_CLAVES = RAIZ / "CLAVE SOL.xlsx"                  # solo se lee en la migración
# En el servidor el Excel viaja a la carpeta de datos; en la PC sigue junto al proyecto.
EXCEL_REGISTRO = (DIR_DATOS / "REGISTRO-NOTIFICACIONES-SUNAT.xlsx"
                  if os.environ.get("DATA_DIR")
                  else RAIZ / "REGISTRO-NOTIFICACIONES-SUNAT.xlsx")
ESTADO_VISTOS = DIR_DATOS / "vistos.json"               # respaldo del anti-duplicados
RUTA_COFRE = Path(os.environ.get("COFRE") or (ROBOT / "credenciales.cifradas"))

# Administrador de Credenciales de Windows (keyring)
KR_SERVICIO_SOL = "sunat-sol"                           # usuario = RUC, secreto = "USUARIO|CLAVE"
KR_SERVICIO_TG = "sunat-monitor-telegram"               # claves: "token", "chat_id"
KR_SERVICIO_CORREO = "sunat-monitor-correo"             # usuario = email, secreto = app password

# --- Propuesta A: lectura del correo de alerta de SUNAT ---
CORREO_IMAP = "imap.gmail.com"                           # Gmail; para Outlook: outlook.office365.com
CORREO_PUERTO = 993
# Filtro por remitente. SUNAT manda desde el dominio sunat.gob.pe; el buzón concreto se CONFIRMA
# con un correo real (ver LEEME: "Propuesta A"). Dejar el dominio es seguro: no perdemos correos.
REMITENTES_SUNAT = ["sunat.gob.pe"]
CORREO_DIAS_ATRAS = 3                                     # al arrancar, cuántos días mirar hacia atrás

URL_MENU = "https://e-menu.sunat.gob.pe/cl-ti-itmenu/MenuInternet.htm"
URL_BUZON = URL_MENU + "?pestana=*&agrupacion=*&exe=buzon"

# Entrada de login CON "state" (la de LINKS.txt). Es importante: si se entra por MenuInternet.htm
# pelado, SUNAT devuelve a api-seguridad.sunat.gob.pe/?state=&code=... y se queda en la pantalla
# "Bienvenidos a SUNAT" sin seguir al menú. El state le dice a dónde continuar (buzón).
URL_LOGIN = (
    "https://api-seguridad.sunat.gob.pe/v1/clientessol/4f3b88b3-d9d6-402a-b85d-6a0bc857746a"
    "/oauth2/loginMenuSol?originalUrl=https://e-menu.sunat.gob.pe/cl-ti-itmenu/"
    "AutenticaMenuInternet.htm&state=rO0ABXNyABFqYXZhLnV0aWwuSGFzaE1hcAUH2sHDFmDRAwACRgAKbG9hZEZhY3R"
    "vckkACXRocmVzaG9sZHhwP0AAAAAAAAx3CAAAABAAAAADdAAEZXhlY3B0AAZwYXJhbXN0AEsqJiomL2NsLXRpLWl0bWVudS"
    "9NZW51SW50ZXJuZXQuaHRtJmI2NGQyNmE4YjVhZjA5MTkyM2IyM2I2NDA3YTFjMWRiNDFlNzMzYTZ0AANleGV0AAVidXpvbng="
)

TIMEOUT_MS = 45_000
PAUSA_ENTRE_EMPRESAS_S = 20                             # no golpear a SUNAT con logins seguidos
# Si una lectura no se puede verificar contra el contador de SUNAT, se reintenta en el acto
# con más paciencia (x1, x2, x3). Casi siempre es que la página tardó más de lo previsto.
MAX_INTENTOS = 2
PAUSA_REINTENTO_S = 5
# Corte de circuito: tras N empresas seguidas con falla de transporte, se abandona la
# vuelta y se manda UN solo aviso. Evita 11 mensajes idénticos cuando SUNAT está caído.
CORTE_CIRCUITO = 3
# Cada cuánto toca una vuelta completa. El temporizador puede despertar más seguido
# (para atender el botón del portal); el robot decide aquí si de verdad le toca.
INTERVALO_MIN = int(os.environ.get("INTERVALO_MIN") or 30)
HORA_LATIDO = 8                                         # resumen diario "sigo vivo" desde las 08:00
