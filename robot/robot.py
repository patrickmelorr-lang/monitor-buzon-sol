"""Monitor del Buzón SOL SUNAT → Telegram + Excel.

    python robot.py                      # revisa las empresas con MONITOREAR = SÍ
    python robot.py --ruc 20XXXXXXXXX    # solo una empresa
    python robot.py --explorar --ruc ... # navegador visible + capturas/HTML en logs/ (para ajustar)
    python robot.py --silencioso         # registra todo sin mandar Telegram
    python robot.py --prueba-telegram    # manda un mensaje de prueba

La primera vez que se revisa un RUC, todo lo que hay en su buzón se registra SIN alertar
(carga inicial). Desde la segunda vuelta, solo lo nuevo genera mensaje.
"""

from __future__ import annotations
import argparse
import sys
import time
from datetime import datetime

from playwright.sync_api import sync_playwright

import config
import credenciales
import registro
import reglas
import senales
import sunat
import telegram

# SESION_ACTIVA y TIMEOUT son pasajeros y se resuelven solos en la próxima vuelta.
# SIN_CONFIRMAR sí se avisa: significa que no pudimos verificar ese buzón y alguien
# debería mirarlo. Callarlo sería justo el falso "todo bien" que queremos evitar.
AVISAR_FALLA = {"LOGIN_FALLIDO", "CAPTCHA", "CAMBIO_PAGINA", "ERROR", "SIN_CONFIRMAR"}
# Estados que mejoran con más paciencia: vale la pena reintentar en el acto.
REINTENTAR = {"SIN_CONFIRMAR", "TIMEOUT", "CAMBIO_PAGINA", "ERROR"}
# Fallas que apuntan a SUNAT o a la red, no a una empresa en particular. Si se repiten,
# el problema es general y no tiene sentido seguir castigando al portal.
FALLA_TRANSPORTE = {"SIN_CONFIRMAR", "TIMEOUT", "CAMBIO_PAGINA", "ERROR"}


def _prog(*campos) -> None:
    """Línea de progreso que lee el panel para pintar la tabla en vivo.
    Empieza con @@ para distinguirla del texto técnico."""
    print("@@" + "|".join(str(c).replace("|", "/") for c in campos), flush=True)


def lanzar(pw, visible: bool):
    """Abre el navegador.

    SUNAT corta la conexión (ERR_CONNECTION_RESET) de los navegadores sin pantalla.
    Probado en el servidor el 29/12: sin pantalla falla siempre, con pantalla responde
    200 tres de tres veces. Por eso el modo "visible" no es un lujo, es el requisito.

    En Windows hay escritorio. En el servidor Linux no, y la pantalla la pone Xvfb
    (el servicio arranca con `xvfb-run`): el navegador NO finge tener pantalla,
    realmente la tiene, solo que nadie la mira.
    """
    if sys.platform.startswith("linux"):
        return pw.chromium.launch(headless=not visible)     # Chromium propio + Xvfb
    try:
        return pw.chromium.launch(channel="chrome", headless=not visible)   # Chrome instalado
    except Exception:
        return pw.chromium.launch(headless=not visible)                     # Chromium de Playwright


