# Monitor del Buzón SOL de SUNAT — Explicación técnica completa

> Documento didáctico sobre un sistema real en producción: qué resuelve, cómo está
> construido, qué decisiones de ingeniería lo sostienen y, sobre todo, **qué se rompió
> por el camino y qué enseñó cada falla**.
>
> **Stack:** Python · Playwright · SQLite · Tkinter con ttkbootstrap · API de Telegram
> **Plataforma:** Windows · **Dominio:** automatización de un portal web autenticado

---

# PARTE 1 · El problema que hay detrás

## Un plazo que corre aunque nadie mire

SUNAT, la administración tributaria peruana, dejó de enviar notificaciones en papel.
Hoy las deposita en un **Buzón Electrónico SOL**, uno por cada empresa, al que se entra
con usuario y contraseña.

Lo decisivo está en el artículo 104, inciso b, del Código Tributario: **la notificación
surte efecto el día en que SUNAT la deposita**, la lea alguien o no. Los plazos para
reclamar, pagar o responder empiezan a correr desde ese momento.

Traducido a consecuencias: si una Resolución de Ejecución Coactiva llega un lunes y nadie
abre el buzón hasta el viernes siguiente, se perdieron cinco días de un plazo que puede
ser de siete. El siguiente paso de SUNAT es el embargo de cuentas.

## La situación de partida

Una contadora a cargo de **once empresas constructoras**. Once buzones, once claves, once
inicios de sesión. Cada mañana:

1. Entrar a SUNAT con la empresa 1, revisar, salir.
2. Repetir diez veces más.
3. Y si un día hay mucho trabajo, no hacerlo.

El riesgo no es el tiempo perdido: es el día que no se revisa.

## Lo que se quería construir

Un sistema que vigile los once buzones y avise por Telegram cuando llegue algo nuevo.
La contadora deja de revisar por si acaso y entra **solo cuando hay motivo**.

---

# PARTE 2 · Las decisiones antes de escribir código

## Dos caminos posibles

**Propuesta A — el correo de alerta.** SUNAT envía un aviso al correo registrado en la
ficha RUC. Un programa lee ese buzón de correo y lo reenvía a Telegram. No toca el portal.

**Propuesta B — leer el buzón.** Un programa entra al portal, lee la lista y avisa.

Se eligió **B** porque A dependía de tener un correo corporativo por empresa, que no
existía. A quedó construida y archivada, por si algún día se crean.

## Tres cosas que se decidió NO hacer

Esto define el proyecto tanto como lo que sí se hizo.

**No evadir los controles de SUNAT.** El portal rechaza los navegadores que se anuncian
como automatizados: devuelve `ERR_CONNECTION_RESET`. Existe la solución técnica —hacer
que el navegador mienta sobre su identidad— y se descartó. El sistema usa un navegador
real y visible, que es lo que el portal acepta. El costo: requiere una sesión de
escritorio activa. El beneficio: no depende de que no lo descubran.

**No usar librerías no oficiales de WhatsApp.** Funcionan haciendo ingeniería inversa del
protocolo. Violan los términos de servicio y el castigo es el bloqueo permanente **del
número de teléfono**. Para un sistema del que depende evitar un embargo, apostar a eso es
mala ingeniería.

**No usar Docker.** Parece la respuesta a "que funcione en cualquier PC", pero rompería
las dos piezas centrales: dentro de un contenedor no hay escritorio, así que el navegador
sería invisible (justo lo que SUNAT rechaza) y la interfaz gráfica no tendría dónde
dibujarse. Se resolvió con un **entorno virtual de Python**, que da el mismo aislamiento
de librerías sin quitar la pantalla.

> **Lección transferible:** la restricción más importante de un proyecto no suele ser
> técnica. Aquí fue: *no podemos depender de engañar a nadie*. Eso descartó tres caminos
> que parecían más fáciles.

---

# PARTE 3 · La arquitectura

## Un módulo, una razón de cambio

```
panel.py  (interfaz gráfica)
   │  lanza como subproceso
   ▼
robot.py  (orquestador)
   ├── credenciales.py → claves, desde el almacén de Windows
   ├── sunat.py        → entrar, leer, salir
   ├── reglas.py       → qué documento es y qué tan urgente
   ├── registro.py     → persistencia
   │      └── almacen.py → SQLite
   ├── telegram.py     → el aviso
   └── red.py          → confianza en certificados
```

