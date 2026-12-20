// =====================================================================
//  Divisas RD - Publica una imagen en Instagram (@divisas_rd)
//  Uso: node publicar.mjs <URL pública de la imagen JPG> <archivo .txt con el texto>
//  Necesita las variables IG_TOKEN e IG_USER_ID (secrets del repo).
// =====================================================================
import { readFile } from "node:fs/promises";

const API = "https://graph.instagram.com";
// Para una historia: node publicar.mjs --historia <URL pública de la imagen JPG 1080×1920>
const args = process.argv.slice(2);
const esHistoria = args[0] === "--historia";
const [urlImagen, archivoTexto] = esHistoria ? args.slice(1) : args;
const { IG_TOKEN } = process.env;
if (!urlImagen || (!esHistoria && !archivoTexto)) throw new Error("Uso: node publicar.mjs <url-imagen> <archivo-texto>  |  node publicar.mjs --historia <url-imagen>");
if (!IG_TOKEN) throw new Error("Falta el secret IG_TOKEN");

const esperar = (ms) => new Promise((r) => setTimeout(r, ms));

// Llama a la API sin mostrar nunca el token en los registros
async function api(metodo, ruta, parametros = {}) {
  const cuerpo = new URLSearchParams({ ...parametros, access_token: IG_TOKEN });
  const r = metodo === "GET"
    ? await fetch(`${API}${ruta}?${cuerpo}`)
    : await fetch(`${API}${ruta}`, { method: "POST", body: cuerpo });
  const j = await r.json().catch(() => ({}));
  if (!r.ok || j.error) {
    const e = j.error || {};
    const detalle = e.message || e.error_user_msg || JSON.stringify(j).replaceAll(IG_TOKEN, "***");
    throw new Error(`Instagram ${ruta.replace(/^\/\d+/, "/<cuenta>")}: HTTP ${r.status} · ${detalle} (código ${e.code ?? "?"}${e.error_subcode ? "/" + e.error_subcode : ""})`);
  }
  return j;
}

// El ID de la cuenta se le pide a Instagram con el propio token (así no depende de copiarlo bien).
// Si eso falla, se usa el secret IG_USER_ID como respaldo.
let IG_USER_ID;
try {
  const yo = await api("GET", "/me", { fields: "user_id,username" });
  IG_USER_ID = String(yo.user_id || yo.id);
  console.log(`Cuenta: @${yo.username}`);
} catch (e) {
  if (!process.env.IG_USER_ID) throw e;
  IG_USER_ID = process.env.IG_USER_ID;
  console.log("No se pudo leer la cuenta con el token; se usa IG_USER_ID");
}

// 1) Crear el contenedor (las historias no llevan texto)
const parametros = esHistoria
  ? { image_url: urlImagen, media_type: "STORIES" }
  : { image_url: urlImagen, caption: (await readFile(archivoTexto, "utf8")).trim() };
// Si Instagram falla por su lado (HTTP 500 «unknown error») o todavía no puede bajar la imagen («Only photo or video
// can be accepted», 9004/2207052), se espera y se vuelve a intentar (hasta 5 veces, unos 4 minutos) antes de marcar fallo.
let contenedor;
for (let intento = 1; ; intento++) {
  try {
    ({ id: contenedor } = await api("POST", `/${IG_USER_ID}/media`, parametros));
    break;
  } catch (e) {
    const pasajero = /HTTP 5\d\d|código (1|2)\b|2207052|9004|unknown error|try again|temporar/i.test(e.message);
    if (!pasajero || intento >= 5) throw e;
    console.log(`Instagram falló al crear la publicación (intento ${intento}): ${e.message}. Se espera 60 segundos…`);
    await esperar(60000);
  }
}
console.log("Contenedor creado");

// 2) Esperar a que Instagram termine de procesar la imagen (máximo ~3 minutos)
for (let i = 0; i < 18; i++) {
  const { status_code } = await api("GET", `/${contenedor}`, { fields: "status_code" });
  if (status_code === "FINISHED") break;
  if (status_code === "ERROR" || status_code === "EXPIRED") throw new Error(`Instagram no pudo procesar la imagen (${status_code})`);
  await esperar(10000);
}

// 3) Publicar
// A veces Instagram dice FINISHED pero todavía no deja publicar y responde
// "Media ID is not available" (código 9007/2207027). No es un error de verdad:
// se espera un poco y se intenta otra vez con el mismo contenedor (hasta 6 veces, ~2 min).
await esperar(5000);
let id;
for (let intento = 1; ; intento++) {
  try {
    ({ id } = await api("POST", `/${IG_USER_ID}/media_publish`, { creation_id: contenedor }));
    break;
  } catch (e) {
    const noListo = /2207027|9007|not available|not ready/i.test(e.message);
    if (!noListo || intento >= 6) throw e;
    console.log(`Instagram todavía no deja publicar (intento ${intento}), se espera 20 segundos…`);
    await esperar(20000);
  }
}
console.log(`${esHistoria ? "Historia publicada" : "Publicado en el perfil"} (id ${id})`);