def procesar(empresa: dict, res: sunat.Resultado, estado: dict, silencioso: bool,
             filas: list, marcar_inicial: bool = True) -> int:
    """Registra/alerta lo nuevo de una empresa. Devuelve cuántas notificaciones nuevas hubo.

    marcar_inicial: solo se da por cerrada la carga inicial del RUC si la lectura fue
    verificada. Si el primer vistazo quedó incompleto y lo diéramos por bueno, el resto
    del historial se tomaría como "nuevo" más adelante y llenaría Telegram de avisos viejos.
    """
    primera_vez = empresa["ruc"] not in estado["rucs"]
    callar = silencioso or primera_vez
    nuevas = 0
    for it in reversed(res.items):                       # SUNAT lista lo más nuevo arriba → avisar en orden
        nid = registro.hacer_id(empresa["ruc"], it["fecha_txt"], it["asunto"])
        if nid in estado["ids"]:
            continue
        tipo, num = reglas.tipo_y_numero(it["asunto"])
        n = {**it, "id": nid, "tipo": tipo, "numero": num,
             "prioridad": reglas.prioridad(it["etiqueta"], it["asunto"]), "silenciosa": callar}
        # Ya no se avisa una por una: se registra y, al cerrar la vuelta, sale UN mensaje
        # con cuántas hay. Solo entonces se dan por avisadas. Las de la carga inicial se
        # marcan vistas en el acto, porque callarlas es intencional.
        if callar:
            estado["ids"].add(nid)
        filas.append(registro.fila_notificacion(n, empresa, False))
        if not registro.ALMACEN_OK:
            # La base no guardó. Se recuerda en el archivo de respaldo para no volver a
            # avisar lo mismo en cada vuelta; se pierde el reintento si Telegram falla,
            # pero repetir sin fin es peor.
            estado["ids"].add(nid)
        _prog("NOTIF", empresa["alias"], n["fecha_txt"], n["tipo"] or "Notificación",
              n["numero"], n["prioridad"], "silenciosa" if callar else "avisada", n["asunto"])
        nuevas += 1
    if marcar_inicial:
        estado["rucs"].add(empresa["ruc"])
    registro.guardar_estado(estado)                       # tras cada empresa: a prueba de cortes
    if callar and nuevas:
        print(f"   carga inicial silenciosa: {nuevas} registradas sin alerta")
    return nuevas


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ruc")
    ap.add_argument("--rucs", help="varias empresas separadas por coma (si se omite: todas las activas)")
    ap.add_argument("--explorar", action="store_true")
    ap.add_argument("--visible", action="store_true")
    ap.add_argument("--silencioso", action="store_true")
    ap.add_argument("--prueba-telegram", action="store_true")
    ap.add_argument("--prueba-ultima", action="store_true",
                    help="manda la notificación más reciente registrada de cada empresa")
    ap.add_argument("--programado", action="store_true",
                    help="lo usa el temporizador: revisa solo si toca o si se pidió desde el portal")
    ap.add_argument("--abrir", action="store_true",
                    help="abre SUNAT en una empresa y deja la ventana abierta para revisar")
    ap.add_argument("--sin-resumen", action="store_true",
                    help="no mandar el resumen de todas las empresas al final de la vuelta")
    ap.add_argument("--log", action="store_true", help="escribir la salida en logs/robot.log")
    a = ap.parse_args()
    # Asegura que "→", "✅", etc. no revienten cuando la salida va a un pipe cp1252 (Windows).
    for flujo in (sys.stdout, sys.stderr):
        try:
            # line_buffering: que el panel vea el avance en vivo y no todo junto al final.
            flujo.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
        except (AttributeError, ValueError):
            pass
    if a.log or sys.stdout is None:
        redirigir_salida()

    if a.abrir:
        if not a.ruc:
            print("Indica la empresa: --abrir --ruc <RUC>")
            return 1
        return abrir_sesion(a.ruc)
    if a.prueba_ultima:
        return prueba_ultima(a.ruc)
    if a.prueba_telegram:
        ok = telegram.enviar("✅ Monitor Buzón SOL conectado. Aquí llegarán las notificaciones SUNAT.")
        print("Telegram:", "enviado" if ok else "FALLÓ")
        return 0 if ok else 1

    # Selección de empresas: --rucs 2061...,2060...  (el panel manda las marcadas con ✔)
    seleccion = {r.strip() for r in (a.rucs or "").split(",") if r.strip()}
    if a.ruc:
        seleccion.add(a.ruc)
    a.parcial = bool(seleccion)                      # ¿es un subconjunto y no el barrido completo?
    empresas = registro.leer_empresas(solo_activas=not seleccion)
    if seleccion:
        empresas = [e for e in empresas if e["ruc"] in seleccion]
    if not empresas:
        print("No hay empresas para revisar (revisa MONITOREAR = SÍ o el RUC).")
        return 1

    # Lanzado por el temporizador: él despierta seguido, pero aquí se decide si toca.
    # Así "Revisar ahora" del portal responde en minutos sin que la web ejecute nada.
    if a.programado:
        motivo = senales.por_que_corre(registro.minutos_desde_ultima_vuelta(),
                                       config.INTERVALO_MIN)
        if not motivo:
            return 0                                   # ni toca por calendario ni se pidió
        print(f"revisión {motivo}", flush=True)
        if motivo == "solicitud":
            senales.atender_solicitud()                # antes de empezar, no después

    if not _tomar_lock():
        print("Ya hay una revisión en curso (botón o tarea). No arranco otra.")
        return 0
    estado = registro.cargar_estado()
    filas_notif, filas_log, revisiones, hubo_falla = [], [], {}, False
    try:
        hubo_falla = revisar_todas(a, empresas, estado, filas_notif, filas_log, revisiones)
    finally:
        # Aunque se cierre la ventana o falle una empresa, lo ya leído queda en el Excel
        # (vistos.json se guarda tras cada empresa; sin esto el Excel quedaba atrás).
        registro.guardar_corrida(filas_notif, filas_log, revisiones)
        registro.marcar_vuelta()
        _soltar_lock()

    # Que una empresa no cargue es parte del funcionamiento normal: se reintenta sola.
    # Devolver error por eso dejaría el servicio marcado como "failed" casi siempre, y
    # entonces `systemctl --failed` —la revisión semanal del servidor— dejaría de
    # servir para detectar problemas de verdad. El código de salida se reserva para
    # "no pude ni empezar"; lo demás se cuenta por Telegram y en el registro.
    if hubo_falla:
        print("(hubo empresas sin verificar; se reintentan en la próxima vuelta)", flush=True)
    return 0


