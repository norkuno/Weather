import json
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime


GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"

WEATHER_CODES = {
    0: "Skaidrs",
    1: "Pārsvarā skaidrs",
    2: "Daļēji mākoņains",
    3: "Apmācies",
    45: "Migla",
    48: "Sar (sasalstoša migla)",
    51: "Viegla smidzināšana",
    53: "Mērena smidzināšana",
    55: "Stipra smidzināšana",
    56: "Viegla sasalstoša smidzināšana",
    57: "Stipra sasalstoša smidzināšana",
    61: "Neliels lietus",
    63: "Mērens lietus",
    65: "Stiprs lietus",
    66: "Neliels sasalstošs lietus",
    67: "Stiprs sasalstošs lietus",
    71: "Neliels sniegs",
    73: "Mērens sniegs",
    75: "Stiprs sniegs",
    77: "Sniega graudi",
    80: "Nelielas lietusgāzes",
    81: "Mērenas lietusgāzes",
    82: "Stipras lietusgāzes",
    85: "Nelielas sniega brāzmas",
    86: "Stipras sniega brāzmas",
    95: "Pērkona negaiss",
    96: "Pērkona negaiss ar nelielu krusu",
    99: "Pērkona negaiss ar stipru krusu",
}

DAY_NAMES = (
    "pirmdiena",
    "otrdiena",
    "trešdiena",
    "ceturtdiena",
    "piektdiena",
    "sestdiena",
    "svētdiena",
)


def fetch_json(url, params):
    request_url = "{}?{}".format(url, urllib.parse.urlencode(params))
    request = urllib.request.Request(
        request_url, headers={"User-Agent": "LatvianWeatherApp/1.0"}
    )
    with urllib.request.urlopen(request, timeout=15) as response:
        return json.load(response)


def search_locations(query):
    data = fetch_json(
        GEOCODING_URL,
        {"name": query, "count": 5, "language": "lv", "format": "json"},
    )
    return data.get("results", [])


def choose_location(locations):
    if len(locations) == 1:
        return locations[0]

    print("\nAtrastas vairākas atrašanās vietas:")
    for index, location in enumerate(locations, start=1):
        details = [
            location.get("admin1"),
            location.get("country"),
        ]
        details = ", ".join(part for part in details if part)
        print("{}. {}{}".format(
            index,
            location["name"],
            " ({})".format(details) if details else "",
        ))

    while True:
        choice = input("Izvēlieties numuru (1-{}): ".format(len(locations))).strip()
        if choice.isdigit() and 1 <= int(choice) <= len(locations):
            return locations[int(choice) - 1]
        print("Lūdzu, ievadiet derīgu numuru.")


def get_forecast(location):
    data = fetch_json(
        FORECAST_URL,
        {
            "latitude": location["latitude"],
            "longitude": location["longitude"],
            "daily": (
                "weather_code,temperature_2m_max,temperature_2m_min,"
                "precipitation_probability_max,wind_speed_10m_max"
            ),
            "forecast_days": 7,
            "timezone": "auto",
        },
    )
    daily = data.get("daily")
    if not daily or not daily.get("time"):
        raise ValueError("Laikapstākļu servisā nav pieejama prognoze šai vietai.")
    return daily


def display_forecast(location, daily):
    place = location["name"]
    if location.get("admin1"):
        place += ", " + location["admin1"]
    if location.get("country"):
        place += ", " + location["country"]

    print("\n7 dienu laika prognoze: {}".format(place))
    print("-" * 76)
    print("{:<18} {:<27} {:>12} {:>12} {:>8}".format(
        "Datums", "Laikapstākļi", "Temp. °C", "Nokrišņi", "Vējš"
    ))
    print("-" * 76)

    for index, date_text in enumerate(daily["time"]):
        date = datetime.strptime(date_text, "%Y-%m-%d")
        day = "{} {}".format(DAY_NAMES[date.weekday()], date.strftime("%d.%m."))
        code = daily["weather_code"][index]
        description = WEATHER_CODES.get(code, "Mainīgi laikapstākļi")
        low = daily["temperature_2m_min"][index]
        high = daily["temperature_2m_max"][index]
        rain = daily["precipitation_probability_max"][index]
        wind = daily["wind_speed_10m_max"][index]
        print("{:<18} {:<27} {:>4}..{:<7} {:>5}% {:>8} km/h".format(
            day, description, round(low), round(high), rain, round(wind)
        ))

    print("-" * 76)
    print("Dati: Open-Meteo (prognoze var mainīties).")


def main():
    print("Laika ziņas 7 dienām")
    city = input("Ievadiet pilsētu: ").strip()
    if not city:
        print("Pilsētas nosaukums ir obligāts.")
        return

    district = input("Ievadiet rajonu (vai nospiediet Enter, lai izlaistu): ").strip()
    query = " ".join(part for part in (district, city) if part)

    try:
        locations = search_locations(query)
        if not locations and district:
            print(
                "Rajonu neizdevās atrast. Meklēšu pilsētu; "
                "prognoze var būt pilsētas centra tuvumā."
            )
            locations = search_locations(city)
        if not locations:
            print("Atrašanās vieta nav atrasta. Pārbaudiet pilsētas nosaukumu.")
            return

        location = choose_location(locations)
        display_forecast(location, get_forecast(location))
    except urllib.error.HTTPError as error:
        print("Laikapstākļu serviss atbildēja ar kļūdu (HTTP {}).".format(error.code))
    except urllib.error.URLError as error:
        print("Neizdevās pieslēgties laikapstākļu servisam: {}".format(error.reason))
    except (json.JSONDecodeError, KeyError, TypeError, ValueError) as error:
        print("Neizdevās nolasīt prognozi: {}".format(error))


if __name__ == "__main__":
    main()