El criterio: **si SUNAT rediseña su portal, solo debe cambiar `sunat.py`**. Si se cambia
el canal de aviso, solo `telegram.py`. Esa separación se puso a prueba muchas veces y
funcionó: ninguna de las correcciones del portal tocó la lógica de negocio.

## Recorrido por el código

### `config.py` — todo lo que puede cambiar, en un solo lugar

Sin lógica. Solo constantes. Las rutas se derivan del archivo, no del directorio actual:

```python
RAIZ  = Path(__file__).resolve().parent.parent
ROBOT = Path(__file__).resolve().parent
```

**Por qué importa:** el programa se lanza desde la interfaz, desde el Programador de
tareas y desde la línea de comandos. Con rutas relativas al directorio de trabajo,
funcionaría en un caso y fallaría en los otros.

### `credenciales.py` — los secretos, fuera del código

```python
def _secreto(servicio, clave, env):
    try:
        v = keyring.get_password(servicio, clave)   # 1º almacén de Windows
        if v:
            return v
    except Exception:
        pass
    return os.environ.get(env)                      # 2º variable de entorno
```

Dos orígenes tras una sola función. En la PC del usuario, el Administrador de
Credenciales cifra con la cuenta de Windows. En un servidor sin escritorio, las variables
de entorno son el mecanismo estándar. **Una abstracción cubre los dos mundos sin que
nadie más se entere.**

### `cofre.py` — llevar las claves a otra PC

Problema concreto: instalar en la computadora de la contadora sin que once contraseñas
viajen legibles en un USB.

```python
kdf = PBKDF2HMAC(algorithm=SHA256(), length=32, salt=sal, iterations=600_000)
f   = Fernet(base64.urlsafe_b64encode(kdf.derive(password.encode())))
```

Tres conceptos que conviene entender:

- **Función de derivación de clave (KDF).** Una contraseña humana tiene poca entropía y
  no sirve como clave criptográfica. El KDF la estira a 32 bytes y, con 600 000
  iteraciones, hace que probar contraseñas por fuerza bruta pase de minutos a meses. El
  costo se paga **una vez**, al abrir.
- **Sal aleatoria.** Dieciséis bytes al azar, guardados delante del contenido cifrado.
  Impide tablas precomputadas: la misma contraseña produce claves distintas cada vez.
- **Cifrado autenticado.** Fernet combina cifrado con verificación de integridad. Un
  archivo alterado **falla** en vez de descifrar basura.

Y una regla operativa que vale tanto como la criptografía: **el archivo viaja en el USB,
la contraseña va por teléfono**. Enviar ambos por el mismo medio anula el cifrado.

### `sunat.py` — el módulo más frágil por naturaleza

Depende del HTML de un tercero. Dos técnicas lo hacen sobrevivir a los cambios.

**Extracción con respaldo estructural:**

```javascript
let nodos = [...document.querySelectorAll('.list-group-item')]
    .filter(n => reFecha.test(n.innerText) && unAsunto(n.innerText));
if (!nodos.length) {
  const cand = [...document.querySelectorAll('li, tr, div, a')]
      .filter(n => reFecha.test(n.innerText) && unAsunto(n.innerText));
  nodos = cand.filter(n => !cand.some(o => o !== n && n.contains(o)));
}
```

Primero el selector conocido. Si falla, busca **cualquier nodo que parezca una tarjeta**:
contiene una fecha y exactamente un "ASUNTO:". El último filtro se queda con los nodos
hoja, descartando los contenedores que también cumplirían.

> **Principio:** acoplarse a la *semántica* del contenido ("hay una fecha y un asunto")
> sobrevive a los rediseños mucho mejor que acoplarse a nombres de clases CSS, que son
> detalle de presentación.

**Confirmación positiva de que se leyó bien.** El buzón muestra un contador que es la
verdad publicada por el propio servidor:

```html
<span class="cant-correo">1-17 de 17</span>
```

Con él, el programa deja de opinar y empieza a comprobar: *"SUNAT dice 17, leí 17"*.

### `reglas.py` — el conocimiento del negocio, aislado

```python
RE_TIPO_NUM = re.compile(
    r"Notificaci[oó]n\s+(?:de\s+)?(?P<tipo>.+?)\s+N\s*\.?\s*[°º]\s*(?P<num>\d[\dA-Z-]{5,})", re.I)
```

Detalles que importan:

