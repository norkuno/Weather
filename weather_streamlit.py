"""Laika prognozes lietotne (latviešu valodā).

Datu avoti (bez API atslēgām):
  * Open-Meteo Geocoding / Forecast / Seasonal / Marine API
  * NASA GIBS (satelītattēli)

Palaišana:
    pip install streamlit requests pandas plotly
    streamlit run weather_streamlit.py
"""
from datetime import date, datetime, timedelta

import pandas as pd
import plotly.graph_objects as go
import requests
import streamlit as st

GEO_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
SEASONAL_URL = "https://seasonal-api.open-meteo.com/v1/seasonal"
MARINE_URL = "https://marine-api.open-meteo.com/v1/marine"
GIBS_URL = "https://gibs.earthdata.nasa.gov/wms/epsg4326/best/wms.cgi"

MAX_DETAILED_DAYS = 16  # tik tālu sniedzas standarta prognoze

WEEKDAYS = ["Pirmdiena", "Otrdiena", "Trešdiena", "Ceturtdiena",
            "Piektdiena", "Sestdiena", "Svētdiena"]

WMO = {
    0: "Skaidrs", 1: "Pārsvarā skaidrs", 2: "Daļēji mākoņains", 3: "Apmācies",
    45: "Migla", 48: "Sarmas migla",
    51: "Viegls smidzinātājs", 53: "Smidzinātājs", 55: "Stiprs smidzinātājs",
    56: "Lietus ar ledu (viegls)", 57: "Lietus ar ledu (stiprs)",
    61: "Viegls lietus", 63: "Lietus", 65: "Stiprs lietus",
    66: "Ledus lietus (viegls)", 67: "Ledus lietus (stiprs)",
    71: "Viegls sniegs", 73: "Sniegs", 75: "Stiprs sniegs", 77: "Sniega graudi",
    80: "Viegli lietusgrākti", 81: "Lietusgrākti", 82: "Stipri lietusgrākti",
    85: "Sniega gāzieni", 86: "Stipri sniega gāzieni",
    95: "Pērkona negaiss", 96: "Negaiss ar krusu", 99: "Stiprs negaiss ar krusu",
}

SATELLITE_LAYERS = {
    "MODIS Terra – īstās krāsas": "MODIS_Terra_CorrectedReflectance_TrueColor",
    "MODIS Aqua – īstās krāsas": "MODIS_Aqua_CorrectedReflectance_TrueColor",
    "VIIRS SNPP – īstās krāsas": "VIIRS_SNPP_CorrectedReflectance_TrueColor",
    "MODIS Terra – mākoņu augšņu temperatūra": "MODIS_Terra_Cloud_Top_Temperature_Day",
}

COLOR_MAX = "#d1495b"
COLOR_MIN = "#2e86ab"
COLOR_WATER = "#00798c"
COLOR_RAIN = "#4a7fb5"
COLOR_WIND = "#6c757d"


# --------------------------------------------------------------------------
# Datu ielāde
# --------------------------------------------------------------------------
@st.cache_data(ttl=3600, show_spinner=False)
def find_places(name: str) -> list[dict]:
    r = requests.get(GEO_URL, params={"name": name, "count": 5,
                                      "language": "lv", "format": "json"}, timeout=15)
    r.raise_for_status()
    return r.json().get("results", [])


