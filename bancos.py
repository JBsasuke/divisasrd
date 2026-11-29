"""Publica las tasas de bancos en bancos.json para Divisas RD."""
import argparse
import json
import re
import urllib.request
from datetime import datetime, timedelta, timezone
from html import unescape
from pathlib import Path

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
CABECERAS = {"User-Agent": UA, "Accept-Language": "es-DO,es;q=0.9,en;q=0.8",
             "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"}

def bajar(url, cabeceras):
    solicitud = urllib.request.Request(url, headers=cabeceras)
    with urllib.request.urlopen(solicitud, timeout=40) as r:
        return r.read().decode("utf-8", "replace")

def numero(t):
    m = re.search(r"(\d{2,3}[.,]\d{1,4})", t or "")
    if not m:
        return None
    n = float(m.group(1).replace(",", "."))
    return round(n, 2) if 30 < n < 200 else None

BANRESERVAS_URL = "https://www.banreservas.com/calculadoras"
BANRESERVAS_URL_ALTERNA = "https://banreservas.com/calculadoras"
HORA_RD = timezone(timedelta(hours=-4))
CELDAS = re.compile(
    r"""<td\b[^>]*\sclass\s*=\s*(["'])([^"']*)\1[^>]*>(.*?)</td\s*>""",
    re.I | re.S,
)
CAMPOS = {
    "tasacambio-compraus": ("USD", "compra"),
    "tasacambio-ventaus": ("USD", "venta"),
    "tasacambio-compraeu": ("EUR", "compra"),
    "tasacambio-ventaeu": ("EUR", "venta"),
}


def leer_tasas_banreservas(html):
    tasas = {"USD": {}, "EUR": {}}
    for _, clases, contenido in CELDAS.findall(html):
        for clase in set(clases.lower().split()).intersection(CAMPOS):
            moneda, operacion = CAMPOS[clase]
            texto = unescape(re.sub(r"<[^>]+>", "", contenido)).strip()
            valor = numero(texto) if re.fullmatch(r"\d{2,3}[.,]\d{1,4}", texto) else None
            previo = tasas[moneda].get(operacion)
            if valor is None or (previo is not None and previo != valor):
                raise ValueError(f"celda inválida o contradictoria para {moneda} {operacion}")
            tasas[moneda][operacion] = valor
    for moneda, tasa in tasas.items():
        if tasa.keys() != {"compra", "venta"} or tasa["compra"] > tasa["venta"]:
            raise ValueError(f"faltan tasas válidas de compra y venta para {moneda}")
    return tasas


def banreservas():
    errores = []
    for url in (BANRESERVAS_URL, BANRESERVAS_URL_ALTERNA):
        try:
            return leer_tasas_banreservas(bajar(url, {"Accept": "text/html"}))
        except (OSError, ValueError) as error:
            errores.append(f"{url}: {error}")
    raise RuntimeError(" | ".join(errores))


def popular():
    url = "https://popularenlinea.com/_api/web/lists/getbytitle('Rates')/items?$filter=ItemID%20eq%20%271%27"
    d = json.loads(bajar(url, {**CABECERAS, "Accept": "application/json;odata=nometadata"}))["value"][0]
    compra, venta = numero(str(d.get("DollarBuyRate"))), numero(str(d.get("DollarSellRate")))
    if compra is None and venta is None:
        raise RuntimeError("sin tasas")
    return {"nombre": "Banco Popular", "tipo": "banco", "compra": compra, "venta": venta, "fuente": "popularenlinea.com"}


def registrar(anterior, tasa, ahora):
    if anterior and all(anterior.get(campo) == tasa[campo] for campo in ("compra", "venta")):
        tasa["desde"] = anterior.get("desde") or ahora
    else:
        tasa["desde"] = ahora
    return tasa


def revisar_banreservas(anteriores, ahora, forzar):
    local = ahora.astimezone(HORA_RD)
    sello = anteriores["USD"].get("consultado")
    if not forzar and sello and anteriores["EUR"].get("consultado") == sello:
        if local.hour < 7 or datetime.fromisoformat(sello).astimezone(HORA_RD).date() == local.date():
            return anteriores
    tasas = banreservas()
    consultado = ahora.isoformat(timespec="seconds")
    for moneda, tasa in tasas.items():
        tasa.update(nombre="Banreservas", tipo="banco", fuente="banreservas.com",
                    consultado=consultado)
        registrar(anteriores[moneda], tasa, consultado)
        print(f"Banreservas {moneda}: compra {tasa['compra']:.2f} · venta {tasa['venta']:.2f}")
    return tasas


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--verificar-banreservas", action="store_true")
    parser.add_argument("--forzar-banreservas", action="store_true")
    args = parser.parse_args()
    if args.verificar_banreservas:
        for moneda, tasa in banreservas().items():
            print(f"Banreservas {moneda}: compra {tasa['compra']:.2f} · venta {tasa['venta']:.2f}")
        return

    archivo = Path("bancos.json")
    try:
        viejo = json.loads(archivo.read_text(encoding="utf-8"))
    except FileNotFoundError:
        viejo = {}
    anteriores = {
        "USD": {e["nombre"]: e for e in viejo.get("entidades", [])},
        "EUR": {e["nombre"]: e for e in viejo.get("euros", [])},
    }
    ahora = datetime.now(timezone.utc)
    errores = []
    saldos = {moneda: lista.get("Banreservas", {}) for moneda, lista in anteriores.items()}
    try:
        saldos = revisar_banreservas(saldos, ahora, args.forzar_banreservas)
    except RuntimeError as error:
        errores.append(f"banreservas: {error}")
        print(f"::warning::{errores[-1]}")
    tasas_usd = [saldos["USD"]] if saldos["USD"] else []
    tasas_eur = [saldos["EUR"]] if saldos["EUR"] else []

    popular_anterior = anteriores["USD"].get("Banco Popular")
    try:
        tasa = registrar(popular_anterior, popular(), ahora.isoformat(timespec="seconds"))
    except (OSError, ValueError, KeyError, IndexError, RuntimeError) as error:
        errores.append(f"popular: {error}")
        print(f"ERROR {errores[-1]}")
        tasa = popular_anterior
    if tasa:
        tasas_usd.append(tasa)
    if not tasas_usd:
        raise SystemExit("No se pudo leer ningún banco")

    archivo.write_text(
        json.dumps({"entidades": tasas_usd, "euros": tasas_eur, "errores": errores},
                   ensure_ascii=False, indent=1),
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
