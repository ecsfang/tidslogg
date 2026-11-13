# Tidslogg – installationsguide

Guide för att sätta upp `tidslogg` som en systemd-användartjänst på en ny (Ubuntu/GNOME-)dator.

## 1. Vad tjänsten gör

`tidslogg` är ett Rust-program som körs i bakgrunden och loggar **första och sista aktiva tidpunkt per arbetsdag**, som underlag för tidrapportering.

- Programmet kollar **var 60:e sekund** (`POLL_INTERVAL_SECS`).
- Användaren räknas som aktiv om **skärmen inte är låst** *och* **idle-tiden är under 5 minuter** (`IDLE_THRESHOLD_MS`).
- Idle-tid och skärmlås hämtas via **GNOME:s DBus** (session-bus):
  - `org.gnome.Mutter.IdleMonitor` → `GetIdletime` (all inmatning räknas: mus *och* tangentbord)
  - `org.gnome.ScreenSaver` → `GetActive`
- Helger (lör/sön) loggas inte.
- Loggen skrivs till `~/tidslogg.txt`, **en rad per vecka**.

### Loggformat

Varje rad börjar med veckans måndag, följt av start- och stopptid för mån–fre (11 fält, kommaseparerade):

```
datum-måndag,mån-start,mån-stopp,tis-start,tis-stopp,ons-start,ons-stopp,tor-start,tor-stopp,fre-start,fre-stopp
2026-11-09,08:12,16:45,08:03,17:10,00:00,00:00,00:00,00:00,00:00,00:00
```

`00:00` betyder "ingen aktivitet loggad den dagen". Starttiden sätts bara första gången på dagen, stopptiden uppdateras varje minut som användaren är aktiv.

> **OBS:** Om tjänsten startas mitt på dagen (t.ex. efter en omstart) blir starttiden tidpunkten då tjänsten först såg aktivitet, inte nödvändigtvis när du faktiskt började.

## 2. Krav

| Krav | Kommentar |
|---|---|
| Ubuntu med **GNOME** (Mutter) | Fungerar med både X11 och Wayland. Andra skrivbordsmiljöer saknar de DBus-gränssnitt som används. |
| Rust-verktygskedja | `cargo`, via rustup |
| `libdbus-1-dev`, `pkg-config`, `build-essential` | Behövs för att bygga `dbus`-craten |
| Python 3 + `lxml` + `ezodf` | Bara för hjälpskripten (kalkylarksuppdatering), inte för själva tjänsten |

## 3. Installation steg för steg

### 3.1 Installera beroenden

```bash
# Build tools and the D-Bus development headers
sudo apt update
sudo apt install -y build-essential pkg-config libdbus-1-dev

# Rust toolchain (skip if cargo is already installed)
curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh
source ~/.cargo/env
```

### 3.2 Hämta källkoden

Projektet ligger i `~/Projects/tidslogg`. Kopiera det till den nya datorn (utan `target/`-mappen, den byggs om):

```bash
mkdir -p ~/Projects
# Run on the OLD computer, or copy from a backup/git repository
rsync -av --exclude target/ gammal-dator:~/Projects/tidslogg/ ~/Projects/tidslogg/
```

Projektets filer:

| Fil | Syfte |
|---|---|
| `Cargo.toml`, `Cargo.lock`, `src/main.rs` | Själva tjänsten |
| `edit-tid.sh` | Stoppar tjänsten, öppnar loggen i `vi`, startar tjänsten igen |
| `check-time.py` | Listar vardagar som saknar starttid |
| `insert-time.py`, `update2026.sh` | Skriver in tiderna i kalkylarket (`.ods`) |

### 3.3 Bygg och installera binären

```bash
cd ~/Projects/tidslogg
cargo build --release

# Install the binary where the service file expects it
mkdir -p ~/.local/bin
install -m 755 target/release/tidslogg ~/.local/bin/tidslogg
```

Snabbtest (avbryt med Ctrl+C) – ska skriva ut `Startar med skärmlås-detektering` och sedan skapa/uppdatera `~/tidslogg.txt` en minut senare om det är en vardag:

```bash
~/.local/bin/tidslogg
```

### 3.4 Skapa service-filen

Användartjänster ligger i `~/.config/systemd/user/`. Skapa filen `~/.config/systemd/user/tidslogg.service`:

```ini
[Unit]
Description=Tidslogg - log first and last activity per weekday

[Service]
# %h expands to the user's home directory
ExecStart=%h/.local/bin/tidslogg
# Restart if the program exits (e.g. the session bus was not ready yet)
Restart=on-failure
RestartSec=10

[Install]
WantedBy=default.target
```

> **Obs:** Detta är en rekonstruktion av service-filen, inte originalet. Se avsnitt 6 för hur du hittar den riktiga filen på den gamla datorn.

### 3.5 Aktivera och starta

