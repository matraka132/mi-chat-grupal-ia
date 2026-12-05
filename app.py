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
    "juez": (
        "Juez Supremo",
        "anthropic/claude-opus-4.7",
        "",
    ),
}

INVESTIGADORES = ["hechos", "estadistica", "tactica", "contexto"]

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
- Nunca sugieras una cuota menor que -150, por ejemplo -155 o -200.
- Si el evento ya empezó o terminó, dilo claramente y no sugieras jugadas de ese evento.
- Si no puedes identificar el evento, no sugieras candidatas.
"""

REGLAS_JUEZ = """
Eres el JUEZ SUPREMO DEL COLISEO.

Recibirás:
1. El tablero original de Hard Rock Bet dividido en líneas con IDs.
2. La lista de candidatas elegibles por precio.
3. Los informes de cuatro investigadores independientes.
4. Las citas web devueltas por la API para cada investigador.

Tu trabajo:
- Revisa agente por agente: qué aceptas, qué limitas y qué descartas.
- No decidas por mayoría. Varias IAs repitiendo el mismo dato no lo convierten en más verdadero.
- Resuelve contradicciones por calidad de fuente, fecha, muestra y coherencia.
- Elige exactamente las 3 mejores jugadas SOLO de candidatas_elegibles.
- Ninguna jugada puede tener cuota americana menor que -150.
- No uses líneas excluidas por precio, ambiguas o ya jugadas.
- No mezcles partido completo con mitades, cuartos, períodos o props de jugador si no está claro.
- Distingue "más probable" de "buena jugada al precio". La cuota -150 exige acertar mucho más que una cuota +130.
- Si una jugada depende de una alineación no confirmada, baja el nivel de confianza y explica el riesgo.
- Si no hay evidencia suficiente para 3 jugadas defendibles, emite evidencia_insuficiente. No fuerces el Top 3.

Devuelve ÚNICAMENTE JSON válido, sin markdown, con esta estructura exacta:
{
  "estado": "seleccion_final",
  "veredicto_general": "resumen ejecutivo del análisis",
  "revision": {
    "hechos": "qué aceptas y qué limitas de este investigador",
    "estadistica": "qué aceptas y qué limitas de este investigador",
    "tactica": "qué aceptas y qué limitas de este investigador",
    "contexto": "qué aceptas y qué limitas de este investigador"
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
- "estado" solo puede ser "seleccion_final" o "evidencia_insuficiente".
- Si "estado" es "seleccion_final", debe haber exactamente 3 jugadas.
- Si "estado" es "evidencia_insuficiente", "jugadas" debe ser una lista vacía.
- "confianza" solo puede ser "alta", "media" o "baja".
- "linea_principal" debe ser el ID exacto de una candidata elegible.
- "cuota_americana" debe coincidir exactamente con la cuota detectada en esa línea.
- Cada jugada debe usar una linea_principal distinta.
- "fuentes" debe contener IDs reales de citas entregadas en el expediente.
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
    if familia in {"openai", "google", "anthropic", "x-ai"}:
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
    if datos.get("estado") not in {"seleccion_final", "evidencia_insuficiente"}:
        raise ValueError("Estado del juez inválido.")
    if not isinstance(datos.get("veredicto_general"), str) or not datos["veredicto_general"].strip():
        raise ValueError("Falta el veredicto general.")

    revision = datos.get("revision")
    if not isinstance(revision, dict) or set(revision) != set(INVESTIGADORES):
        raise ValueError("El juez no revisó exactamente a los cuatro investigadores.")

    for campo in ("descartadas_importantes", "fuentes", "advertencias"):
        valor = datos.get(campo)
        if not isinstance(valor, list) or not all(isinstance(x, str) for x in valor):
            raise ValueError(f"El campo {campo} del juez es inválido.")

    if any(ref not in ids_fuentes for ref in datos["fuentes"]):
        raise ValueError("El juez citó una fuente que no está en el expediente.")

    jugadas = datos.get("jugadas")
    if not isinstance(jugadas, list):
        raise ValueError("jugadas debe ser una lista.")

    if datos["estado"] == "evidencia_insuficiente":
        if jugadas:
            raise ValueError("Con evidencia insuficiente no debe publicar jugadas.")
        return datos

    if len(jugadas) != 3:
        raise ValueError("La selección final debe contener exactamente 3 jugadas.")
    if not datos["fuentes"]:
        raise ValueError("La selección final debe citar fuentes del expediente.")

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
        modelos = {
            rol: st.text_input(nombre, modelo, key=f"modelo_{rol}").strip()
            for rol, (nombre, modelo, _) in ROLES.items()
        }

    st.caption("Se harán hasta 5 llamadas: 4 investigadores en paralelo + 1 juez.")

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
    "Ejemplo: -150 sí, -155 no."
)

analizar = st.button("🚀 Investigar y elegir las 3 mejores jugadas", type="primary", use_container_width=True)

if analizar:
    st.session_state.pop("coliseo_resultado", None)

    lineas, candidatas, excluidas, ambiguas = preparar_tablero(tablero_raw)
    ids_lineas = {fila["id"] for fila in lineas}
    elegibles_por_id = {c["id"]: c for c in candidatas}
    ids_elegibles = set(elegibles_por_id)

    familias = [m.lower().split("/", 1)[0] for m in modelos.values()]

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
    elif len(set(familias)) != len(familias):
        st.error("Cada IA debe ser de una familia distinta, incluido el juez.")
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

        with ThreadPoolExecutor(max_workers=4) as pool:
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

        veredicto = None
        motivo = ""

        if len(validos) < 3:
            motivo = "No se emitió Top 3: se necesitan al menos 3 investigaciones válidas."
        else:
            expediente_juez = {
                **expediente_base,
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
    col_c.metric("Filas ambiguas", len(resultado["ambiguas"]))

    if motivo:
        st.warning(motivo)

    if veredicto:
        st.markdown(f"### {veredicto['veredicto_general']}")

        if veredicto["estado"] == "evidencia_insuficiente":
            st.warning("El juez determinó que no hay evidencia suficiente para publicar un Top 3 defendible.")
        else:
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
