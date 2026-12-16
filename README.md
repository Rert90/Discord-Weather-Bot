# Discord Weather Bot

Proiectul 31, categoria B, de la cursul de Python (FII). Este un bot de Discord scris în Python care răspunde la slash commands cu informații meteo.

Sunt implementate toate cele 4 faze din enunț:

| Faza | Cerință | Implementare |
|---|---|---|
| 1 | `/weather`, `/forecast` (3 zile), API public, erori tratate | `cogs/weather.py`, `weather_api.py` |
| 2 | Preferințe în baza de date: oraș implicit, unități | `/setcity`, `/setunits` (+ `/settings`), SQLite în `database.py` |
| 3 | `/air`, `/alerts`, `/time` și mesaje de eroare prietenoase | `cogs/weather.py` |
| 4 | Istoric per utilizator, `/history`, notificări zilnice | `/history` (+ `/clearhistory`), `/subscribe`, `/unsubscribe`, task de fundal în `cogs/notifications.py` |

## Comenzi

| Comandă | Ce face |
|---|---|
| `/weather [city]` | Vremea curentă: temperatură, temperatura resimțită, umiditate, vânt, presiune, UV, calitatea aerului |
| `/forecast [city]` | Prognoza pe 3 zile: max/min, șanse de ploaie sau ninsoare, vânt, răsărit și apus |
| `/air [city]` | Indicele de calitate a aerului (US EPA 1–6, UK DEFRA), poluanți (PM2.5, PM10, O₃, NO₂, SO₂, CO) și recomandări |
| `/alerts [city]` | Alertele meteo severe active |
| `/time [city]` | Ora locală, fusul orar și decalajul față de UTC |
| `/setcity <city>` | Setează orașul implicit (orașul e validat prin API) |
| `/setunits <metric\|imperial>` | °C, km/h, mm sau °F, mph, in |
| `/settings` | Arată setările curente |
| `/history [count]` | Ultimele interogări și orașele cele mai căutate |
| `/clearhistory` | Șterge istoricul, după o confirmare cu buton |
| `/subscribe [time]` | Trimite zilnic vremea pentru orașul implicit, prin DM, la ora `HH:MM` a orașului (implicit 08:00) |
| `/unsubscribe` | Oprește notificările zilnice |
| `/help` | Lista comenzilor |

Parametrul `city` este opțional la toate comenzile meteo. Dacă lipsește, botul folosește orașul setat cu `/setcity`. Cât timp scrii numele orașului, Discord îți propune variante (autocomplete prin endpoint-ul `search` al API-ului).

## API-ul meteo

