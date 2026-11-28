# Contexto del proyecto — Monitor Buzón SOL SUNAT

> Documento de traspaso. Reúne lo aprendido en campo para que cualquier persona o
> asistente retome el proyecto sin repetir los mismos errores.
> **No contiene RUC, razones sociales ni credenciales** (el repositorio es público).

---

## 1. Qué hace

Revisa el Buzón Electrónico SOL de SUNAT de **11 empresas** y avisa por **Telegram**
cuando aparece una notificación nueva. La contadora deja de entrar buzón por buzón.

Lo crítico del dominio: **la notificación surte efecto el día que SUNAT la deposita**,
la lea alguien o no (art. 104 inc. b del Código Tributario). Un aviso perdido puede
costar un plazo; de ahí todas las decisiones de diseño.

## 2. Arquitectura

```
panel.py (Tkinter + ttkbootstrap)
   └── lanza como subproceso → robot.py (orquestador / CLI)
                                  ├── credenciales.py → keyring (Windows) o variables de entorno
                                  ├── sunat.py        → Playwright: login, lectura, salida
                                  ├── reglas.py       → tipo, número y prioridad
                                  ├── registro.py     → Excel (persona) + vistos.json (máquina)
                                  ├── telegram.py     → Bot API
                                  └── red.py          → confianza en certificados de Windows
```

Cada módulo tiene una sola razón de cambio. Si SUNAT rediseña su portal, solo cambia
`sunat.py`.

| Archivo | Responsabilidad |
|---|---|
| `config.py` | Constantes y rutas. Sin lógica |
| `credenciales.py` | Secretos: keyring primero, variables de entorno como respaldo |
| `cofre.py` | Cifra/descifra credenciales para llevarlas a otra PC (PBKDF2 + Fernet) |
| `sunat.py` | Login SOL, lectura verificada del buzón, cierre de sesión |
| `reglas.py` | Reglas tributarias. `prioridad()` sigue **pendiente** de definir |
| `registro.py` | Excel + estado anti-duplicados + cola si el Excel está bloqueado |
| `telegram.py` | Mensajes: detalle por notificación y resumen por vuelta |
| `robot.py` | Orquesta, reintenta, deduplica, controla concurrencia |
| `panel.py` | Interfaz de escritorio |
| `crear_portable.py` | Arma el paquete que se entrega |
| `red.py` | Evita el fallo de certificados en redes con antivirus |

## 3. Lo aprendido sobre el portal de SUNAT

Esta sección es la más valiosa: cada punto costó una sesión de depuración.

### 3.1 La URL de login debe llevar `state`

Entrar por `e-menu.sunat.gob.pe/cl-ti-itmenu/MenuInternet.htm` pelado produce un retorno
a `api-seguridad.sunat.gob.pe/?state=&code=...` con **`state` vacío**, que muestra
"Bienvenidos a SUNAT" y **no avanza a ningún lado**. El login tuvo éxito (hay `code=`)
pero la sesión nunca aterriza.

La URL correcta es la del menú real, cuyo `state` es un **`java.util.HashMap` serializado
en Base64** (prefijo `rO0AB`) que contiene el destino (`exe=buzon`). Está en `config.URL_LOGIN`.

> Lección general: en OAuth2, `state` no siempre es solo anti-CSRF. Algunos backends lo
> usan como token de continuación. Descartarlo rompe el flujo de forma silenciosa.

### 3.2 El contador es la verificación, y tiene una trampa

El buzón muestra arriba a la derecha un contador que es **la verdad publicada por SUNAT**:

| Texto | Significa |
|---|---|
| `1-17 de 17` | 17 notificaciones, las 17 en esta página |
| `1-25 de 99` | 99 en total, 25 en esta página |
| **`1-0 de 0`** | **Buzón vacío** |

⚠️ **La trampa que costó más tiempo:** en un buzón vacío SUNAT escribe `1-0 de 0`, donde
el "hasta" (0) es **menor** que el "desde" (1). Una validación natural (`hasta >= desde`)
descarta ese contador, el robot nunca concluye "vacío" y **reintenta sin fin** en las
empresas sin notificaciones. Hay que reconocer `total == 0` **antes** de cualquier otra
comprobación.

### 3.3 Las tarjetas se cargan por tramos