```bash
# Make systemd pick up the new unit file
systemctl --user daemon-reload

# Start at every login, and start right now
systemctl --user enable --now tidslogg.service

# Check that it runs
systemctl --user status tidslogg.service
```

Starta/stoppa manuellt:

```bash
systemctl --user start tidslogg.service
systemctl --user stop tidslogg.service
systemctl --user restart tidslogg.service
```

### 3.6 (Valfritt) Flytta befintlig logg

Kopiera den gamla loggen så att historiken följer med:

```bash
scp gammal-dator:~/tidslogg.txt ~/tidslogg.txt
```

Gör det **innan** tjänsten startas, eller stoppa tjänsten först (se avsnitt 4).

## 4. Daglig användning

```bash
# Show the current log
cat ~/tidslogg.txt

# List weekdays with a missing start time
python3 check-time.py ~/tidslogg.txt

# Edit the log by hand (stops the service, opens vi, starts the service again)
./edit-tid.sh

# Update the spreadsheet
./update2026.sh
```

**Varför stoppa tjänsten före manuell redigering?** Programmet läser och skriver om *hela* loggfilen varje minut. Om du redigerar filen medan tjänsten körs kan din ändring skrivas över. `edit-tid.sh` hanterar detta åt dig.

### Kalkylarksuppdatering

`update2026.sh` kör:

```bash
python3 ./insert-time.py /home/thomas/tidslogg.txt /home/thomas/Documents/TimeSheets/Timesheet-2026.ods 2026 1 2
```

Argumenten är: loggfil, `.ods`-fil, fliknamn (`2026`), en oanvänd radparameter (`1`) och kolumnen där datumen söks (`2`, alltså kolumn B).

Beroenden för Python-skripten:

```bash
sudo apt install -y python3-lxml python3-ezodf
# If python3-ezodf is not available in your Ubuntu release:
# pip install --user --break-system-packages ezodf lxml
```

Ändra de **hårdkodade sökvägarna** i `update2026.sh` (`/home/thomas/...`) om användarnamnet eller mappen är annorlunda på den nya datorn. Nästa år behöver fliknamn och `.ods`-filen bytas (t.ex. `update2027.sh`).

## 5. Felsökning

**Ingen logg skapas**
Loggen skrivs bara mån–fre. Kontrollera även att tjänsten körs: `systemctl --user status tidslogg.service`.

**Läs tjänstens utskrifter**

```bash
journalctl --user -u tidslogg.service -f
```

**Testa DBus-gränssnitten manuellt** (ska returnera ett tal respektive `(false,)`):

```bash
# Idle time in milliseconds
gdbus call --session --dest org.gnome.Mutter.IdleMonitor \
  --object-path /org/gnome/Mutter/IdleMonitor/Core \
  --method org.gnome.Mutter.IdleMonitor.GetIdletime

# Screen lock status
gdbus call --session --dest org.gnome.ScreenSaver \
  --object-path /org/gnome/ScreenSaver \
  --method org.gnome.ScreenSaver.GetActive
```

Om något av anropen ger fel (t.ex. på KDE, Xfce eller en ren SSH-session) kan tjänsten inte fungera där. Programmet tolkar ett misslyckat idle-anrop som "inaktiv" och loggar då ingenting.

**`Kunde inte ansluta till session-DBus`**
Tjänsten kördes utan en användarsession. Starta den som den inloggade användaren (inte med `sudo`) och använd `systemctl --user`, inte `systemctl`.

**Bygget misslyckas med `dbus-1.pc` / `pkg-config`-fel**
`libdbus-1-dev` eller `pkg-config` saknas: `sudo apt install libdbus-1-dev pkg-config`.

**Tjänsten ska köras även utan inloggning?**
Det ska den inte. Programmet behöver GNOME-sessionen för att mäta aktivitet, så den startar vid inloggning (inte via `loginctl enable-linger`).

## 6. Hitta service-filen på den gamla datorn

Om du vill kopiera originalet i stället för att använda mallen i 3.4:

```bash
# Print the unit file and the path it was loaded from
systemctl --user cat tidslogg.service

# Or show just the file path
systemctl --user show -p FragmentPath tidslogg.service

# Fallback: search the usual locations
ls ~/.config/systemd/user/ /etc/systemd/user/ /usr/lib/systemd/user/ 2>/dev/null
```

Den ligger med stor sannolikhet i `~/.config/systemd/user/tidslogg.service`. Klistra in innehållet här så blir guiden komplett:

```ini
# Paste the original tidslogg.service here
```

## 7. Snabbreferens (ny dator, kortversion)

```bash
sudo apt install -y build-essential pkg-config libdbus-1-dev
curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh && source ~/.cargo/env

cd ~/Projects/tidslogg
cargo build --release
install -D -m 755 target/release/tidslogg ~/.local/bin/tidslogg

# Create ~/.config/systemd/user/tidslogg.service (see section 3.4)
systemctl --user daemon-reload
systemctl --user enable --now tidslogg.service
systemctl --user status tidslogg.service
```