Botul folosește [WeatherAPI.com](https://www.weatherapi.com/), unul dintre API-urile date ca exemplu în enunț. O singură cheie gratuită acoperă tot ce cere proiectul: vremea curentă, prognoza pe 3 zile, calitatea aerului, alertele, fusul orar și căutarea de orașe. Pe OpenWeatherMap, alertele cer abonamentul plătit „One Call”.

## Instalare și rulare

### 1. Creează botul pe Discord
1. Deschide <https://discord.com/developers/applications>, apasă **New Application**, apoi intră la **Bot** și apasă **Reset Token**. Copiază token-ul.
2. Nu trebuie activat niciun *Privileged Gateway Intent*.
3. La **OAuth2 → URL Generator**, bifează scope-urile `bot` și `applications.commands`, plus permisiunile *Send Messages* și *Embed Links*. Deschide URL-ul generat și invită botul pe serverul tău.

### 2. Ia o cheie de la WeatherAPI
Fă-ți cont gratuit la <https://www.weatherapi.com/signup.aspx>. Cheia apare în dashboard.

### 3. Configurează și pornește botul
```powershell
python -m venv .venv
```
```powershell
.venv\Scripts\Activate.ps1
```
```powershell
pip install -r requirements.txt
```
```powershell
Copy-Item .env.example .env
```
Deschide `.env` și completează `DISCORD_TOKEN` și `WEATHER_API_KEY`. Recomandare: pune în `GUILD_ID` ID-ul serverului tău de test. Așa comenzile apar imediat, iar comenzile globale pot apărea abia după un timp. ID-ul îl copiezi cu click dreapta pe server → *Copy Server ID*, după ce activezi Developer Mode în setările Discord.

```powershell
python -m weather_bot
```

### Variabile de configurare (`.env`)
| Variabilă | Obligatorie | Implicit | Descriere |
|---|---|---|---|
| `DISCORD_TOKEN` | da | — | Token-ul botului |
| `WEATHER_API_KEY` | da | — | Cheia WeatherAPI.com |
| `GUILD_ID` | nu | — | Comenzile se sincronizează instant doar pe acest server |
| `DATABASE_PATH` | nu | `weather_bot.db` | Fișierul SQLite |
| `LOG_LEVEL` | nu | `INFO` | `DEBUG`, `INFO`, `WARNING`… |
| `LOG_FILE` | nu | `weather_bot.log` | Fișierul de log (gol = doar consola) |
| `CACHE_TTL` | nu | `300` | Câte secunde sunt păstrate răspunsurile API în cache |

## Teste
```powershell
pip install -r requirements-dev.txt
```
```powershell
python -m pytest
```
Sunt 39 de teste și niciunul nu are nevoie de internet sau de Discord:
- `test_database.py`: preferințe, istoric, abonamente, persistență pe disc;
- `test_weather_api.py`: clientul HTTP rulat contra unui server WeatherAPI fals, local (aiohttp). Acoperă oraș inexistent, cheie invalidă, quota depășită, eroare 5xx, eroare de rețea, cache, deduplicarea alertelor;
- `test_formatting.py`: conținutul embed-urilor, unitățile metric/imperial și limitele Discord (6000 de caractere, 25 de câmpuri…);
- `test_commands.py`: rulează handler-ele comenzilor cap-coadă, cu o interacțiune Discord falsă. Verifică fallback-ul pe orașul implicit, logarea în istoric, abonarea și trimiterea notificării zilnice (inclusiv fallback-ul pe canal când utilizatorul are DM-urile închise).

## Structura proiectului
```
weather_bot/
├── __main__.py          # python -m weather_bot
├── bot.py               # clasa WeatherBot, sincronizarea comenzilor, handler global de erori, logging
├── config.py            # citirea .env
├── database.py          # SQLite: users, command_history, subscriptions
├── weather_api.py       # client async (aiohttp) pentru WeatherAPI, erori tipizate, cache
├── formatting.py        # construirea embed-urilor (funcții pure)
├── common.py            # rezolvarea orașului, autocomplete, fluxul comun al comenzilor
└── cogs/
    ├── weather.py       # /weather /forecast /air /alerts /time
    ├── preferences.py   # /setcity /setunits /settings /history /clearhistory /help
    └── notifications.py # /subscribe /unsubscribe + bucla zilnică
tests/                   # pytest
```

## Detalii de implementare
- **Baza de date** (SQLite) are trei tabele:
  - `users`: orașul implicit, coordonatele lui, fusul orar și unitățile;
  - `command_history`: user, comandă, oraș, succes, timestamp UTC;
  - `subscriptions`: ora notificării, canalul de rezervă și data ultimei trimiteri.
- **Orașul implicit** se salvează cu coordonatele lui (`lat,lon`), ca interogările ulterioare să nimerească exact același loc. Când alegi un oraș din autocomplete, botul trimite API-ului `id:<n>`, o referință exactă la locație.
- **Erorile** au clase separate: `CityNotFoundError`, `WeatherServiceUnavailable` și `WeatherAPIError` pentru cheie invalidă sau quota depășită. Fiecare are un mesaj pentru utilizator, iar erorile neprevăzute sunt prinse de handler-ul global al `CommandTree`. Interogările eșuate apar și ele în istoric, marcate cu ⚠️.
- **Notificările zilnice** pornesc dintr-o buclă `discord.ext.tasks` care rulează în fiecare minut. Ora din abonament se interpretează în fusul orar al orașului implicit. Notificarea pleacă o singură dată pe zi, la ora setată sau după ea, așa că nu se pierde dacă botul a fost oprit exact în minutul respectiv. Dacă DM-urile utilizatorului sunt închise, mesajul apare în canalul din care s-a abonat. Dacă API-ul dă eroare, botul reîncearcă după 15 minute.
- **Cache-ul**: răspunsurile API stau 5 minute în memorie (setarea `CACHE_TTL`), ca să nu consume quota. Erorile nu intră în cache.