- `(?P<tipo>.+?)` es **no codicioso**: se detiene en el primer `N°` y no se traga el número.
- `[\dA-Z-]` admite números con letras. Una versión anterior solo aceptaba dígitos y
  truncaba silenciosamente los de las Esquelas: **un error de datos, no de ejecución**.
  El programa no fallaba, solo guardaba mal.
- `[°º]` cubre los dos caracteres de "grado" que SUNAT mezcla.

**La regla de prioridad** combina dos fuentes y se queda con la más urgente:

```python
candidatas = [p for p in (por_etiqueta, por_asunto) if p]
return max(candidatas, key=lambda p: ORDEN[p]) if candidatas else "MEDIA"
```

*Ejemplo práctico:* una notificación etiquetada por SUNAT como `AVISOS` cuyo asunto dice
"Resolución Coactiva" sale **ALTA**. La etiqueta no puede rebajar al asunto, porque un
documento de cobranza mal etiquetado sigue siendo urgente. Y sin coincidencias, **MEDIA y
nunca BAJA**: mirar de más cuesta un minuto, mirar de menos cuesta un plazo.

### `registro.py` y `almacen.py` — la memoria

**La idea central: identidad por contenido.**

```python
def hacer_id(ruc, fecha_txt, asunto):
    asunto = re.sub(r"\s+", " ", asunto).strip()      # normalizar
    return hashlib.sha1(f"{ruc}|{fecha_txt}|{asunto}".encode()).hexdigest()[:12]
```

La identidad se deriva del contenido, no de la posición. Ventajas sobre contar elementos:

| Situación | Contando totales | Con huella de contenido |
|---|---|---|
| SUNAT reordena la lista | Falso positivo | Sin efecto |
| Se borra una antigua | "Llegó una nueva" | Sin efecto |
| Hay paginación | Se descuadra | Sin efecto |
| Se pierde el archivo de estado | Memoria perdida | Se reconstruye |

La normalización de espacios es indispensable: sin ella, un cambio de maquetado en el HTML
genera otra huella y un aviso duplicado del mismo documento.

**SQLite con WAL.** La huella es la clave primaria, así que **la deduplicación la
garantiza la base**, no el código. El modo WAL permite que la interfaz lea mientras el
robot escribe.

### `telegram.py` — el aviso

Usa la biblioteca estándar: cero dependencias en el camino crítico.

```python
except urllib.error.HTTPError as e:
    if e.code == 429:
        espera = json.load(e).get("parameters", {}).get("retry_after", espera)
    elif e.code < 500:
        return False          # 4xx: error del cliente, reintentar no ayuda
time.sleep(espera); espera *= 2      # retroceso exponencial
```

Y una obligación que parece menor: **escapar el HTML**. Una razón social como
`B & M S.A.C.` rompe el mensaje si no se escapa el `&`. Es el mismo principio que
prevenir inyección: nunca interpolar datos sin escapar en un formato con marcado.

### `robot.py` — la orquestación

Aquí viven las decisiones que hacen el sistema confiable.

**Candado con expiración.** Hay dos disparadores: el botón y la tarea programada.

```python
if lock.exists() and time.time() - lock.stat().st_mtime < 15 * 60:
    return False          # hay otra corrida viva
lock.write_text(...)
```

El detalle crítico es la **expiración**. Un candado permanente, si el proceso muere sin
liberarlo, deja el sistema bloqueado para siempre. Es el fallo clásico de los candados
ingenuos.

**Carga inicial silenciosa.** La primera vez que se observa un buzón, su contenido se
registra **sin notificar**. Sin esto, dar de alta una empresa dispararía decenas de avisos
históricos. El marcador es **por empresa**, no global.

**Avisar cambios, no estados.**

```python
previo = estado["ultimo"].get(ruc, "OK")
if res.estado != "OK" and res.estado != previo:    enviar(falla)
elif res.estado == "OK" and previo in AVISAR_FALLA: enviar(recuperado)
```

Con 48 revisiones diarias, notificar un fallo persistente en cada una produciría 48
mensajes idénticos. Es la diferencia entre disparar **por flanco** y **por nivel**.

**Corte de circuito.** Tras tres empresas seguidas con falla de transporte, se abandona la
vuelta y se manda **un solo aviso**. Un captcha o una clave rechazada son problemas de esa
empresa y no cortan nada; tres fallas seguidas significan que el problema es general.

### `panel.py` — la interfaz, y el modelo de concurrencia

**Regla absoluta de Tkinter: solo el hilo principal toca la pantalla.**

