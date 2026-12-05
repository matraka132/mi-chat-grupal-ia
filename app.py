import json
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

import requests
import streamlit as st

API = "https://openrouter.ai/api/v1/chat/completions"
LIMITE_CUOTA = -150
MAX_CHARS = 60000

ROLES = {
    "hechos": (
        "Hechos oficiales",
        "perplexity/sonar-pro-search",
        """
Eres el INVESTIGADOR DE HECHOS OFICIALES.
Recibirás únicamente un tablero de cuotas de Hard Rock Bet pegado por el usuario.
Debes identificar el evento o eventos presentes en ese tablero e investigar por web:
fecha, hora, competición, sede, participantes, formato y noticias oficiales recientes.

Prioriza fuentes oficiales: ligas, federaciones, equipos, organizadores y medios verificables.
No des por hecho que el partido es hoy. Verifica si el evento es futuro, está en juego o ya terminó.
Si el tablero contiene varios eventos, sepáralos claramente.
""",
    ),
    "estadistica": (
        "Estadística y forma",
        "openai/gpt-5.4",
        """
Eres el INVESTIGADOR ESTADÍSTICO.
Recibirás únicamente un tablero de cuotas de Hard Rock Bet pegado por el usuario.
Debes identificar los eventos y buscar por web estadísticas relevantes:
forma reciente, rendimiento local/visitante, ataque/defensa, ritmo, enfrentamientos,
calidad de rivales, tamaño de muestra y tendencias realmente sostenidas.

No inventes datos. Para cada afirmación importante indica período, muestra y fuente cuando sea posible.
No conviertas una racha pequeña en una probabilidad falsa.
Solo puedes sugerir candidatas que estén en la lista de candidatas elegibles por precio.
""",
    ),
    "tactica": (
        "Bajas, alineaciones y táctica",
        "google/gemini-3.1-pro-preview",
        """
Eres el INVESTIGADOR TÁCTICO.
Recibirás únicamente un tablero de cuotas de Hard Rock Bet pegado por el usuario.
Debes identificar los eventos e investigar por web:
lesiones, sanciones, dudas, convocatorias, alineaciones probables, rotaciones,
descanso, viajes, calendario cargado y enfrentamiento de estilos.

Separa claramente:
- confirmado
- probable
- rumor o información no confirmada
- no encontrado

Explica cómo cada factor afectaría a los mercados presentes en el tablero.
Solo puedes sugerir candidatas elegibles por precio.
""",
    ),
    "contexto": (
        "Contexto y contraargumento",
        "x-ai/grok-4.20",
        """
Eres el INVESTIGADOR DE CONTEXTO Y CONTRAARGUMENTO.
Recibirás únicamente un tablero de cuotas de Hard Rock Bet pegado por el usuario.
Debes identificar los eventos e investigar por web:
noticias recientes, motivación, presión, rachas engañosas, calendario, cambios de entrenador,
ambiente, declaraciones y cualquier factor que pueda hacer fracasar la jugada aparentemente obvia.

Tu misión principal es atacar las opciones populares:
construye el argumento más fuerte en contra de las candidatas que parezcan favoritas.
Solo puedes sugerir candidatas elegibles por precio.
""",
    ),
    "cuantitativo": (
        "Cuantitativo y probabilidades",
        "deepseek/deepseek-r1-0528",
        """
Eres el ANALISTA CUANTITATIVO.
Recibirás únicamente un tablero de cuotas de Hard Rock Bet pegado por el usuario.
Debes identificar los eventos e investigar por web los datos necesarios para estimar,
con cautela, si una candidata puede superar la probabilidad de equilibrio de su cuota.

Reglas de precio:
- Cuota -150 exige aproximadamente 60.0% solo para empatar sin margen.
- Cuota -140 exige aproximadamente 58.3%.
- Cuota -120 exige aproximadamente 54.5%.
- Cuota -110 exige aproximadamente 52.4%.

Tu tarea:
- Para cada candidata seria, explica qué probabilidad aproximada sería necesaria.
- Solo sugiere una candidata si tu análisis investigado sugiere que puede superar ese umbral.
- No inventes una probabilidad exacta sin base. Usa rangos y declara incertidumbre.
- Penaliza muestras pequeñas, datos sin fecha y tendencias sin calidad de rivales.
- Solo puedes sugerir candidatas elegibles por precio.
""",
    ),
    "tendencias": (
        "H2H, splits y calendario",
        "qwen/qwen3-235b-a22b-thinking-2507",
        """
Eres el INVESTIGADOR DE ENFRENTAMIENTOS, SPLITS Y CALENDARIO.
Recibirás únicamente un tablero de cuotas de Hard Rock Bet pegado por el usuario.
Debes identificar los eventos e investigar por web:
historial directo reciente, rendimiento local/visitante, rendimiento por superficie o contexto si aplica,
descanso, viajes, congestión de calendario y dificultad de los rivales recientes.

Tu tarea:
- Separa lo que es tendencia útil de lo que es ruido estadístico.
- Indica siempre el tamaño de muestra cuando esté disponible.
- No des demasiado peso a un historial directo antiguo o con plantillas muy distintas.
- Explica qué candidatas se benefician o se perjudican por estos factores.
- Solo puedes sugerir candidatas elegibles por precio.
""",
    ),
    "auditor": (
        "Auditor de fuentes y contradicciones",
        "mistralai/mistral-large-2512",
        """
Eres el AUDITOR INDEPENDIENTE DE FUENTES.
Recibirás únicamente un tablero de cuotas de Hard Rock Bet pegado por el usuario.
Debes identificar los eventos e investigar por web de forma independiente,
buscando específicamente contradicciones, errores de fecha, eventos confundidos,
fuentes duplicadas, noticias recicladas y afirmaciones deportivas débiles.

Tu tarea:
- Verifica si el evento parece futuro, en curso o ya finalizado.
- Detecta si una supuesta tendencia depende de una sola fuente o de datos antiguos.
- Señala afirmaciones que otros análisis podrían sobrevalorar.
- Si una candidata depende de información dudosa, márcala como riesgo alto.
- No repitas análisis genérico: tu valor es encontrar fallos antes de apostar.
- Solo puedes sugerir candidatas elegibles por precio.
""",
    ),
    "riesgo": (
        "Riesgo, correlación y construcción del Top 3",
        "moonshotai/kimi-k2-thinking",
        """
Eres el GESTOR DE RIESGO DEL TOP 3.
Recibirás únicamente un tablero de cuotas de Hard Rock Bet pegado por el usuario.
Debes identificar los eventos e investigar por web los factores que puedan hacer fallar
una selección aparentemente buena: varianza, dependencia del mismo partido, mismo jugador,
mismo guion de juego, mercados correlacionados y riesgo de alineaciones.

Tu tarea:
- Evalúa si tres jugadas serían realmente independientes o si dependen del mismo resultado.
- Penaliza combinar varias jugadas que solo ganan si ocurre exactamente el mismo escenario.
- Recomienda cómo debería diversificarse el Top 3 entre eventos o mercados si el tablero lo permite.
- Indica qué tipo de candidata debería evitarse aunque parezca popular.
- Solo puedes sugerir candidatas elegibles por precio.
""",
    ),
    "juez": (
        "Juez Supremo",
        "anthropic/claude-opus-4.7",
        "",
    ),
}