@st.cache_data(ttl=1800, show_spinner=False)
def get_forecast(lat: float, lon: float, days: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    days = min(days, MAX_DETAILED_DAYS)
    r = requests.get(FORECAST_URL, params={
        "latitude": lat, "longitude": lon, "timezone": "auto",
        "forecast_days": days,
        "daily": ("weather_code,temperature_2m_max,temperature_2m_min,"
                  "precipitation_sum,wind_speed_10m_max"),
        "hourly": "temperature_2m",
    }, timeout=20)
    r.raise_for_status()
    j = r.json()
    daily = pd.DataFrame(j["daily"]).rename(columns={"time": "date"})
    daily["date"] = pd.to_datetime(daily["date"])
    hourly = pd.DataFrame(j["hourly"]).rename(columns={"time": "date"})
    hourly["date"] = pd.to_datetime(hourly["date"])
    return daily, hourly


@st.cache_data(ttl=3600, show_spinner=False)
def get_extended(lat: float, lon: float, days: int) -> pd.DataFrame | None:
    """Ilgtermiņa (sezonālā) prognoze – vidējais no ansambļa dalībniekiem."""
    try:
        r = requests.get(SEASONAL_URL, params={
            "latitude": lat, "longitude": lon, "timezone": "auto",
            "forecast_days": days,
            "daily": "temperature_2m_max,temperature_2m_min,precipitation_sum",
        }, timeout=25)
        r.raise_for_status()
        d = r.json()["daily"]
        df = pd.DataFrame({"date": pd.to_datetime(d["time"])})
        for var in ("temperature_2m_max", "temperature_2m_min", "precipitation_sum"):
            cols = [k for k in d if k.startswith(var)]
            if not cols:
                return None
            df[var] = pd.DataFrame({k: d[k] for k in cols}).mean(axis=1)
        return df
    except Exception:
        return None


@st.cache_data(ttl=3600, show_spinner=False)
def get_water_temp(lat: float, lon: float, days: int) -> pd.DataFrame | None:
    """Jūras virsmas temperatūra (dienas vidējā). None, ja punkts nav pie jūras."""
    try:
        r = requests.get(MARINE_URL, params={
            "latitude": lat, "longitude": lon, "timezone": "auto",
            "forecast_days": min(max(days, 1), 8),
            "hourly": "sea_surface_temperature",
        }, timeout=20)
        r.raise_for_status()
        h = pd.DataFrame(r.json()["hourly"])
        h["time"] = pd.to_datetime(h["time"])
        h = h.dropna(subset=["sea_surface_temperature"])
        if h.empty:
            return None
        out = (h.set_index("time")["sea_surface_temperature"]
               .resample("D").mean().reset_index()
               .rename(columns={"time": "date", "sea_surface_temperature": "water"}))
        return out
    except Exception:
        return None


def satellite_url(layer: str, lat: float, lon: float, day: date, span: float) -> str:
    # EPSG:4326, WMS 1.1.1: BBOX = minx,miny,maxx,maxy (lon,lat)
    lat_span = span / 2
    lon_span = span  # platāks kadrs
    bbox = (f"{lon - lon_span:.3f},{lat - lat_span:.3f},"
            f"{lon + lon_span:.3f},{lat + lat_span:.3f}")
    fmt = "image/png" if "Temperature" in layer else "image/jpeg"
    params = {
        "SERVICE": "WMS", "REQUEST": "GetMap", "VERSION": "1.1.1",
        "LAYERS": layer, "STYLES": "", "SRS": "EPSG:4326", "BBOX": bbox,
        "WIDTH": 1024, "HEIGHT": 512, "FORMAT": fmt, "TIME": day.isoformat(),
    }
    return requests.Request("GET", GIBS_URL, params=params).prepare().url


@st.cache_data(ttl=3600, show_spinner=False)
def fetch_image(url: str) -> bytes | None:
    try:
        r = requests.get(url, timeout=30)
        if r.ok and r.headers.get("content-type", "").startswith("image"):
            return r.content
    except Exception:
        pass
    return None


# --------------------------------------------------------------------------
# Grafiki
# --------------------------------------------------------------------------
def base_layout(fig: go.Figure, title: str, ytitle: str) -> go.Figure:
    fig.update_layout(title=title, yaxis_title=ytitle, hovermode="x unified",
                      margin=dict(l=10, r=10, t=50, b=10),
                      legend=dict(orientation="h", y=1.1, x=0))
    return fig


def temp_chart(df: pd.DataFrame, note_from: pd.Timestamp | None) -> go.Figure:
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=df["date"], y=df["temperature_2m_max"], name="Maksimālā",
                             mode="lines+markers", line=dict(color=COLOR_MAX, width=2.5),
                             hovertemplate="%{y:.1f} °C"))
    fig.add_trace(go.Scatter(x=df["date"], y=df["temperature_2m_min"], name="Minimālā",
                             mode="lines+markers", line=dict(color=COLOR_MIN, width=2.5),
                             fill="tonexty", fillcolor="rgba(46,134,171,0.12)",
                             hovertemplate="%{y:.1f} °C"))
    if note_from is not None:
        fig.add_vrect(x0=note_from - timedelta(hours=12), x1=df["date"].max() + timedelta(hours=12),
                      fillcolor="grey", opacity=0.1, line_width=0,
                      annotation_text="Ilgtermiņa tendence (zema precizitāte)",
                      annotation_position="top left")
    return base_layout(fig, "Gaisa temperatūra pa dienām", "°C")