SUNAT no pone las N notificaciones en el DOM de golpe: carga un tramo y añade más al
desplazarse. Exigir leer las N del contador es irreal y bloquea todo.

**Para detectar lo nuevo basta el tramo de arriba**, porque SUNAT ordena de más reciente
a más antigua. El robot acepta la lectura con al menos una tarjeta y el conteo estable, e
informa "7 leídas de 17 en el buzón".

### 3.4 Estructura de la página

El buzón vive en un **iframe** dentro del menú. Los marcos relevantes:

- `e-menu.sunat.gob.pe/cl-ti-itmenu/MenuInternet.htm?...&exe=buzon` — el menú contenedor.
- `ww1.sunat.gob.pe/ol-ti-itvisornoti/visor/master?hc=...&token=rO0AB...` — **el buzón real**.
  Aquí están el contador y las tarjetas (`.list-group-item`).
- `ww1.sunat.gob.pe/time/gettime.pl?...` — marcos de sincronización horaria.

⚠️ Uno de esos marcos de hora incluye `?logout` en su URL y puede producir un **404 en la
consola**. Es **residual y NO bloqueante**: la sesión sigue viva. No hay que abortar por él.

### 3.5 Detección de estados en el login

| Estado | Cómo se detecta |
|---|---|
| Entró | la URL contiene `e-menu.sunat.gob.pe` |
| Quedó en la bienvenida | `api-seguridad` + `code=` → ir directo al buzón, **una sola vez** |
| Captcha | existe `#txtCaptcha` |
| Clave rechazada | `#divMensajeError` / `#spanMensajeError` |
| Sesión ya abierta | texto del cuerpo con "sesión activa/abierta" |
| Verificación en dos pasos | botón `#btnWithOutCode` (continuar sin código) |

Selectores del formulario: `#btnPorRuc`, `#txtRuc`, `#txtUsuario` (en mayúsculas),
`#txtContrasena`, `#btnAceptar`. Salir: `#btnSalir`.

### 3.6 SUNAT rechaza el navegador oculto

Un navegador que se identifica como `HeadlessChrome` recibe `ERR_CONNECTION_RESET`.
**Decisión tomada: no se falsea el User-Agent para esquivarlo.** El monitor usa un
navegador real y visible, que es lo que el portal acepta. El costo es que requiere una
sesión de escritorio activa.

## 4. Trampas del entorno Windows (todas vistas en producción)

| Síntoma | Causa | Solución aplicada |
|---|---|---|
| `TypeError: unsupported operand type(s) for \|` | Python anterior a 3.10 y sintaxis `str \| None` | `from __future__ import annotations` en todos los módulos |
| `python` sigue siendo una versión vieja | Otro programa instaló su propio Python y gana en el PATH | Usar el lanzador `py -3` / `pyw -3`, no `python` |
| `SRE module mismatch`, `Failed to import the site module` | Otro programa dejó `PYTHONHOME`/`PYTHONPATH` apuntando a **su** Python para toda la máquina | Limpiar esas variables en los `.bat`, usar `-E`, e instalar en un **entorno virtual propio** |
| `UnicodeEncodeError` con `→` o acentos | Al correr como subproceso, la salida usa cp1252 | `sys.stdout.reconfigure(encoding="utf-8")` + `PYTHONUTF8=1` |
| `self signed certificate in chain` | La red o el antivirus inspecciona HTTPS y lo refirma | `truststore` → confiar en el almacén de Windows (`red.py`). **Nunca** desactivar la verificación |
| "No encuentro Python" al instalar | Se ejecutó el instalador **como Administrador**; Python está instalado solo para el usuario | Abrir con doble clic normal |
| No se puede borrar la carpeta | Windows retiene los `.pyd` del entorno virtual mientras hay un panel abierto | Actualizar en sitio; respaldo con `rmdir /s /q` |

## 5. Decisiones de diseño y su porqué

