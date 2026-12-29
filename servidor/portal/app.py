"""Portal web del Monitor de Notificaciones SUNAT — Grupo Zaragoza.

Reemplaza al panel de escritorio (robot/panel.py) ahora que el monitor corre en un
servidor Ubuntu sin escritorio. Mismas pantallas y el mismo vocabulario, pero servidas
por HTTP para que se abran igual desde el celular.

Arranque:
    uvicorn app:app --host 127.0.0.1 --port 8732
    (o:  python app.py,  que lee HOST y PORT del entorno)

Lo que este proceso NO hace, a propósito: escribir en la base, lanzar el robot, tocar
Chromium o leer las credenciales SOL. Ver `senales.py`.
"""
from __future__ import annotations

from pathlib import Path

import uvicorn
from fastapi import Depends, FastAPI, Form, Request, status
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.sessions import SessionMiddleware

import ajustes
import datos
import seguridad
import senales

AQUI = Path(__file__).resolve().parent

app = FastAPI(title=ajustes.MARCA["titulo"], docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(
    SessionMiddleware,
    secret_key=ajustes.SESSION_SECRET,
    session_cookie="monitor_sunat",
    max_age=ajustes.HORAS_SESION * 3600,
    same_site="lax",
    https_only=ajustes.COOKIE_SEGURA,
)
app.mount("/estaticos", StaticFiles(directory=AQUI / "estaticos"), name="estaticos")

plantillas = Jinja2Templates(directory=str(AQUI / "plantillas"))
plantillas.env.globals["marca"] = ajustes.MARCA


@app.middleware("http")
async def cabeceras_prudentes(peticion: Request, siguiente):
    """Nada de terceros: el portal sirve su propio CSS y ninguna otra cosa."""
    respuesta = await siguiente(peticion)
    respuesta.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'none'; "
        "form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
    respuesta.headers.setdefault("X-Content-Type-Options", "nosniff")
    respuesta.headers.setdefault("Referrer-Policy", "same-origin")
    return respuesta


@app.exception_handler(seguridad.NecesitaEntrar)
async def sin_sesion(_peticion: Request, exc: seguridad.NecesitaEntrar):
    return seguridad.a_login(exc.destino)


@app.exception_handler(StarletteHTTPException)
async def error_http(peticion: Request, exc: StarletteHTTPException):
    """Un 403 o un 404 en pantalla tienen que leerse como una frase, no como un JSON."""
    if peticion.headers.get("accept", "").find("text/html") < 0:
        return JSONResponse({"error": exc.detail}, status_code=exc.status_code)
    return plantillas.TemplateResponse(peticion, "error.html", {
        "request": peticion,
        "papel": seguridad.papel_sesion(peticion),
        "es_admin": seguridad.papel_sesion(peticion) == seguridad.ADMINISTRADOR,
        "aviso_base": None,
        "codigo": exc.status_code,
        "detalle": exc.detail,
    }, status_code=exc.status_code)


def _pagina(peticion: Request, plantilla: str, papel: str, **extra) -> HTMLResponse:
    contexto = {
        "request": peticion,
        "papel": papel,
        "es_admin": papel == seguridad.ADMINISTRADOR,
        "aviso_base": None if datos.estado_base()["legible"] else (
            "El robot todavía no ha creado la base de datos, o no se puede leer. "
            f"Se esperaba en {ajustes.BASE}."),
    }
    contexto.update(extra)
    return plantillas.TemplateResponse(peticion, plantilla, contexto)


# ─────────────────────────────── entrada ───────────────────────────────
@app.get("/login", response_class=HTMLResponse)
def formulario_login(peticion: Request, destino: str = "/", error: str = ""):
    if seguridad.papel_sesion(peticion):
        return RedirectResponse("/", status_code=status.HTTP_303_SEE_OTHER)
    return plantillas.TemplateResponse(peticion, "login.html", {
        "request": peticion, "destino": destino, "error": error,
        "sin_configurar": ajustes.configuracion_valida(),
    })


@app.post("/login")
def entrar(peticion: Request, clave: str = Form(""), destino: str = Form("/")):
    espera = seguridad.bloqueado(peticion)
    if espera:
        return plantillas.TemplateResponse(peticion, "login.html", {
            "request": peticion, "destino": destino,
            "error": f"Demasiados intentos fallidos. Vuelva a probar en {espera} segundos.",
            "sin_configurar": [],
        }, status_code=status.HTTP_429_TOO_MANY_REQUESTS)

    papel = seguridad.papel_de(clave)
    if not papel:
        seguridad.anotar_fallo(peticion)
        return plantillas.TemplateResponse(peticion, "login.html", {
            "request": peticion, "destino": destino,
            "error": "Contraseña incorrecta.", "sin_configurar": [],
        }, status_code=status.HTTP_401_UNAUTHORIZED)

    seguridad.limpiar_fallos(peticion)
    seguridad.abrir_sesion(peticion, papel)
    seguro = destino if destino.startswith("/") and not destino.startswith("//") else "/"
    return RedirectResponse(seguro, status_code=status.HTTP_303_SEE_OTHER)


@app.get("/salir")
def salir(peticion: Request):
    seguridad.cerrar_sesion(peticion)
    return RedirectResponse("/login", status_code=status.HTTP_303_SEE_OTHER)


# ─────────────────────────────── pantallas ───────────────────────────────
@app.get("/", response_class=HTMLResponse)
def panel(peticion: Request, papel: str = Depends(seguridad.exigir_sesion)):
    if not datos.estado_base()["legible"]:
        return _pagina(peticion, "panel.html", papel, empresas=[], resumen=None,
                       proxima="sin datos", automatico=senales.automatico_activo(),
                       solicitud=senales.solicitud())
    resumen = datos.resumen()
    automatico = senales.automatico_activo()
    return _pagina(
        peticion, "panel.html", papel,
        empresas=datos.empresas(),
        resumen=resumen,
        automatico=automatico,
        proxima=datos.proxima_vuelta(resumen["ultima_vuelta"], automatico),
        solicitud=senales.solicitud(),
        intervalo=ajustes.INTERVALO_MIN,
    )


@app.get("/notificaciones", response_class=HTMLResponse)
def ver_notificaciones(peticion: Request, empresa: str = "", prioridad: str = "",
                       papel: str = Depends(seguridad.exigir_sesion)):
    if not datos.estado_base()["legible"]:
        return _pagina(peticion, "notificaciones.html", papel, filas=[], empresas=[],
                       empresa=empresa, prioridad=prioridad)
    # Se validan los filtros contra lo que existe: así la URL no decide la consulta.
    empresas = datos.empresas_para_filtro()
    if empresa and empresa not in {e["ruc"] for e in empresas}:
        empresa = ""
    if prioridad.upper() not in ("ALTA", "MEDIA", "BAJA"):
        prioridad = ""
    return _pagina(
        peticion, "notificaciones.html", papel,
        filas=datos.notificaciones(empresa, prioridad),
        empresas=empresas,
        empresa=empresa,
        prioridad=prioridad.upper(),
    )


@app.get("/acciones", response_class=HTMLResponse)
def acciones(peticion: Request, hecho: str = "",
             papel: str = Depends(seguridad.exigir_administrador)):
    return _pagina(peticion, "acciones.html", papel,
                   automatico=senales.detalle_automatico(),
                   solicitud=senales.solicitud(),
                   intervalo=ajustes.INTERVALO_MIN,
                   hecho=hecho)


@app.post("/acciones/revisar")
def pedir_revision(peticion: Request, papel: str = Depends(seguridad.exigir_administrador)):
    senales.pedir_revision(papel)
    # Redirección tras POST: si recarga la página no vuelve a pedir la revisión.
    return RedirectResponse("/acciones?hecho=solicitada", status_code=status.HTTP_303_SEE_OTHER)


@app.post("/acciones/automatico")
def cambiar_automatico(peticion: Request, activo: str = Form("no"),
                       papel: str = Depends(seguridad.exigir_administrador)):
    encender = activo.lower() in ("1", "si", "sí", "true", "on")
    senales.fijar_automatico(encender, papel)
    return RedirectResponse(f"/acciones?hecho={'activada' if encender else 'desactivada'}",
                            status_code=status.HTTP_303_SEE_OTHER)


# ─────────────────────────────── salud ───────────────────────────────
@app.get("/api/salud")
def salud():
    """Única ruta sin sesión. Para el `systemd`/nginx/uptime: no revela ningún dato."""
    base = datos.estado_base()
    cuerpo = {
        "estado": "ok" if base["legible"] else "sin-base",
        "base_legible": base["legible"],
        "automatico": senales.automatico_activo(),
        "revision_pendiente": senales.solicitud().get("pendiente", False),
        "configuracion": "ok" if not ajustes.configuracion_valida() else "incompleta",
    }
    if base["legible"]:
        ultima = datos.ultima_vuelta()
        cuerpo["ultima_vuelta"] = ultima.isoformat(timespec="seconds") if ultima else None
    return JSONResponse(cuerpo, status_code=200 if base["legible"] else 503)


if __name__ == "__main__":
    for falla in ajustes.configuracion_valida():
        print(f"[portal] AVISO: {falla}", flush=True)
    if ajustes.SECRETO_EFIMERO:
        print("[portal] AVISO: sin SESSION_SECRET; las sesiones caducan al reiniciar.",
              flush=True)
    uvicorn.run(app, host=ajustes.HOST, port=ajustes.PORT, log_level="info")