def hourly_chart(h: pd.DataFrame) -> go.Figure:
    fig = go.Figure(go.Scatter(x=h["date"], y=h["temperature_2m"], mode="lines",
                               name="Temperatūra", line=dict(color=COLOR_MAX, width=2),
                               hovertemplate="%{y:.1f} °C"))
    return base_layout(fig, "Stundu temperatūra (pirmās 3 dienas)", "°C")


def bar_chart(x, y, name, color, title, ytitle, unit) -> go.Figure:
    fig = go.Figure(go.Bar(x=x, y=y, name=name, marker_color=color,
                           hovertemplate=f"%{{y:.1f}} {unit}"))
    return base_layout(fig, title, ytitle)


def water_chart(w: pd.DataFrame) -> go.Figure:
    fig = go.Figure(go.Scatter(x=w["date"], y=w["water"], mode="lines+markers",
                               name="Ūdens temperatūra",
                               line=dict(color=COLOR_WATER, width=2.5),
                               hovertemplate="%{y:.1f} °C"))
    return base_layout(fig, "Ūdens (jūras virsmas) temperatūra", "°C")


# --------------------------------------------------------------------------
# Lietotne
# --------------------------------------------------------------------------
st.set_page_config(page_title="Laika prognoze", page_icon="🌦️", layout="wide")
st.title("🌦️ Laika prognoze")

with st.sidebar:
    st.header("Iestatījumi")
    city = st.text_input("Pilsēta", value="Rīga", help="Ievadi pilsētas nosaukumu, piem., Liepāja")
    days = st.slider("Prognozes garums (dienas)", 1, 30, 7)
    st.caption(f"Dienas līdz {MAX_DETAILED_DAYS}: detalizēta prognoze. "
               f"Tālāk (līdz 30): ilgtermiņa tendence ar zemāku precizitāti.")

if not city.strip():
    st.info("Ievadi pilsētas nosaukumu sānjoslā.")
    st.stop()

try:
    places = find_places(city.strip())
except requests.RequestException as e:
    st.error(f"Neizdevās sazināties ar ģeokodēšanas servisu: {e}")
    st.stop()

if not places:
    st.warning(f"Pilsēta “{city}” netika atrasta. Pamēģini citu rakstību.")
    st.stop()


def place_label(p: dict) -> str:
    parts = [p.get("name", ""), p.get("admin1", ""), p.get("country", "")]
    return ", ".join(x for x in parts if x)


with st.sidebar:
    idx = st.selectbox("Atrastās vietas", range(len(places)),
                       format_func=lambda i: place_label(places[i]))
place = places[idx]
lat, lon = place["latitude"], place["longitude"]
st.subheader(f"📍 {place_label(place)}")
st.caption(f"Koordinātes: {lat:.3f}, {lon:.3f}")

try:
    with st.spinner("Ielādēju prognozi..."):
        daily, hourly = get_forecast(lat, lon, days)
except requests.RequestException as e:
    st.error(f"Neizdevās ielādēt prognozi: {e}")
    st.stop()

# Ilgtermiņa daļa (17.–30. diena)
extended_start = None
if days > MAX_DETAILED_DAYS:
    ext = get_extended(lat, lon, days)
    if ext is None:
        st.warning("Ilgtermiņa tendenci (pēc 16. dienas) neizdevās ielādēt; "
                   f"rādu tikai {MAX_DETAILED_DAYS} dienas.")
    else:
        ext = ext[ext["date"] > daily["date"].max()]
        if not ext.empty:
            extended_start = ext["date"].min()
            daily = pd.concat([daily, ext], ignore_index=True)
    if extended_start is not None:
        st.info("Dienām pēc 16. dienas dati ir sezonālās prognozes vidējais — "
                "tie rāda tendenci, nevis precīzu laiku.")

# Kopsavilkuma rādītāji
first = daily.iloc[0]
c1, c2, c3, c4 = st.columns(4)
c1.metric("Šodien maks.", f"{first['temperature_2m_max']:.1f} °C")
c2.metric("Šodien min.", f"{first['temperature_2m_min']:.1f} °C")
c3.metric("Nokrišņi šodien", f"{first['precipitation_sum']:.1f} mm")
c4.metric("Prognozes vid. maks.", f"{daily['temperature_2m_max'].mean():.1f} °C")
if pd.notna(first.get("weather_code")):
    st.write(f"**Šodien:** {WMO.get(int(first['weather_code']), 'Nezināms')}")