INVESTIGADORES = [
    "hechos",
    "estadistica",
    "tactica",
    "contexto",
    "cuantitativo",
    "tendencias",
    "auditor",
    "riesgo",
]

FORMATO_AGENTE = """
Devuelve ÚNICAMENTE JSON válido, sin markdown, con esta estructura exacta:
{
  "resumen": "resumen breve",
  "eventos_identificados": ["evento identificado con fecha/hora si la encontraste"],
  "hallazgos": [
    {
      "afirmacion": "afirmación concreta investigada",
      "lineas_tablero": ["L-001"],
      "tipo": "dato",
      "fuerza": "alta"
    }
  ],
  "riesgos": ["riesgo importante detectado"],
  "faltantes": ["información que no pudiste verificar"],
  "candidatas_sugeridas": ["L-001"],
  "conclusion_parcial": "tu conclusión limitada a tu especialidad"
}

Reglas:
- "tipo" solo puede ser "dato", "inferencia" o "incierto".
- "fuerza" solo puede ser "alta", "media" o "baja".
- "lineas_tablero" solo puede contener IDs reales del tablero.
- "candidatas_sugeridas" solo puede contener IDs de la lista candidatas_elegibles.
- Nunca sugieras una cuota menor que -150, por ejemplo -155 o -200 y no devolver nunca ni over ni under.
- Si el evento ya empezó o terminó, dilo claramente en riesgos y faltantes.
- Si no puedes identificar el evento, no sugieras candidatas.
"""