def abrir_sesion(ruc: str) -> int:
    """Abre SUNAT en esa empresa y DEJA la ventana abierta para revisar a mano.

    Le ahorra a la contadora buscar la clave y teclear el login. No es una revisión:
    no registra nada, no avisa y no toma el candado, así que el monitor puede seguir
    trabajando mientras ella mira.
    """
    emp = next((e for e in registro.leer_empresas(solo_activas=False) if e["ruc"] == ruc), None)
    if not emp:
        print(f"No encuentro la empresa con RUC {ruc}.")
        return 1
    cred = credenciales.obtener_sol(ruc)
    if not cred:
        print(f"{emp['alias']}: sin credencial guardada en este equipo.")
        return 1

    print(f"Abriendo SUNAT en {emp['alias']}...", flush=True)
    _prog("ABRIENDO", emp["alias"])
    with sync_playwright() as pw:
        navegador = lanzar(pw, True)                      # siempre visible: es para mirar
        ctx = navegador.new_context(locale="es-PE", no_viewport=True)
        page = ctx.new_page()
        try:
            fallo = sunat._login(page, ruc, *cred, sunat._Depurador(ruc, False),
                                 config.TIMEOUT_MS / 1000)
            if fallo:
                print(f"No pude entrar: {fallo.estado} · {fallo.detalle}", flush=True)
                _prog("ABIERTA", emp["alias"], "ERROR", fallo.estado)
                navegador.close()
                return 1
            page.goto(config.URL_BUZON, wait_until="domcontentloaded")
            print(f"{emp['alias']}: sesión abierta. Cierra la ventana de Chrome al terminar.",
                  flush=True)
            _prog("ABIERTA", emp["alias"], "OK", "")
            # El proceso se queda vivo sosteniendo el navegador. Al cerrar la ventana,
            # Playwright se desconecta y esto termina solo.
            while navegador.is_connected():
                time.sleep(1.5)
            print(f"{emp['alias']}: ventana cerrada.", flush=True)
        except Exception as e:                            # noqa: BLE001
            print(f"Se interrumpió: {type(e).__name__}", flush=True)
        finally:
            try:
                navegador.close()
            except Exception:
                pass
    return 0


def prueba_ultima(ruc: str | None) -> int:
    """Manda a Telegram la notificación más reciente registrada de cada empresa (sin entrar a SUNAT)."""
    empresas = registro.leer_empresas(solo_activas=ruc is None)
    if ruc:
        empresas = [e for e in empresas if e["ruc"] == ruc]
    ultimas = registro.ultima_por_ruc()
    enviados = 0
    for emp in empresas:
        n = ultimas.get(emp["ruc"])
        if not n:
            print(f"   {emp['alias']}: aún sin notificaciones registradas (falta su 1ª revisión)")
            continue
        n["prioridad"] = reglas.prioridad(n["etiqueta"], n["asunto"])
        ok = telegram.enviar("🧪 <b>PRUEBA</b> · última notificación registrada\n"
                             + telegram.mensaje_notificacion(n, emp))
        print(f"   {emp['alias']}: {n['fecha_txt']} → {'enviado' if ok else 'FALLÓ'}")
        enviados += ok
    return 0 if enviados else 1