```
hilo trabajador → cola de mensajes → root.after(150, bombear) → widgets
```

El trabajador lee la salida del robot y publica en una cola. El hilo de la interfaz la
vacía periódicamente. Así nunca se congela y nunca se toca un widget desde otro hilo.

**Aislamiento por subproceso.** El robot corre como proceso aparte, no importado. Si se
cae, la interfaz sobrevive. Y el mismo `robot.py` sirve a la interfaz, al Programador de
tareas y a la línea de comandos sin cambios.

**Cancelar debe matar al árbol:**

```python
subprocess.run(["taskkill", "/T", "/F", "/PID", str(self.proc.pid)])
LOCK.unlink(missing_ok=True)
```

Terminar solo el proceso padre dejaría el navegador huérfano, porque lo lanza como hijo.
Y como el robot muere sin ejecutar su limpieza, la interfaz libera el candado por él.

---

# PARTE 4 · Crónica de las fallas reales

Esta es la parte que más enseña. Cada caso es un síntoma, unas hipótesis, la evidencia y
la causa real.

## Caso 1 · El navegador que SUNAT rechazaba

**Síntoma.** Funcionaba al lanzarlo a mano, pero la tarea programada fallaba siempre con
`ERR_CONNECTION_RESET` en menos de un segundo.

**Evidencia.** Se probó la misma página con el navegador oculto y con el visible: oculto
fallaba, visible entraba. Misma IP, mismo minuto.

**Causa.** SUNAT corta las conexiones de navegadores que se identifican como
`HeadlessChrome`.

**Decisión.** No falsear la identidad. Se cambió la tarea para usar el navegador visible.

> **Lección:** cuando una prueba controlada aísla una sola variable, el diagnóstico es
> inmediato. Y no toda solución técnica disponible es la correcta.

## Caso 2 · El carácter que tumbaba el programa

**Síntoma.** Desde la interfaz, el robot moría al instante:

```
print(f"→ {emp['alias']}")
UnicodeEncodeError: 'charmap' codec can't encode character '\u2192'
```

**Causa.** Al ejecutarse como subproceso, la salida no va a una terminal sino a una
tubería, y Python adopta la codificación del sistema (cp1252), que no conoce la flecha.
Fallaba **antes de hacer nada útil**.

**Arreglo.** Doble: el hijo reconfigura su salida a UTF-8, y el padre inyecta
`PYTHONUTF8=1`. Además `line_buffering=True`, porque sin él la salida se acumula y la
interfaz la mostraría toda de golpe al final.

> **Lección:** "funciona en mi terminal" no es lo mismo que "funciona cuando otro programa
> lo lanza". Cambia quién es el padre, y con eso el entorno.

## Caso 3 · El Python secuestrado

**Síntoma.** En la PC de destino, el instalador insistía en que Python era demasiado
antiguo, aunque se acababa de instalar una versión nueva.

**Investigación.** Un comando de diagnóstico reveló lo siguiente:

```
PYTHON INSTALADOS
 -V:3.13 *   C:\Users\...\Programs\Python\Python313\python.exe
 -V:3.12     C:\Users\...\Programs\Python\Python312\python.exe

QUE PASA AL ESCRIBIR 'python'
  ruta:    C:\ZKBioTime\Python37\python.exe
  version: Python 3.7.7
```

**Causa.** Un software de control de asistencia biométrico traía su propio Python 3.7 y se
había puesto primero en el PATH. Y peor: había definido `PYTHONHOME` y `PYTHONPATH` **para
toda la máquina**, apuntando a su carpeta. Así, cualquier otro Python arrancaba cargando
la librería equivocada y moría con `SRE module mismatch`.

**Arreglo.** Tres capas: usar el lanzador `py -3` en vez de `python`; limpiar esas
variables en el propio proceso; e instalar en un **entorno virtual propio**.

> **Lección.** Aquí estuvo la tentación más grande: "limpiemos esas variables del
> sistema". Habría arreglado el monitor y **roto el control de asistencia de la empresa**.
> La regla correcta es **aislarse, no reconfigurar la máquina ajena**.

## Caso 4 · El contador que decía la verdad y nadie escuchaba

**Síntoma.** Varias empresas reportaban "0 notificaciones" cuando sí tenían. Un falso
"todo bien", el peor error posible en este sistema.

**Causa.** El código concluía "vacío" si a los doce segundos no veía tarjetas. En una PC
cargada, la lista tardaba más.