REGLAS_JUEZ = """
Eres el JUEZ SUPREMO DEL COLISEO.

Recibirás:
1. El tablero original de Hard Rock Bet dividido en líneas con IDs.
2. La lista de candidatas elegibles por precio.
3. Los informes de ocho investigadores.
4. Las citas web devueltas por la API para cada investigador.

REGLA PRINCIPAL Y OBLIGATORIA:
- Debes entregar SIEMPRE las 3 mejores jugadas disponibles entre candidatas_elegibles.
- Trabaja con lo que tengas: si alguna investigación falló, es débil o contradictoria,
  usa el resto de informes y el tablero, baja la confianza y explícalo en advertencias.
- NUNCA devuelvas la lista de jugadas vacía si existen al menos 3 candidatas elegibles.
- NUNCA uses el estado evidencia_insuficiente para bloquear el resultado.
- Tu estado debe ser siempre "seleccion_final".

Tu trabajo:
- Revisa agente por agente: qué aceptas, qué limitas y qué descartas.
- Si un agente falló o no entregó informe válido, dilo en su revisión y sigue con los demás.
- No decidas por mayoría. Varias IAs repitiendo el mismo dato no lo convierten en más verdadero.
- Resuelve contradicciones por calidad de fuente, fecha, muestra y coherencia.
- Elige exactamente las 3 mejores jugadas SOLO de candidatas_elegibles.
- Ninguna jugada puede tener cuota americana menor que -150.
- No uses líneas excluidas por precio o ambiguas.
- No mezcles partido completo con mitades, cuartos, períodos o props de jugador si no está claro.
- Distingue "más probable" de "buena jugada al precio". La cuota -150 exige acertar mucho más que una cuota +130.
- Si una jugada depende de una alineación no confirmada, baja el nivel de confianza y explica el riesgo.
- Si la evidencia es débil, entrega igualmente el Top 3, pero con confianza "baja" y advertencias claras.

CRITERIO INTERNO DE RANKING PARA EL TOP 3:
Antes de elegir, puntúa mentalmente cada candidata elegible:
- Respaldo de fuentes y hechos verificados: 25 puntos.
- Posibilidad de superar el break-even de la cuota: 25 puntos.
- Consistencia entre investigadores independientes: 20 puntos.
- Independencia frente a las otras jugadas del Top 3: 15 puntos.
- Bajo riesgo por bajas, alineaciones, calendario o evento ambiguo: 15 puntos.

No publiques jugadas solo porque sean las más probables.
Una cuota -150 debe tratarse como exigente: necesita una probabilidad real cercana o superior al 60%.
Si el analista cuantitativo no respalda que la candidata pueda superar su break-even, baja su prioridad.
Si el auditor detecta contradicción grave, fuente duplicada o evento dudoso, descarta o baja esa candidata si hay alternativas.
Si el gestor de riesgo detecta que dos jugadas dependen del mismo guion, conserva solo la más fuerte salvo justificación excepcional.
Prefiere 3 jugadas defendibles e independientes antes que 3 jugadas populares del mismo partido.
Si no hay independencia posible porque todo el tablero es del mismo evento, elige las 3 mejores igualmente y adviértelo.

Devuelve ÚNICAMENTE JSON válido, sin markdown, con esta estructura exacta:
{
  "estado": "seleccion_final",
  "veredicto_general": "resumen ejecutivo del análisis",
  "revision": {
    "hechos": "qué aceptas y qué limitas de este investigador",
    "estadistica": "qué aceptas y qué limitas de este investigador",
    "tactica": "qué aceptas y qué limitas de este investigador",
    "contexto": "qué aceptas y qué limitas de este investigador",
    "cuantitativo": "qué aceptas y qué limitas de este investigador",
    "tendencias": "qué aceptas y qué limitas de este investigador",
    "auditor": "qué aceptas y qué limitas de este investigador",
    "riesgo": "qué aceptas y qué limitas de este investigador"
  },
  "jugadas": [
    {
      "puesto": 1,
      "evento": "evento exacto",
      "mercado": "mercado exacto",
      "seleccion": "selección exacta a jugar",
      "cuota_americana": -110,
      "linea_principal": "L-001",
      "lineas_respaldo": ["L-001"],
      "confianza": "media",
      "justificacion": "por qué es una de las 3 mejores tras cruzar las investigaciones",
      "riesgo_principal": "principal forma de que esta jugada falle"
    }
  ],
  "descartadas_importantes": ["candidata atractiva descartada y motivo"],
  "fuentes": ["hechos:1"],
  "advertencias": ["advertencia final importante"]
}

Reglas del JSON:
- "estado" debe ser siempre "seleccion_final".
- Debe haber exactamente 3 jugadas con puestos 1, 2 y 3.
- "confianza" solo puede ser "alta", "media" o "baja".
- "linea_principal" debe ser el ID exacto de una candidata elegible.
- "cuota_americana" debe coincidir exactamente con la cuota detectada en esa línea.
- Cada jugada debe usar una linea_principal distinta.
- "fuentes" debe contener IDs reales de citas entregadas en el expediente, o lista vacía si ninguna IA entregó citas.
"""


def normalizar_clave(raw):
    clave = re.sub(r"(?i)^bearer[ \t]+", "", raw.strip(), count=1)
    return clave if re.fullmatch(r"sk-or-[A-Za-z0-9_-]+", clave) else ""