def leer_con_reintentos(pw, a, emp: dict, cred: tuple) -> sunat.Resultado:
    """Lee el buzón de UNA empresa, reintentando en el acto si no pudo verificarse.

    Dos decisiones de diseño, nacidas de lo observado en campo:

    1. Navegador NUEVO y cerrado en cada intento. Antes se compartía un solo Chrome
       entre las 11 empresas y se iba degradando: las últimas cargaban más lento y
       la lectura salía incompleta. Esto equivale a "hacer clic de a una".
    2. Más paciencia en cada reintento. La causa casi siempre es que la página tardó
       más de lo previsto, así que el 2º intento espera el doble y el 3º el triple.
    """
    ultimo = None
    for intento in range(1, config.MAX_INTENTOS + 1):
        if intento > 1:
            print(f"   lectura no verificada, reintento {intento} con mas paciencia...", flush=True)
            _prog("PASO", emp["alias"], f"reintento {intento} de {config.MAX_INTENTOS}")
            time.sleep(config.PAUSA_REINTENTO_S)
        navegador = lanzar(pw, a.visible or a.explorar)
        try:
            ctx = navegador.new_context(locale="es-PE", viewport={"width": 1400, "height": 900})
            res = sunat.revisar(ctx, emp["ruc"], *cred, explorar=a.explorar, paciencia=float(intento))
            ctx.close()
        finally:
            try:
                navegador.close()                 # cerrar siempre: evita la degradación acumulada
            except Exception:
                pass
        res.intentos = intento
        ultimo = res
        if res.confiable or res.estado not in REINTENTAR:
            return res
    return ultimo


def _revisar_una(pw, a, emp, estado, filas_notif, filas_log, revisiones, resumen) -> sunat.Resultado:
    """Revisa una empresa y deja registrado todo lo que se sepa de ella."""
    primera = emp["ruc"] not in estado["rucs"]            # ¿es su 1ª revisión? (antes de procesar)
    cred = credenciales.obtener_sol(emp["ruc"])
    if not cred:
        res = sunat.Resultado("LOGIN_FALLIDO", "Sin credencial en el Administrador de Windows")
    else:
        res = leer_con_reintentos(pw, a, emp, cred)

    # Las notificaciones leídas son reales aunque la lectura esté incompleta, así que se
    # registran igual; lo que NO se hace es dar por cerrada la carga inicial de un RUC
    # cuyo primer vistazo no pudo verificarse.
    nuevas = procesar(emp, res, estado, a.silencioso, filas_notif, res.confiable) \
        if res.items or res.confiable else 0
    resumen[:] = [r for r in resumen if r["alias"] != emp["alias"]]   # la 2ª vuelta reemplaza
    resumen.append({"alias": emp["alias"], "estado": res.estado, "total": len(res.items),
                    "nuevas": nuevas, "primera": primera, "esperadas": res.esperadas,
                    "total_sunat": res.total_sunat})
    print(f"   {res.estado} · {len(res.items)} en lista · {nuevas} nuevas · "
          f"{res.segundos}s {res.detalle}", flush=True)
    _prog("FIN_EMPRESA", emp["alias"], res.estado, len(res.items), nuevas,
          res.segundos, res.intentos, res.total_sunat if res.total_sunat is not None else "",
          res.detalle)
    ahora = datetime.now()
    filas_log.append([ahora, emp["ruc"], emp["alias"], res.estado, len(res.items), nuevas,
                      res.segundos, f"{res.detalle} (intentos: {res.intentos})"])
    revisiones[emp["ruc"]] = (ahora, res.estado if not res.confiable
                              else f"{res.estado} · {nuevas} nuevas")
    # Con revisiones cada 30 min, una falla que persiste avisaría 48 veces al día:
    # se avisa solo cuando el estado CAMBIA, y otra vez cuando se recupera.
    previo = estado["ultimo"].get(emp["ruc"], "OK")
    if not res.confiable:
        if res.estado in AVISAR_FALLA and res.estado != previo and not a.silencioso:
            telegram.enviar(telegram.mensaje_falla(emp, res.estado, res.detalle))
    elif previo in AVISAR_FALLA and not a.silencioso:
        telegram.enviar(telegram.mensaje_recuperado(emp))
    estado["ultimo"][emp["ruc"]] = res.estado
    registro.guardar_estado(estado)
    return res