tab_temp, tab_water, tab_table, tab_sat = st.tabs(
    ["🌡️ Temperatūra", "🌊 Ūdens temperatūra", "📅 Dienu tabula", "🛰️ Satelīta attēli"])

with tab_temp:
    st.plotly_chart(temp_chart(daily, extended_start), width='stretch')
    left, right = st.columns(2)
    with left:
        st.plotly_chart(bar_chart(daily["date"], daily["precipitation_sum"], "Nokrišņi",
                                  COLOR_RAIN, "Nokrišņu daudzums", "mm", "mm"),
                        width='stretch')
    with right:
        wind = daily.dropna(subset=["wind_speed_10m_max"])
        st.plotly_chart(bar_chart(wind["date"], wind["wind_speed_10m_max"], "Vējš",
                                  COLOR_WIND, "Maksimālais vēja ātrums (līdz 16. dienai)",
                                  "km/h", "km/h"),
                        width='stretch')
    h3 = hourly[hourly["date"] < hourly["date"].min() + timedelta(days=3)]
    st.plotly_chart(hourly_chart(h3), width='stretch')

with tab_water:
    water = get_water_temp(lat, lon, days)
    if water is None:
        st.info("Šajā vietā nav pieejamu ūdens temperatūras datu "
                "(dati ir tikai jūrai un lielākām piekrastes zonām). "
                "Pamēģini piekrastes pilsētu, piem., Liepāja, Ventspils vai Jūrmala.")
    else:
        st.metric("Ūdens temperatūra šodien", f"{water['water'].iloc[0]:.1f} °C")
        st.plotly_chart(water_chart(water), width='stretch')
        st.caption("Avots: Open-Meteo Marine API (jūras virsmas temperatūra, pieejama līdz 8 dienām).")

with tab_table:
    t = daily.copy()
    t["Diena"] = t["date"].dt.dayofweek.map(lambda i: WEEKDAYS[i])
    t["Datums"] = t["date"].dt.strftime("%d.%m.%Y")
    t["Laiks"] = t["weather_code"].map(lambda c: WMO.get(int(c), "") if pd.notna(c) else "Tendence")
    t = t.rename(columns={"temperature_2m_max": "Maks. °C", "temperature_2m_min": "Min. °C",
                          "precipitation_sum": "Nokrišņi mm", "wind_speed_10m_max": "Vējš km/h"})
    st.dataframe(t[["Datums", "Diena", "Laiks", "Maks. °C", "Min. °C", "Nokrišņi mm", "Vējš km/h"]]
                 .round(1), hide_index=True, width='stretch')

with tab_sat:
    st.write("Satelītattēli no NASA GIBS. Attēli parasti ir pieejami par iepriekšējo dienu; "
             "mākoņu dēļ atsevišķos kadros zeme var nebūt redzama.")
    s1, s2, s3 = st.columns(3)
    layer_name = s1.selectbox("Slānis", list(SATELLITE_LAYERS))
    sat_day = s2.date_input("Datums", value=date.today() - timedelta(days=1),
                            min_value=date(2015, 1, 1), max_value=date.today())
    span = s3.slider("Skatījuma platums (°)", 2.0, 30.0, 10.0, step=1.0)
    url = satellite_url(SATELLITE_LAYERS[layer_name], lat, lon, sat_day, span)
    img = fetch_image(url)
    if img:
        st.image(img, caption=f"{layer_name}, {sat_day.strftime('%d.%m.%Y')} — {place.get('name', '')}",
                 width='stretch')
    else:
        st.warning("Neizdevās ielādēt satelītattēlu šim datumam/slānim. Pamēģini citu datumu.")
    st.markdown("Reāllaika attēli: [EUMETSAT](https://view.eumetsat.int/) · "
                "[Sat24 Eiropa](https://www.sat24.com/en/eu) · "
                "[NASA Worldview](https://worldview.earthdata.nasa.gov/)")

st.divider()
st.caption(f"Dati: Open-Meteo.com, NASA GIBS. Atjaunināts {datetime.now():%d.%m.%Y %H:%M}.")