def extraer_json(texto):
    limpio = texto.strip()
    limpio = re.sub(r"^```(?:json)?\s*", "", limpio)
    limpio = re.sub(r"\s*```$", "", limpio)
    inicio = limpio.find("{")
    fin = limpio.rfind("}")
    if inicio == -1 or fin == -1 or fin <= inicio:
        raise ValueError("No se encontró JSON válido.")
    return json.loads(limpio[inicio:fin + 1])


def cuotas_americanas_en_texto(texto):
    limpio = texto.replace("−", "-").replace("–", "-")
    valores = []
    for token in re.findall(r"(?<![\d.])([+-]\d{3,4})(?![\d.])", limpio):
        valor = int(token)
        if valor <= -100 or valor >= 100:
            valores.append(valor)
    return valores


def prob_implicita(cuota):
    if cuota < 0:
        return abs(cuota) / (abs(cuota) + 100)
    return 100 / (cuota + 100)


def preparar_tablero(texto):
    lineas = [
        {"id": f"L-{i:03d}", "texto": linea.strip()}
        for i, linea in enumerate(texto.splitlines(), start=1)
        if linea.strip()
    ]

    candidatas = []
    excluidas = []
    ambiguas = []

    for fila in lineas:
        cuotas = cuotas_americanas_en_texto(fila["texto"])
        item = {
            "id": fila["id"],
            "texto": fila["texto"],
            "cuotas_detectadas": cuotas,
        }

        if len(cuotas) == 1:
            cuota = cuotas[0]
            item["cuota_americana"] = cuota
            item["probabilidad_equilibrio"] = round(prob_implicita(cuota), 4)
            if cuota >= LIMITE_CUOTA:
                candidatas.append(item)
            else:
                excluidas.append({**item, "motivo": "Cuota menor que -150"})
        elif len(cuotas) > 1:
            ambiguas.append({**item, "motivo": "La fila contiene varias cuotas"})

    return lineas, candidatas, excluidas, ambiguas


def citas_del_mensaje(cuerpo, mensaje, rol):
    candidatas = []

    anotaciones = mensaje.get("annotations")
    if isinstance(anotaciones, list):
        for anotacion in anotaciones:
            if isinstance(anotacion, dict) and anotacion.get("type") == "url_citation":
                cita = anotacion.get("url_citation")
                if isinstance(cita, dict):
                    candidatas.append(cita)

    for origen in (mensaje, cuerpo):
        planas = origen.get("citations")
        if isinstance(planas, list):
            candidatas.extend({"url": url} for url in planas if isinstance(url, str))

    citas = []
    vistas = set()

    for cita in candidatas:
        url = cita.get("url")
        if not isinstance(url, str) or not url.startswith(("http://", "https://")):
            continue
        if url in vistas:
            continue

        vistas.add(url)
        citas.append({
            "id": f"{rol}:{len(citas) + 1}",
            "url": url,
            "titulo": str(cita.get("title") or "")[:220],
            "extracto": str(cita.get("content") or "")[:1200],
        })

        if len(citas) == 10:
            break

    return citas


def consultar(rol, modelo, contenido_usuario, clave):
    es_juez = rol == "juez"
    sistema = REGLAS_JUEZ if es_juez else ROLES[rol][2] + "\n" + FORMATO_AGENTE

    payload = {
        "model": modelo,
        "max_tokens": 16000 if es_juez else 12000,
        "messages": [
            {"role": "system", "content": sistema},
            {"role": "user", "content": json.dumps(contenido_usuario, ensure_ascii=False)},
        ],
    }

    familia = modelo.lower().split("/", 1)[0]
    if familia in {
        "openai",
        "google",
        "anthropic",
        "x-ai",
        "deepseek",
        "qwen",
        "moonshotai",
        "mistralai",
    }:
        payload["reasoning"] = {"effort": "high", "exclude": True}

    if not es_juez and modelo != "perplexity/sonar-pro-search":
        payload["plugins"] = [{"id": "web", "max_results": 6}]

    resultado = {
        "modelo": modelo,
        "texto": "",
        "citas": [],
        "error": "",
        "truncado": False,
    }

    try:
        respuesta = requests.post(
            API,
            headers={"Authorization": f"Bearer {clave}"},
            json=payload,
            timeout=(10, 240),
            allow_redirects=False,
        )
    except requests.Timeout:
        return {**resultado, "error": "Tiempo de espera agotado."}
    except requests.RequestException:
        return {**resultado, "error": "No se pudo conectar con OpenRouter."}

    if respuesta.status_code != 200:
        ayudas = {
            400: "Revisa el ID del modelo o la configuración de razonamiento.",
            401: "Clave no válida.",
            402: "Créditos o cupo insuficientes.",
            403: "Acceso denegado.",
            404: "Modelo no encontrado. Revisa el ID en OpenRouter.",
            429: "Límite de solicitudes alcanzado.",
        }
        return {
            **resultado,
            "error": f"HTTP {respuesta.status_code}. {ayudas.get(respuesta.status_code, '')}".strip(),
        }

    try:
        cuerpo = respuesta.json()
    except ValueError:
        return {**resultado, "error": "OpenRouter no devolvió JSON válido."}

    if not isinstance(cuerpo, dict) or cuerpo.get("error"):
        return {**resultado, "error": "OpenRouter devolvió un error."}

    opciones = cuerpo.get("choices")
    primera = opciones[0] if isinstance(opciones, list) and opciones else None
    if not isinstance(primera, dict):
        return {**resultado, "error": "Respuesta sin resultados utilizables."}

    mensaje = primera.get("message")
    texto = mensaje.get("content") if isinstance(mensaje, dict) else None
    truncado = primera.get("finish_reason") == "length"

    if not isinstance(texto, str) or not texto.strip():
        return {
            **resultado,
            "error": "El modelo agotó su salida razonando." if truncado else "El modelo no devolvió texto.",
            "truncado": truncado,
        }

    return {
        **resultado,
        "texto": texto.strip(),
        "citas": [] if es_juez else citas_del_mensaje(cuerpo, mensaje, rol),
        "truncado": truncado,
    }