**Arreglo.** Verificar contra el contador de SUNAT. Y una regla nueva: **solo se puede
afirmar "vacío" si SUNAT lo confirma**; si no se puede comprobar, el resultado es "no pude
verificar".

> **Lección — asimetría de errores.** Un "no pude confirmar" cuesta un minuto. Un "no hay
> nada" falso puede costar un embargo. Cuando los costos son tan distintos, el sistema
> debe **inclinarse siempre hacia el error barato**.

## Caso 5 · Cuando la verificación se volvió el problema

**Síntoma.** Tras el arreglo anterior, **todas** las empresas agotaban los reintentos.

**Causa.** La verificación exigía leer las N notificaciones del contador, pero SUNAT carga
las tarjetas por tramos a medida que uno baja. Nunca se alcanzaba el total.

De paso quedó al descubierto un problema anterior: la lectura **siempre había sido
parcial** (7 de 16, 21 de 25). Nadie lo notaba porque no se comparaba contra nada.

**Arreglo.** Aceptar el primer tramo, que es donde SUNAT pone lo más reciente, y eso basta
para detectar lo nuevo. Se conserva la garantía principal.

> **Lección:** una verificación demasiado estricta falla igual que no tener ninguna. La
> buena detecta el error que importa sin exigir una perfección que el sistema ajeno no
> ofrece.

## Caso 6 · Dos ceros que no eran iguales

**Síntoma.** Cuatro empresas tardaban 139 segundos y terminaban en "no pude verificar".
Otras se leían bien en 6 segundos. **Siempre las mismas.**

**La pista.** Un fallo determinista por empresa no puede ser la IP ni la red: esas fallan
al azar. Tenía que estar en los datos.

**La evidencia.** El modo de exploración guarda el HTML de cada marco. Allí estaba:

```html
<span class="cant-correo">1-0 de 0</span>     <!-- buzón vacío -->
```

Y la validación era:

```python
if desde >= 0 and hasta >= desde and total >= hasta:
```

Para `1-0 de 0`: el "hasta" (0) es **menor** que el "desde" (1). La condición fallaba, el
contador se descartaba, y el robot no podía concluir nunca que el buzón estaba vacío.

**Arreglo.** Reconocer `total == 0` **antes** de cualquier otra comprobación.

> **Lección:** `hasta >= desde` parece de sentido común, pero asume que un rango siempre
> tiene al menos un elemento. El caso vacío rompe esa suposición, y el sistema ajeno lo
> representa de una forma que nadie adivinaría. **Hay que mirar los datos reales.**

## Caso 7 · La columna que nunca existió

**Síntoma.** El sistema volvía a anunciar como nuevas notificaciones ya comunicadas, y
declaraba "primera revisión" de empresas registradas hacía días.

**La evidencia:**

```
columnas de 'notificaciones': [... 'avisada', 'fecha_aviso', ...]
tiene 'silenciosa'?:  False
la consulta falla:    no such column: silenciosa
notificaciones:       0 filas
```

**Causa.** `CREATE TABLE IF NOT EXISTS` crea la tabla si no existe, pero **no le agrega
columnas a una que ya existía**. Al añadir `silenciosa` al esquema, las bases creadas por
la versión anterior nunca la recibieron. Todo lo que la nombraba fallaba, nada se
guardaba, y cada vuelta volvía a ver todo como nuevo.

**Arreglo.** Una migración real que compara columnas y agrega las que falten con
`ALTER TABLE`. Y quitar la marca de "ya migrado", que convertía un fallo temporal en
permanente: decía "ya importé" cuando no había importado nada.

> **Lección doble.** Primera: **cambiar un esquema no es cambiar código.** El código se
> reemplaza entero al actualizar; una base de datos **persiste con la forma que tenía**.
> Segunda, y más dura: el `try/except` puesto para que un problema de base no tumbara la
> revisión **escondió exactamente el problema que había que ver**. Un error ruidoso es
> mejor que uno que se traga en silencio.

---

# PARTE 5 · Los conceptos, con su ejemplo