def revisar_todas(a, empresas, estado, filas_notif, filas_log, revisiones) -> bool:
    hubo_falla = False
    resumen = []                                          # una línea por empresa, para el Telegram de cierre
    diferidas: list[dict] = []                            # fallas de transporte: se reintentan al final
    seguidas = 0                                          # fallas de transporte consecutivas
    cortado = False
    _prog("INICIO", len(empresas))
    with sync_playwright() as pw:
        for i, emp in enumerate(empresas):
            if i:
                print(f"   (pausa de {config.PAUSA_ENTRE_EMPRESAS_S}s para no saturar a SUNAT)",
                      flush=True)
                _prog("PASO", emp["alias"], "esperando turno")
                time.sleep(config.PAUSA_ENTRE_EMPRESAS_S)
            print(f"-> [{i + 1}/{len(empresas)}] {emp['alias']} ({emp['ruc']})", flush=True)
            _prog("EMPRESA", emp["alias"], emp["ruc"], i + 1, len(empresas))
            res = _revisar_una(pw, a, emp, estado, filas_notif, filas_log, revisiones, resumen)
            if not res.confiable:
                hubo_falla = True

            # Corte de circuito: si SUNAT deja de responder, seguir con las 11 solo
            # multiplica el castigo y llena Telegram. Se corta la vuelta y se avisa UNA vez.
            if res.estado in FALLA_TRANSPORTE:
                seguidas += 1
                diferidas.append(emp)
                if seguidas >= config.CORTE_CIRCUITO:
                    cortado = True
                    faltan = [e["alias"] for e in empresas[i + 1:]]
                    print(f"   CORTE: {seguidas} fallas seguidas. Dejo la vuelta aquí.", flush=True)
                    _prog("CORTE", seguidas, len(faltan))
                    if not a.silencioso:
                        telegram.enviar(telegram.mensaje_corte(seguidas, faltan))
                    break
            else:
                seguidas = 0

        # Reintento diferido: al final de la vuelta, las que fallaron por transporte
        # tuvieron minutos para recuperarse. No se reintenta si el circuito se cortó:
        # SUNAT sigue caído y reintentar solo empeora las cosas.
        if diferidas and not cortado:
            print(f"\n== reintento diferido de {len(diferidas)} empresa(s) ==", flush=True)
            _prog("DIFERIDO", len(diferidas))
            for emp in diferidas:
                time.sleep(config.PAUSA_ENTRE_EMPRESAS_S)
                print(f"-> (diferida) {emp['alias']}", flush=True)
                _prog("EMPRESA", emp["alias"], emp["ruc"], "+", len(diferidas))
                if _revisar_una(pw, a, emp, estado, filas_notif, filas_log,
                                revisiones, resumen).confiable:
                    print("   recuperada en el reintento diferido", flush=True)

    # El único mensaje de la vuelta: si hay algo nuevo y en qué empresa. Las
    # notificaciones se dan por avisadas SOLO si este envío se confirma; si falla,
    # siguen contando como nuevas y la próxima vuelta las vuelve a incluir.
    if resumen and not a.silencioso and not a.sin_resumen:
        if telegram.enviar(telegram.mensaje_vuelta(f"{datetime.now():%d/%m %H:%M}", resumen)):
            confirmadas = registro.marcar_avisadas()
            if confirmadas:
                print(f"   aviso confirmado: {confirmadas} notificacion(es) marcadas", flush=True)
        else:
            print("   el aviso no salio: quedan como nuevas para la proxima vuelta", flush=True)

    # Latido diario: si un día no llega este resumen, el robot está caído (PC apagada, error...).
    hoy = datetime.now().date().isoformat()
    if (not a.silencioso and not getattr(a, "parcial", False) and estado["latido"] != hoy
            and datetime.now().hour >= config.HORA_LATIDO):
        if telegram.enviar(telegram.mensaje_latido(empresas, estado["ultimo"])):
            estado["latido"] = hoy
            registro.guardar_estado(estado)
    return hubo_falla


def _tomar_lock() -> bool:
    """Candado para que el botón del panel y la tarea de Windows nunca corran a la vez.
    Un lock de más de 15 min se considera abandonado (la corrida anterior murió) y se pisa:
    un barrido completo de 11 empresas tarda ~6 min, así que 15 da margen de sobra."""
    lock = config.ESTADO_VISTOS.parent / "robot.lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    if lock.exists():
        import time as _t
        if _t.time() - lock.stat().st_mtime < 15 * 60:
            return False
    lock.write_text(str(datetime.now()), encoding="utf-8")
    return True


def _soltar_lock() -> None:
    (config.ESTADO_VISTOS.parent / "robot.lock").unlink(missing_ok=True)


def redirigir_salida() -> None:
    """Bajo el Programador de tareas (pythonw) no hay consola: todo va a logs/robot.log."""
    config.DIR_LOGS.mkdir(parents=True, exist_ok=True)
    log = config.DIR_LOGS / "robot.log"
    if log.exists() and log.stat().st_size > 2_000_000:
        log.replace(log.with_suffix(".log.1"))            # rotación simple: guarda 1 anterior
    sys.stdout = sys.stderr = open(log, "a", encoding="utf-8", buffering=1)
    print(f"\n===== {datetime.now():%Y-%m-%d %H:%M:%S} =====")


if __name__ == "__main__":
    sys.exit(main())