def validar_informe(texto, ids_lineas, ids_elegibles):
    datos = extraer_json(texto)

    if not isinstance(datos, dict):
        raise ValueError("El informe no es un objeto JSON.")
    if not isinstance(datos.get("resumen"), str) or not datos["resumen"].strip():
        raise ValueError("Falta el resumen.")
    if not isinstance(datos.get("conclusion_parcial"), str) or not datos["conclusion_parcial"].strip():
        raise ValueError("Falta la conclusión parcial.")
    if not isinstance(datos.get("eventos_identificados"), list):
        raise ValueError("eventos_identificados debe ser una lista.")
    if not isinstance(datos.get("hallazgos"), list):
        raise ValueError("hallazgos debe ser una lista.")

    for hallazgo in datos["hallazgos"]:
        if not isinstance(hallazgo, dict):
            raise ValueError("Un hallazgo no es válido.")
        if hallazgo.get("tipo") not in {"dato", "inferencia", "incierto"}:
            raise ValueError("Tipo de hallazgo inválido.")
        if hallazgo.get("fuerza") not in {"alta", "media", "baja"}:
            raise ValueError("Fuerza de hallazgo inválida.")

        lineas = hallazgo.get("lineas_tablero")
        if not isinstance(lineas, list) or any(ref not in ids_lineas for ref in lineas):
            raise ValueError("Un hallazgo citó una línea inexistente del tablero.")

    for campo in ("riesgos", "faltantes"):
        valor = datos.get(campo)
        if not isinstance(valor, list) or not all(isinstance(x, str) for x in valor):
            raise ValueError(f"El campo {campo} es inválido.")

    sugeridas = datos.get("candidatas_sugeridas")
    if not isinstance(sugeridas, list) or any(ref not in ids_elegibles for ref in sugeridas):
        raise ValueError("El agente sugirió una candidata no elegible por precio.")

    return datos


def validar_veredicto(texto, elegibles_por_id, ids_lineas, ids_fuentes):
    datos = extraer_json(texto)

    if not isinstance(datos, dict):
        raise ValueError("El veredicto no es un objeto JSON.")
    if datos.get("estado") != "seleccion_final":
        raise ValueError("El juez debe devolver siempre estado seleccion_final.")
    if not isinstance(datos.get("veredicto_general"), str) or not datos["veredicto_general"].strip():
        raise ValueError("Falta el veredicto general.")

    revision = datos.get("revision")
    if not isinstance(revision, dict) or set(revision) != set(INVESTIGADORES):
        raise ValueError("El juez no revisó exactamente a los ocho investigadores.")

    for campo in ("descartadas_importantes", "fuentes", "advertencias"):
        valor = datos.get(campo)
        if not isinstance(valor, list) or not all(isinstance(x, str) for x in valor):
            raise ValueError(f"El campo {campo} del juez es inválido.")

    if any(ref not in ids_fuentes for ref in datos["fuentes"]):
        raise ValueError("El juez citó una fuente que no está en el expediente.")

    jugadas = datos.get("jugadas")
    if not isinstance(jugadas, list):
        raise ValueError("jugadas debe ser una lista.")
    if len(jugadas) != 3:
        raise ValueError("El juez debe entregar siempre exactamente 3 jugadas.")
    if {j.get("puesto") for j in jugadas if isinstance(j, dict)} != {1, 2, 3}:
        raise ValueError("Las jugadas deben tener puestos 1, 2 y 3.")

    principales_usadas = set()

    for jugada in jugadas:
        if not isinstance(jugada, dict):
            raise ValueError("Una jugada no es válida.")

        linea_principal = jugada.get("linea_principal")
        if linea_principal not in elegibles_por_id:
            raise ValueError("El juez eligió una línea no elegible por precio.")
        if linea_principal in principales_usadas:
            raise ValueError("El juez repitió la misma línea principal.")
        principales_usadas.add(linea_principal)

        cuota_esperada = elegibles_por_id[linea_principal]["cuota_americana"]
        if jugada.get("cuota_americana") != cuota_esperada:
            raise ValueError("La cuota del juez no coincide con el tablero.")
        if cuota_esperada < LIMITE_CUOTA:
            raise ValueError("El juez eligió una cuota menor que -150.")
        if jugada.get("confianza") not in {"alta", "media", "baja"}:
            raise ValueError("Confianza de jugada inválida.")

        respaldo = jugada.get("lineas_respaldo")
        if not isinstance(respaldo, list) or not respaldo:
            raise ValueError("Una jugada no tiene líneas de respaldo.")
        if any(ref not in ids_lineas for ref in respaldo):
            raise ValueError("Una jugada citó líneas inexistentes.")
        if linea_principal not in respaldo:
            raise ValueError("lineas_respaldo debe incluir linea_principal.")

        for campo in ("evento", "mercado", "seleccion", "justificacion", "riesgo_principal"):
            if not isinstance(jugada.get(campo), str) or not jugada[campo].strip():
                raise ValueError(f"Falta el campo {campo} en una jugada.")

    return datos