| Concepto | Dónde vive | Qué resuelve |
|---|---|---|
| **Identidad por contenido** | `hacer_id` | Reconocer lo mismo aunque cambie de sitio |
| **Escritura atómica** | Guardado del respaldo | Un corte de luz no deja un archivo a medias |
| **At-least-once** | Confirmación de Telegram | Mejor repetir un aviso que perderlo |
| **Disparo por flanco** | Avisos de fallo | 1 mensaje en vez de 48 |
| **Marca de agua** | Carga inicial por empresa | Dar de alta no inunda el canal |
| **Candado con expiración** | `_tomar_lock` | Dos lanzadores no se pisan, y un crash no bloquea |
| **Corte de circuito** | `revisar_todas` | No castigar un servicio que ya está caído |
| **Derivación de clave con sal** | `cofre.py` | Una contraseña humana protege de verdad |
| **Cola de mensajes entre hilos** | `panel.py` | La interfaz nunca se congela |
| **Degradación elegante** | Excel bloqueado | El aviso sale aunque el reporte espere |
| **Retroceso exponencial** | `telegram.enviar` | Reintentar sin empeorar la congestión |
| **Respaldo estructural** | Extractor | Sobrevivir a un rediseño del HTML |
| **Señal positiva de carga** | El contador | Distinguir "no hay datos" de "fallé" |
| **Migración de esquema** | `_asegurar_columnas` | Una base vieja se pone al día sola |

## El concepto que ordena todo lo demás

Si hay una sola idea que llevarse de este proyecto es la **asimetría de errores**.

En este dominio:

- Un aviso repetido → la contadora se molesta un segundo.
- Un aviso perdido → un plazo vence y puede haber un embargo.

Esa diferencia **no es simétrica**, y por eso casi todas las decisiones se inclinan hacia
el mismo lado:

- Marcar como avisado **solo tras confirmación**, aunque a veces repita.
- No afirmar "vacío" sin prueba, aunque a veces diga "no pude verificar".
- Ante la duda, prioridad MEDIA y nunca BAJA.

**Elegir conscientemente en qué dirección quieres fallar es una decisión de arquitectura**,
no un detalle de implementación.

---

# PARTE 6 · Cómo se depura esto

La herramienta que resolvió los casos 6 y 7:

```powershell
python robot.py --explorar --ruc <RUC>
```

Guarda una captura y **el HTML de cada marco** de la página. En lugar de discutir
hipótesis, se mira lo que el servidor devolvió de verdad. En ambos casos cerró en un
minuto una discusión que llevaba varias rondas.

Otros modos: `--visible` (ver el navegador), `--rucs a,b,c` (varias empresas),
`--silencioso` (registrar sin avisar), `--abrir --ruc X` (abrir una sesión y dejarla),
`--prueba-telegram`, `--log`.

## El patrón de diagnóstico que más sirvió

Ante un fallo, la primera pregunta no es "¿qué está mal?" sino **"¿qué distingue los casos
que funcionan de los que no?"**

- *Unas empresas fallan siempre y otras nunca* → es determinista → está en los datos, no
  en la red. (Caso 6)
- *Funciona a mano y falla programado* → cambia quién lo lanza → es el entorno. (Casos 1 y 2)
- *Empezó a fallar después de un cambio mío* → sospechar del cambio antes que del mundo.
  (Casos 5 y 7)

---

# PARTE 7 · Estado y lo que queda

**Funcionando y verificado**

- Lectura verificada contra el contador del propio SUNAT.
- Un aviso por vuelta en Telegram: cuántas notificaciones nuevas y en qué empresa.
- Botón para abrir el buzón de una empresa sin teclear la clave.
- Interfaz con progreso en vivo, tabla de notificaciones y modo automático.
- Instalación aislada, tolerante a entornos hostiles.
- 87 pruebas automatizadas con datos anonimizados.

**Pendiente**

1. Probar las once empresas de corrido en la máquina de destino.
2. Solo se lee la primera página del buzón: suficiente mientras se revise seguido.
3. El segundo buzón ("Mensajes") está a un parámetro de distancia: la inspección en vivo
   mostró que usa el mismo endpoint con `tipoMsj=1` en vez de `2`.
4. La Propuesta A por correo, archivada a la espera de buzones corporativos.

---

# Cierre

El proyecto nació como "que un programa revise el buzón" y terminó siendo un ejercicio
sobre **cómo construir algo en lo que se pueda confiar**.

La diferencia entre las dos cosas está en una frase: el sistema **no puede garantizar que
siempre logre leer** —SUNAT se cae, pide verificaciones, va lento—, pero **sí garantiza
que nunca mienta**. Cuando no puede comprobar algo, lo dice.

Esa es, al final, la única propiedad que hace que alguien deje de revisar once buzones a
mano y confíe en un mensaje de Telegram.