| Decisión | Razón |
|---|---|
| **Solo se lee la lista; nunca se abre una notificación** | Abrirla la marcaría como leída en SUNAT y la contadora perdería su señal de pendiente |
| **Nunca afirmar "vacío" sin confirmación** | Un falso "todo bien" es el peor error: ella deja de revisar mientras corre un plazo |
| **Identidad por contenido** (`sha1(ruc\|fecha\|asunto)`) | Inmune a reordenamientos, paginación y borrados. Mejor que contar elementos |
| **Marcar como visto solo si Telegram confirmó** | Ante un fallo de red, mejor un aviso repetido que uno perdido |
| **Carga inicial silenciosa por RUC** | Dar de alta una empresa dispararía decenas de avisos históricos |
| **Avisar cambios de estado, no estados** | Con 48 revisiones diarias, una falla persistente generaría 48 mensajes idénticos |
| **Resumen diario de "sigo vivo"** | Un sistema que solo habla cuando hay novedades es indistinguible de uno caído |
| **Un navegador nuevo por empresa** | Compartir uno entre 11 lo degrada: las últimas cargaban mal |
| **Candado con expiración** | Evita que el botón y la tarea programada se pisen, y se libera solo si un proceso muere |
| **Entorno virtual propio** | Aísla del Python de otros programas sin tocar su configuración |
| **No se usa Docker** | SUNAT rechaza navegadores sin interfaz y el panel necesita escritorio |

## 6. Seguridad

- Las claves viven en el **Administrador de Credenciales de Windows** (cifrado por la cuenta).
- Para instalar en otra PC viajan **cifradas** (PBKDF2 600k + Fernet) y la contraseña
  maestra va por **otro canal**.
- El repositorio es **público**: `.gitignore` bloquea `*.xlsx`, `*.cifradas`, `data/`,
  `logs/` (los volcados traen contenido real del buzón), el paquete y las notas de trabajo.
- Hay un **hook de pre-commit** (`scripts/pre-commit`) que aborta si detecta un token de
  Telegram, un RUC o una razón social. Los nombres a vigilar están en `.patrones-privados`,
  **fuera del repositorio**: el hook es público, la lista no.
- Al clonar en otra PC hay que reinstalar el hook: `bash scripts/instalar-hook.sh`.
- **No se evaden controles**: ni el bloqueo de navegadores ocultos de SUNAT, ni los
  términos de WhatsApp, ni la verificación de certificados.

## 7. Estado actual

**Funcionando y verificado**
- Lectura real de buzones, con verificación contra el contador.
- Avisos y resumen por Telegram.
- Panel con identidad corporativa, tabla de notificaciones y progreso en vivo.
- Instalación aislada en entorno virtual, tolerante a entornos hostiles.
- Repositorio público con documentación y sitio en GitHub Pages.

**Pendiente**
1. `reglas.prioridad()` sigue devolviendo siempre MEDIA. Falta definir la política.
2. Probar las 11 empresas de corrido en la PC de destino.
3. Solo se lee la primera página del buzón (suficiente mientras se revise seguido).
4. Sin pruebas automatizadas: la verificación ha sido manual y por simulación.
5. `PROPUESTA-A-correo/` (lector IMAP de las alertas de SUNAT) está construido y
   archivado: no requiere credenciales SOL y puede correr en la nube, pero necesita
   buzones corporativos por empresa, que hoy no existen.

## 8. Cómo depurar cuando algo falla

```powershell
python robot.py --explorar --ruc <RUC>
```

Guarda en `logs/<RUC>_<fecha>/` una captura y **el HTML de cada marco**. Es la herramienta
que resolvió el caso del contador `1-0 de 0`: en vez de suponer, se mira lo que SUNAT
devolvió de verdad.

Otros modos: `--visible` (navegador a la vista), `--rucs a,b,c` (varias empresas),
`--silencioso` (registra sin avisar), `--prueba-telegram`, `--prueba-ultima`, `--log`.

## 9. Glosario de conceptos aplicados

| Concepto | Dónde aparece |
|---|---|
| Identificador por contenido | `registro.hacer_id` |
| Escritura atómica | `registro.guardar_estado` |
| At-least-once frente a at-most-once | Confirmación de Telegram antes de marcar visto |
| Disparo por flanco, no por nivel | Avisos solo cuando cambia el estado |
| Marca de agua / inicialización silenciosa | Carga inicial por RUC |
| Candado con expiración | `robot._tomar_lock` |
| Derivación de clave con sal | `cofre.py` |
| Seguridad por hilos con cola de mensajes | `panel.py` |
| Degradación elegante | Cola `pendientes.jsonl` si el Excel está bloqueado |
| Retroceso exponencial | `telegram.enviar` |
| Respaldo estructural en scraping | `sunat.JS_EXTRAER` |
| Señal positiva de carga | El contador de SUNAT |