st.set_page_config(page_title="Coliseo Hard Rock Bet", layout="centered")
st.title("🏛️ Coliseo de Expertos IA")
st.caption("Tú pegas las líneas de Hard Rock Bet. Las IAs investigan todo lo demás.")

with st.sidebar:
    st.header("🔑 Acceso")
    clave = normalizar_clave(st.text_input("Clave de OpenRouter", type="password"))

    with st.expander("Modelos del panel"):
        st.caption("Puedes repetir la misma IA en varios roles si lo necesitas.")
        modelos = {
            rol: st.text_input(nombre, modelo, key=f"modelo_{rol}").strip()
            for rol, (nombre, modelo, _) in ROLES.items()
        }

    st.caption("Se harán hasta 9 llamadas: 8 investigadores en paralelo + 1 juez supremo.")

# ============================================================
# ÚNICA ENTRADA: TABLERO COMPLETO DE HARD ROCK BET
# ============================================================
tablero_raw = st.text_area(
    "📥 Pega aquí SOLO las cuotas y líneas completas copiadas de Hard Rock Bet",
    key="tablero_hard_rock",
    height=340,
    max_chars=MAX_CHARS,
    placeholder=(
        "Pega aquí todo el tablero copiado de Hard Rock Bet.\n\n"
        "No tienes que escribir evento, estadísticas ni lesiones.\n"
        "Las IAs deben identificar el evento desde las líneas e investigar el resto."
    ),
)

st.caption(
    f"Regla automática: solo entran jugadas con cuota americana mayor o igual que {LIMITE_CUOTA}. "
    "Ejemplo: -150 sí, -155 no. El juez siempre entregará el Top 3 con lo que tenga."
)

analizar = st.button("🚀 Investigar y elegir las 3 mejores jugadas", type="primary", use_container_width=True)

if analizar:
    st.session_state.pop("coliseo_resultado", None)

    lineas, candidatas, excluidas, ambiguas = preparar_tablero(tablero_raw)
    ids_lineas = {fila["id"] for fila in lineas}
    elegibles_por_id = {c["id"]: c for c in candidatas}
    ids_elegibles = set(elegibles_por_id)

    if not clave:
        st.error("Introduce una clave válida de OpenRouter.")
    elif len(tablero_raw.strip()) < 40:
        st.error("Pega un tablero más completo de Hard Rock Bet.")
    elif len(candidatas) < 3:
        st.error(
            f"Solo detecté {len(candidatas)} líneas elegibles con cuota >= {LIMITE_CUOTA}. "
            "Se necesitan al menos 3 para poder construir el Top 3."
        )
    elif any(not re.fullmatch(r"[\w.-]+/[\w.:-]+", m) for m in modelos.values()):
        st.error("Revisa los IDs de modelo: deben tener formato proveedor/modelo.")
    else:
        expediente_base = {
            "fecha_investigacion_utc": datetime.now(timezone.utc).isoformat(),
            "fuente_cuotas": "Hard Rock Bet, tablero pegado por el usuario",
            "regla_precio": f"Solo son elegibles cuotas americanas >= {LIMITE_CUOTA}",
            "tablero_lineas": lineas,
            "candidatas_elegibles": candidatas,
            "excluidas_por_precio": excluidas,
            "filas_ambiguas": ambiguas,
            "instruccion": (
                "Identifica el evento desde el tablero. Investiga todo lo demás por web. "
                "No sugieras ninguna línea fuera de candidatas_elegibles."
            ),
        }

        lugares = {rol: st.empty() for rol in INVESTIGADORES}
        informes = {}

        with ThreadPoolExecutor(max_workers=len(INVESTIGADORES)) as pool:
            trabajos = {}
            for rol in INVESTIGADORES:
                lugares[rol].text(f"⏳ {ROLES[rol][0]} investigando · {modelos[rol]}")
                trabajos[pool.submit(consultar, rol, modelos[rol], expediente_base, clave)] = rol

            for futuro in as_completed(trabajos):
                rol = trabajos[futuro]
                bruto = futuro.result()

                if bruto["error"]:
                    informes[rol] = {**bruto, "datos": None}
                    lugares[rol].text(f"❌ {ROLES[rol][0]} · {bruto['error']}")
                elif bruto["truncado"]:
                    informes[rol] = {**bruto, "datos": None, "error": "Informe truncado."}
                    lugares[rol].text(f"⚠️ {ROLES[rol][0]} · Informe truncado")
                else:
                    try:
                        datos = validar_informe(bruto["texto"], ids_lineas, ids_elegibles)
                        informes[rol] = {**bruto, "datos": datos}
                        lugares[rol].text(f"✅ {ROLES[rol][0]} · Investigación válida")
                    except (ValueError, json.JSONDecodeError) as exc:
                        informes[rol] = {**bruto, "datos": None, "error": f"Informe inválido: {exc}"}
                        lugares[rol].text(f"❌ {ROLES[rol][0]} · Informe inválido")

        informes = {rol: informes[rol] for rol in INVESTIGADORES}
        validos = [rol for rol, inf in informes.items() if inf["datos"] is not None]

        ids_fuentes = {
            cita["id"]
            for inf in informes.values()
            for cita in inf["citas"]
        }

        # El juez trabaja con lo que haya: aunque fallen varias IAs,
        # debe entregar igualmente las 3 mejores jugadas elegibles.
        expediente_juez = {
            **expediente_base,
            "investigaciones_validas": len(validos),
            "investigaciones_totales": len(INVESTIGADORES),
            "informes_investigadores": {
                rol: {
                    "investigador": ROLES[rol][0],
                    "modelo": informes[rol]["modelo"],
                    "informe": informes[rol]["datos"],
                    "error": informes[rol]["error"],
                    "citas_api": informes[rol]["citas"],
                }
                for rol in INVESTIGADORES
            },
        }

        veredicto = None
        motivo = ""

        with st.spinner("⚖️ El Juez Supremo está eligiendo las 3 mejores jugadas..."):
            bruto_juez = consultar("juez", modelos["juez"], expediente_juez, clave)

        if bruto_juez["error"]:
            motivo = f"El juez no pudo emitir veredicto: {bruto_juez['error']}"
        elif bruto_juez["truncado"]:
            motivo = "El veredicto del juez quedó truncado y no se publicó."
        else:
            try:
                veredicto = validar_veredicto(
                    bruto_juez["texto"],
                    elegibles_por_id,
                    ids_lineas,
                    ids_fuentes,
                )
            except (ValueError, json.JSONDecodeError) as exc:
                motivo = f"Veredicto rechazado por validación: {exc}"

        st.session_state["coliseo_resultado"] = {
            "lineas": lineas,
            "candidatas": candidatas,
            "excluidas": excluidas,
            "ambiguas": ambiguas,
            "informes": informes,
            "veredicto": veredicto,
            "motivo": motivo,
            "validos": len(validos),
        }

resultado = st.session_state.get("coliseo_resultado")

if resultado:
    por_id = {fila["id"]: fila["texto"] for fila in resultado["lineas"]}
    elegibles_por_id = {c["id"]: c for c in resultado["candidatas"]}
    informes = resultado["informes"]
    veredicto = resultado["veredicto"]
    motivo = resultado["motivo"]

    st.divider()
    st.subheader("🎯 Resultado del Coliseo")

    col_a, col_b, col_c = st.columns(3)
    col_a.metric("Líneas elegibles", len(resultado["candidatas"]))
    col_b.metric("Excluidas por precio", len(resultado["excluidas"]))
    col_c.metric("Investigaciones válidas", f'{resultado["validos"]}/8')

    if resultado["validos"] < 8:
        st.warning(
            f'Solo {resultado["validos"]} de 8 investigaciones fueron válidas. '
            "El juez emitió el Top 3 con la información disponible."
        )

    if motivo:
        st.warning(motivo)

    if veredicto:
        st.markdown(f"### {veredicto['veredicto_general']}")
        st.subheader("🏆 Las 3 mejores jugadas")

        for jugada in sorted(veredicto["jugadas"], key=lambda x: x["puesto"]):
            candidata = elegibles_por_id[jugada["linea_principal"]]
            cuota = jugada["cuota_americana"]
            equilibrio = prob_implicita(cuota)

            with st.container(border=True):
                st.markdown(f"## #{jugada['puesto']} · {jugada['seleccion']}")
                st.write(f"**Evento:** {jugada['evento']}")
                st.write(f"**Mercado:** {jugada['mercado']}")

                c1, c2, c3 = st.columns(3)
                c1.metric("Cuota Hard Rock", f"{cuota:+d}")
                c2.metric("Confianza", jugada["confianza"].capitalize())
                c3.metric("Break-even", f"{equilibrio:.1%}")

                st.write(f"**Por qué entra:** {jugada['justificacion']}")
                st.write(f"**Riesgo principal:** {jugada['riesgo_principal']}")
                st.caption(f"Línea original {jugada['linea_principal']}: {candidata['texto']}")

        if veredicto["descartadas_importantes"]:
            with st.expander("Jugadas atractivas descartadas"):
                for punto in veredicto["descartadas_importantes"]:
                    st.write("•", punto)

        if veredicto["advertencias"]:
            with st.expander("Advertencias del juez"):
                for punto in veredicto["advertencias"]:
                    st.write("•", punto)

        with st.expander("⚖️ Revisión del juez a cada investigador"):
            for rol in INVESTIGADORES:
                st.markdown(f"**{ROLES[rol][0]}**")
                st.write(veredicto["revision"][rol])

        fuentes_usadas = {}
        for inf in informes.values():
            for cita in inf["citas"]:
                fuentes_usadas[cita["id"]] = cita

        if veredicto["fuentes"]:
            with st.expander("Fuentes usadas por el juez"):
                for ref in dict.fromkeys(veredicto["fuentes"]):
                    if ref not in fuentes_usadas:
                        continue
                    cita = fuentes_usadas[ref]
                    st.text(f"{ref} · {cita['titulo'] or cita['url']}")
                    st.link_button("Abrir fuente", cita["url"])
                    if cita["extracto"]:
                        st.caption(cita["extracto"])

    with st.expander("📋 Ver candidatas elegibles detectadas por Python"):
        for candidata in resultado["candidatas"]:
            st.text(
                f"{candidata['id']} · cuota {candidata['cuota_americana']:+d} · "
                f"break-even {candidata['probabilidad_equilibrio']:.1%} · {candidata['texto']}"
            )

    if resultado["excluidas"]:
        with st.expander("🚫 Líneas excluidas por superar el límite -150"):
            for fila in resultado["excluidas"]:
                st.text(f"{fila['id']} · cuota {fila['cuota_americana']:+d} · {fila['texto']}")

    if resultado["ambiguas"]:
        with st.expander("⚠️ Filas ambiguas detectadas"):
            for fila in resultado["ambiguas"]:
                st.text(f"{fila['id']} · {fila['texto']}")

    for rol in INVESTIGADORES:
        informe = informes[rol]
        with st.expander(f"Informe investigador · {ROLES[rol][0]}"):
            st.caption(informe["modelo"])
            if informe["error"]:
                st.error(informe["error"])
            elif informe["datos"]:
                datos = informe["datos"]
                st.write(datos["resumen"])

                if datos["eventos_identificados"]:
                    st.markdown("**Eventos identificados**")
                    for evento in datos["eventos_identificados"]:
                        st.write("•", evento)

                if datos["hallazgos"]:
                    st.markdown("**Hallazgos**")
                    for hallazgo in datos["hallazgos"]:
                        refs = ", ".join(hallazgo["lineas_tablero"]) or "sin línea asociada"
                        st.write(
                            f"• [{hallazgo['tipo']} · {hallazgo['fuerza']}] "
                            f"{hallazgo['afirmacion']} ({refs})"
                        )

                if datos["candidatas_sugeridas"]:
                    st.markdown("**Candidatas sugeridas por este investigador**")
                    for ref in datos["candidatas_sugeridas"]:
                        st.text(f"{ref} · {por_id[ref]}")

                if datos["riesgos"]:
                    st.markdown("**Riesgos**")
                    for riesgo in datos["riesgos"]:
                        st.write("•", riesgo)

                if datos["faltantes"]:
                    st.markdown("**No verificado**")
                    for faltante in datos["faltantes"]:
                        st.write("•", faltante)

                st.markdown("**Conclusión parcial**")
                st.write(datos["conclusion_parcial"])

            if informe["citas"]:
                st.markdown("**Citas devueltas por la API**")
                for cita in informe["citas"]:
                    st.text(f"{cita['id']} · {cita['url']}")
