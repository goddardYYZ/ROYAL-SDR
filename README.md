<p align="center"><img src="assets/banner.svg" alt="ROYAL SDR" width="720"></p>

# ROYAL SDR

![Version](https://img.shields.io/badge/version-1.12.26.1-gold) ![Platform](https://img.shields.io/badge/platform-Linux-black) ![Python](https://img.shields.io/badge/python-3.8%2B-blue) [![Tests](https://github.com/goddardYYZ/ROYAL-SDR/actions/workflows/ci.yml/badge.svg?branch=kitty-testing)](https://github.com/goddardYYZ/ROYAL-SDR/actions/workflows/ci.yml?query=branch%3Akitty-testing)

**One receiver. Eight ways to explore the spectrum.**

ROYAL SDR is a black-and-gold, keyboard-driven Linux terminal application for USB RTL-SDR receivers. Receive-only, local processing, no account required.

## Installation (recommended)

The same interactive installer is available for all four active branches. It supports Debian, Ubuntu and Linux Mint and installs each build into its own checkout. Download from **main**, review, and run as your normal user (not with sudo):

```bash
curl -fL https://raw.githubusercontent.com/goddardYYZ/ROYAL-SDR/main/install.sh -o royal-sdr-install.sh
bash royal-sdr-install.sh
```

Choose the build you want:

| Menu | Branch | Build | Launch | Demo |
| --- | --- | --- | --- | --- |
| 1 | [main](https://github.com/goddardYYZ/ROYAL-SDR/tree/main) | GNOME / native stable | `royal-sdr` | `royal-sdr --demo` |
| 2 | [main-testing](https://github.com/goddardYYZ/ROYAL-SDR/tree/main-testing) | GNOME / native development | `royal-sdr-main-testing` | `royal-sdr-main-testing --demo` |
| 3 | [kitty-main](https://github.com/goddardYYZ/ROYAL-SDR/tree/kitty-main) | Kitty stable, native graphics | `royal-sdr-kitty` | `royal-sdr-kitty --demo` |
| 4 | [kitty-testing](https://github.com/goddardYYZ/ROYAL-SDR/tree/kitty-testing) | Kitty development | `royal-sdr-kitty-testing` | `royal-sdr-kitty-testing --demo` |

If the command is not on PATH, prefix it with `~/.local/bin/`. Approve the APT dependency installation when requested. Only the two Kitty builds install Kitty and offer their optional Pillow, Skyfield and aircraft database dependencies. The GNOME/native builds run in your current terminal and do not install or automatically launch Kitty. They do not require GNOME Terminal specifically.

### Updating an existing installation

Download and rerun the installer using the same command above. Select the installed build, then **3 (Update / repair installation)** in its submenu. Existing installations can be launched directly from that submenu without APT, sudo, internet or a Git pull.

Each branch has a separate checkout under `${XDG_DATA_HOME:-$HOME/.local/share}/royal-sdr/repos/`, and an independent settings/cache namespace:

| Branch | Settings/cache namespace |
| --- | --- |
| main | `royal-sdr` |
| main-testing | `royal-sdr-main-testing` |
| kitty-main | `royal-sdr-kitty` |
| kitty-testing | `royal-sdr-kitty-testing` |
| testing (legacy) | `royal-sdr-testing` |

Settings are under `${XDG_CONFIG_HOME:-$HOME/.config}/<namespace>/settings.json`; namespaced caches and captures use the corresponding XDG cache/data directories. The FM decoder helper binaries are shared. The installer refuses to overwrite unrelated or locally modified checkouts. It does not change your system terminal defaults.

### Development branches and migration

- **main** is the stable GNOME/native build.
- **main-testing** is the GNOME/native development branch. Tested GNOME changes can be promoted to main.
- **kitty-main** is the stable Kitty branch, retaining native photographs, embedded previews, satellite tools and the newer ADS-B features.
- **kitty-testing** is the Kitty development branch, created from the former testing branch with its complete commit history. Test Kitty changes here before promoting to kitty-main.
- The old **testing** name is retired from the installer; the old remote ref may remain temporarily until removed. Existing local checkouts, launchers and data are not deleted or automatically migrated. Install option 4 to use `royal-sdr-kitty-testing`, with independent settings. Install option 3 for the Kitty stable build.

For manual clones, branch detection handles the named branches automatically. If running an unlabelled source archive or detached checkout, set `ROYAL_SDR_CHANNEL` to its intended branch explicitly. The installer needs Bash, APT, sudo and internet for installation/repair. It does not add third-party APT repositories, modify kernel drivers or forcibly stop services.

### Kitty launch behaviour

On a local interactive desktop, `royal-sdr-kitty-testing` automatically opens Kitty or reuses the current Kitty window. SSH, headless sessions, multiplexers, piped commands, `--version` and `--help` stay in the current terminal. To opt out for one launch, run `ROYAL_SDR_TERMINAL=current royal-sdr-kitty-testing`. For a manual clone, run `bash launch.sh`.

## Features

| Mode | Function |
| --- | --- |
| FM | Stereo audio, RDS/RBDS, IQ receiver, adaptive stereo, live multiplex spectrum, gain optimization |
| AM | Broadcast AM on compatible hardware and VHF airband |
| ADS-B | Live local 1090 MHz aircraft table and airport-centered radar, altitude colors, callsigns and legend |
| Scanner | Spectrum sweeps, peak detection and tune-to-signal |
| Satellites (testing) | Orbital tracking, upcoming passes, FM reception, SSTV audio and LRPT IQ capture |
| Airband | Worldwide airport-code and geographic lookup, GPSD, Wi-Fi or manual location |
| Antenna Lab (testing) | Fixed-gain reception profiles, comparison, CSV export and calibrated S11 import |
| Morse Decoder (testing) | Live CW, audio input, WAV and typed Morse to scrolling text |

Python 3.8+ with curses; optional NumPy/SciPy for IQ FM. One receiver mode at a time. Airport data are downloaded on first use and cached for offline lookup.

## Manual installation (alternative)

The installer above is preferred, especially for stereo/RDS and ADS-B. For basic reception or development:

```bash
sudo apt update
sudo apt install git python3 rtl-sdr pulseaudio-utils python3-numpy python3-scipy
git clone --branch kitty-testing --single-branch https://github.com/goddardYYZ/ROYAL-SDR.git
cd ROYAL-SDR
bash launch.sh --demo
bash launch.sh
```

Install `dump1090-mutability` if available, or a compatible RTL-enabled readsb for ADS-B. Do not enable decoder autostart if you intend to use the dongle exclusively in ROYAL SDR. Audio uses paplay, aplay or SoX play. Optional stereo/RDS helpers are installed most easily using the recommended installer. Demo mode uses synthetic data, needs no receiver, and does not save settings.

## Controls

Home: Up/Down, Enter, or shortcuts 1–9 and 0. Q quits; Esc returns to the previous screen or exits at home. E opens backend logs on receiver screens. Terminal size: at least 78 columns by 24 rows; 100×30 recommended. UTF-8 terminal recommended.

### Antenna Lab (testing)

Open **9**. No extra hardware is needed for reception profiling. Connect the antenna to the RTL-SDR, keep the receiver gain fixed and press **S** to take three `rtl_power` sweeps. Each frequency bin is reported as the median of the three sweeps. Use **B** for preset ranges (FM, airband, 2m, weather, 70cm, ADS-B vicinity or broad VHF/UHF), **R** for a custom 24–1766 MHz range and **G** for manual tuner gain (default 20 dB, rounded by the tuner to a supported gain). The requested bin width is not necessarily the exact FFT spacing. Actual coverage depends on your dongle. Broad scans can take several minutes. Space cancels without discarding a previous result; Esc returns home and releases the receiver.

- **N** saves the active profile under an antenna/position name; **L** loads a saved test.
- **C** selects a compatible saved reference, overlays its trace and reports the median observed power change for reception scans. Comparisons require the same actual frequency grid and requested receiver settings (device index, gain, PPM, scan settings); use the same physical dongle, antenna position/polarization, cable, location and similar time/conditions. **F** places a frequency marker on the nearest measured bin (e.g. 1090 MHz), including the current vs reference reading; **X** clears the reference and marker.
- **E** exports raw frequency/power observations or imported S11 readings to CSV. Files are stored under `${XDG_DATA_HOME:-$HOME/.local/share}/royal-sdr-kitty-testing/antenna-lab/`. Demo mode uses synthetic reception and S11 data (I displays a synthetic S11 profile), and only saves profiles in memory; real file import and export are disabled.
- **I** imports a local, calibrated NanoVNA (or other VNA) Touchstone 1.x `.s1p` export, with header e.g. `# MHz S RI R 50` (RI, MA or DB supported; 50 ohms only). Display the minimum measured SWR, return loss, impedance, sampled contiguous SWR <= 2 interval around that minimum and approximate reactance-zero crossings. The app does not control the NanoVNA over USB or calibrate it. Calibrate at the antenna connection plane and disconnect the antenna from the radio before using a VNA. Do not transmit into the RTL-SDR or VNA. Files with invalid/non-passive-limit values are rejected; use an appropriate calibrated sweep.

**Reception scan limitations:** ambient signal strength and noise, local propagation, tuner frequency response, gain and interference all affect the result. The strongest observed bin is **not** the antenna's tuned frequency, antenna gain, calibrated dBm or SWR. Compare known, consistent signal sources at identical settings; a median increase across a band is not proof of better reception (it could be interference). A VNA is needed for direct complex impedance measurements; a calibrated noise source and RF bridge could support scalar return-loss measurements in a future version. Even low SWR does not prove radiating efficiency.

The terminal graph preserves strong reception peaks or S11 match dips when compressing bins for display. The sample grid and full values are retained in JSON and CSV. Hardware reception and analyzer imports still need physical validation.

### Morse Decoder (testing)

Open menu **0**. Receive-only International Morse code to text. Set the actual carrier frequency with **F** (MHz), the expected audible tone with **T** (300–1500 Hz, default 700 Hz), character speed with **V** (5–35 WPM, default 18) and the tone level threshold with **G** (-90 to -10 dBFS, default -55). Stop with Space before changing settings.

| Key | Input / control |
| --- | --- |
| S | Start live CW from the RTL-SDR. The backend tunes below the carrier by the selected audio tone using experimental rtl_fm USB demodulation. |
| A | Explicitly start the default ALSA microphone/line audio input (optional `alsa-utils` / `arecord`). No audio file is saved. |
| W | Decode a local 16-bit uncompressed PCM WAV (8–96 kHz, mono or stereo; left channel used). |
| D | Feed a synthetic Morse signal through the decoder, without using radio or audio hardware. |
| P | Translate pasted dots and dashes, spaces between letters and / between words. |
| Space | Stop input and retain completed decoded text. |
| C | Clear the current transcript. |
| Esc | Return home and release the input. |

For RTL-SDR CW the dongle and driver must support the selected RF frequency. Settings' gain, device index and PPM apply; compatible HF hardware/driver or direct sampling may be needed at HF. Do not transmit into the dongle. Use accurate tuning and choose the appropriate antenna. An FM-only handheld can feed audible modulated Morse to the computer's microphone (A); it is not automatically a true CW/SSB receiver. Use a suitable receive-only audio connection if using a cable.

The decoder uses a pure-Python narrow tone detector with level/contrast gating and debounced timing against the selected speed; it implements standard character timing and basic International Morse letters, numbers and common punctuation ([ITU-R M.1677](https://www.itu.int/rec/R-REC-M.1677-1-200910-I)). It is not an automatic signal finder, audio player, or automatic speed detector. Weak signals, incorrect speed/pitch, noise, nearby signals, drift, irregular spacing and fading can produce wrong or unknown characters; experimental RTL USB demodulation may also admit image signals. Tune/adjust the gate and speed as needed. Text is kept in memory (last 4096 characters) until cleared or the program exits. Demo mode never opens physical inputs or local WAV files.

### FM / AM / NFM radio

- Left/Right: coarse tuning. Brackets: fine tuning.
- F: direct frequency entry. Use e.g. `99.9 MHz`, `680 kHz`, `121.5 MHz`. Default unit is shown in the prompt. Ctrl+U clears the input; Enter confirms.
- + / -: volume. M: mute. Space: stop/start. R: retry.
- S: save named station. L: list saved stations; Enter tunes and D deletes.
- FM supports 48 kHz two-channel output via stereodemux and RDS/RBDS via redsea. Without stereodemux, the legacy 32 kHz mono receiver remains available. AM/NFM use 24 kHz PCM. The meter measures demodulated audio, not calibrated RF strength. AM supports compatible HF hardware and VHF airband tuning. NFM listening is accessible via the scanner.

### FM stereo and broadcast text

From the FM screen, press **T** to switch stereo/mono output without losing RDS when the enhanced decoder is running. Press **D** to switch de-emphasis between 75 microseconds (Canada/USA default) and 50 microseconds (most of Europe); this restarts the receiver. Mono reduces stereo-subcarrier noise on weak stations. Press B to cycle stereo separation through 25%, 50% (default), 75%, and 100%; this changes the stereo difference level without restarting. Press G to adjust tuner gain while on the FM screen (restarts reception). The RDS screen reports decoded groups, block error rate (BLER) when supplied by redsea, and partial station/text values prefixed with ~. Zero groups means no usable RDS groups yet; a high BLER indicates decoding errors, not a calibrated RF signal-strength measurement. Try 20, 30 and 40 dB gain and reposition the antenna. The legacy mono path still cannot decode RDS. The stereo label indicates the selected output mode, not verified pilot lock.

The enhanced receiver defaults to `rtl_sdr` at 2.4 MS/s and a streaming NumPy/SciPy channel filter and FM discriminator, yielding 192 kHz multiplex samples. The older `rtl_fm` multiplex path remains selectable. It uses [stereodemux](https://github.com/windytan/stereodemux) for 48 kHz stereo audio, and [redsea](https://github.com/windytan/redsea) for RDS/RBDS. Station name (PS), program type, RadioText and artist/title (RT+ where broadcast) are displayed. Text is received over the air, not from a streaming service. Stations may send only some fields or none; decoding can take time and needs a clean signal. Redsea uses partial output and BLER reporting; North American RBDS labels are selected with 75 microsecond de-emphasis. Changing stations clears old metadata. The legacy mono path has no RDS.

To install the optional FM helpers, download the current installer from main, select your installed channel, then **Update / repair installation** if already installed. Accept the FM decoder build prompt. The installer uses distro compiler/development packages, builds upstream stereodemux master and redsea v1.0.1 without root, and copies the binaries into `${XDG_DATA_HOME:-~/.local/share}/royal-sdr/fm-tools/`. The IQ path requires NumPy/SciPy; the installer installs their distro packages when available. If a build fails, consult the upstream build instructions; legacy mono remains available if stereodemux is absent. Diagnostics reports helper availability. Actual stereo separation and live RDS reception have not yet been verified on physical hardware.

### IQ receiver and live FM analyzer

Run the updated installer and select Update / repair to install `python3-numpy python3-scipy` if needed. The IQ path tunes 250 kHz above the desired station to avoid center DC, translates digitally, filters the RF channel, and demodulates at 480 kHz before resampling the un-deemphasized multiplex to 192 kHz. The audio and RDS decoders receive the same multiplex, before audio low-pass and de-emphasis. The stereo and RDS helper binaries are still needed for their respective features.

While listening to FM:

| Key | Action |
| --- | --- |
| P | Toggle live multiplex analyzer; reception continues |
| W | Cycle nominal RF filter widths (160, 180, 200, 220, 240, 280 kHz); retunes |
| A | Toggle adaptive stereo blending |
| O | Test auto, 20, 30, 40, 49.6 dB gain for about 3.5 seconds each; audio temporarily muted |
| C / Esc | Cancel an active gain trial and restore previous gain |
| X | Switch between IQ DSP and rtl_fm multiplex receiver; retunes |
| B | Cycle maximum stereo separation |
| T | Force mono or re-enable stereo |

The analyzer reports ADC RMS in dBFS, observed peak-to-peak sample span, percentage of samples on ADC rails, 19 kHz pilot contrast, 57 kHz RDS band contrast and a relative 0–80 kHz multiplex spectrum. These are not calibrated RF power/SNR, validated stereo lock or proof of an RDS transmission. Adaptive blend conservatively limits the selected stereo separation according to pilot contrast. Gain optimization selects the best median pilot contrast score with penalties for rail hits and low ADC level; it is not a guarantee of optimum RDS or audio quality. The chosen gain is saved globally like other receiver gain changes. Gain testing does not run continuously. Demo metrics are simulated.

The original mono receiver remains available when the stereo helper is missing. If NumPy/SciPy or rtl_sdr is absent, the enhanced receiver falls back to rtl_fm. If IQ processing fails during reception, use X and R to retry with the original multiplex path. CPU load, driver compatibility and physical reception still need validation.

### Civil VHF airband

Open menu **7**. Press A for an airport code, C for geographic browsing, G for automatic positioning (GPS first, Wi-Fi fallback if authorized), W for Wi-Fi only, or L to enter latitude and longitude in decimal degrees. The program lists airport voice channels within 100 km by default, sorted by airport distance. R changes the radius (1–500 km); U refreshes the directory using the current location. Select with Up/Down and Enter to listen in AM; Esc returns to the list. F tunes manually without downloading data.

**Airport code:** Press A and enter a three-letter IATA or four-letter ICAO code, such as YYZ or CYYZ for Toronto Pearson. Lookup is case-insensitive. The selected airport's coordinates become the search center for the existing radius-based frequency list. Unknown or ambiguous codes are reported instead of silently choosing an airport.

**Browse by location:** Press C, then select a country, state/province/region, city/municipality and airport. For example, Canada > Ontario > Toronto > CYYZ (YYZ), if listed under Toronto in the directory. Up/Down and Page Up/Down navigate; Enter selects; S filters the current list by name or code; C clears the filter; Esc goes back one level; U refreshes the directory. Selecting an airport uses its coordinates as the search center, not a live GPS fix or the city's exact center. The browser uses the municipalities served by the airports, rather than a complete worldwide city gazetteer. Counts refer to indexed airports, including those without listed voice frequencies.

Airport code and geography lookup use the same local cache. Geographic browsing downloads the country and region names from OurAirports on first use, upgrading older caches as needed; subsequent searches work offline. Existing cached data are retained if an upgrade fails. Demo mode includes simulated examples for YYZ, YTZ, YVR and JFK. No new dependencies are required.

Optional USB GPS: install `gpsd gpsd-clients` (Debian/Ubuntu), connect a GNSS receiver and ensure GPSD is running on localhost port 2947. Check `cgps -s` for a valid 2D/3D fix. GPSD setup depends on the receiver and distro. The RTL-SDR itself does not provide GPS fixes. If no GPS is available or the fix times out, the app can try Wi-Fi positioning with your permission, or use L for manual coordinates.

**Wi-Fi positioning (optional):** On Linux systems using NetworkManager, ensure Wi-Fi is enabled and `nmcli` is installed (Ubuntu/Debian package `network-manager`; do not replace a working network stack just for this feature). Check `nmcli device status`. Press G and authorize Wi-Fi fallback for the current session, or W to skip GPS. A valid GPS fix always takes precedence in automatic mode. No API key is required.

The app scans local access-point BSSIDs using nmcli and sends up to 20 distinct globally administered access-point MAC addresses over HTTPS to [beaconDB](https://beacondb.net/). Signal percentages are used only to rank the access points. No SSIDs, passwords, or GPS coordinates are included in that request. The provider receives your IP address as part of the connection; see its [privacy notice](https://beacondb.net/privacy/). Wi-Fi lookup is opt-in per session, requires internet, and does not run continuously or submit training data. The app requests no IP/cell fallback and rejects explicitly marked fallback results and reported accuracy worse than 10 km. The display shows the provider's estimated accuracy; this is not a guaranteed error bound. Coverage varies and a Wi-Fi fix is not guaranteed. If unavailable, use airport-code lookup (A), geographic browsing (C) or manual location (L). Testing builds report distinct failure reasons, including HTTP status, insufficient database matches, network timeouts, invalid responses and coarse estimates. These diagnostics do not display access-point identifiers. Demo mode simulates both GPS and Wi-Fi without accessing hardware or the network.

The first real lookup downloads the worldwide [OurAirports public-domain data](https://ourairports.com/data/) over HTTPS. The parsed directory is cached in `${XDG_CACHE_HOME:-~/.cache}/royal-sdr/airband.json` (main) or `royal-sdr-testing/airband.json` under the same cache root (testing); subsequent searches using manual coordinates, GPS, cached airport codes or cached geography work offline. Coordinates are not sent to the airport directory provider or saved to disk by Royal SDR; Wi-Fi positioning separately shares access-point identifiers as described above. The download host can see ordinary network metadata such as IP address. Demo mode uses synthetic channels without GPS, network or SDR hardware.

Only civil VHF voice entries from 118 MHz inclusive to 137 MHz exclusive are shown. Frequency values are used as supplied; 8.33 kHz channel-designator conversion is not implemented. Directory coverage and accuracy vary; airport distance is not reception range. Not an authoritative aviation source or suitable for navigation or safety-critical use. Observe local laws regarding reception and disclosure. The receiver is receive-only.

Main and testing use separate launchers, settings and airport caches.

### Aircraft

Live local 1090 MHz Mode S / ADS-B table. ICAO, callsign, altitude, ground speed, position, First Seen (earliest archived UTC reception date, DD/MMM/YYYY), message age and counts when reported. Missing data display as dashes. Up/Down scrolls; R restarts. A suitable 1090 MHz antenna and unobstructed placement improve reception. No online flight data are used. The decoder runs locally without enabling network ports.

#### Local aircraft history (Kitty testing)

History is recorded automatically from decoder snapshots (sampled about once per second) while the ADS-B receiver runs, including decoded aircraft without GPS positions or outside the radar radius. Press **H** from the table or radar to browse a persistent, searchable archive sorted by latest detection. The archive retains each decoded address, first and last reception times (UTC), last available identification and telemetry, separate reception encounters, and one record per reported UTC reception date. Select an aircraft and press **Enter** to see its encounters, then **D** to toggle its daily sightings log. A gap of at least five minutes between detections starts a new encounter; these are receiver encounters, not verified individual flights.

- **Up/Down**, **Page Up/Down**: navigate the archive; **Enter**: encounter details; **D** (inside details): toggle dates/encounters.
- **F**: search address, broadcast callsign, registration or type; **C**: clear search; **R**: refresh; **Esc**: back.
- The existing AGE column stays in seconds; FIRST SEEN shows the earliest measured UTC reception date from the persistent archive (DD/MMM/YYYY, e.g. 20/DEC/2026), not the latest contact date. Unknown reception dates are shown as a dash. History retains first/last times for each encounter and each detected UTC day. Existing archives are upgraded in place using their known first/last reception timestamps; previously unrecorded intermediate dates cannot be recovered.
- Records persist across restarts in `${XDG_DATA_HOME:-$HOME/.local/share}/royal-sdr-kitty-testing/adsb-history.sqlite3`. No network or additional dependencies are required. This is a local encounter archive, not a continuous flight-path recording. Data is kept until you remove the database while ROYAL SDR is closed. Demo data stays in memory only.

#### ADS-B Observatory (Kitty testing)

From the ADS-B table or radar, press **X** to open the Observatory, then **2** for Coverage. In the live table, **L** opens manual receiver coordinates directly and **G** opens Coverage and requests GPSD. L in radar view still toggles callsigns. Reception continues while browsing.

- **1 Collection:** browse unique aircraft grouped by ICAO type or inferred airline (T toggles grouping), S orders by rarity within your collection, F searches names/type/model, Enter opens a group's aircraft. Uses existing history and the optional local aircraft database; unknown types remain unknown and airlines are inferred from the latest callsign. R refreshes the collection. No network lookup is made by this screen.
- **2 Coverage:** a north-up polar map of occupied reception cells (15-degree sectors, 10 km distance bins). Shade indicates counts of sampled positions, not radio-message counts or signal strength. Outer ring automatically scales to the furthest observation. Empty cells mean no recorded detections, not proven reception dead zones.
- **3 Records:** unique aircraft, today's sightings and new aircraft, busiest recorded UTC day, peak simultaneous fresh aircraft (message age under 10 seconds), longest uninterrupted decoder-snapshot session (a gap over 10 seconds breaks it), furthest eligible horizontal reception, and collection/range milestones. Peak and session records start with this release; totals include existing history.

**Receiver location is independent of the radar airport.** Coverage and distance records are suspended by default. On Coverage, press **L** and enter the actual receiver's latitude,longitude (decimal degrees), or **G** for a timestamped 2D/3D GPSD fix from localhost. GPS automatically refreshes, expires after 10 seconds and pauses on failure. C pauses recording; [ / ] browse old sites; A follows the active site. Manual coordinates remain selected for this ADS-B session, even if the decoder temporarily stops. Leaving ADS-B for the home menu clears the source. A restart of the decoder preserves the entered location. Coverage displays a distinct waiting/idle state and GPS errors; no valid coordinates or eligible aircraft samples means no range records. Receiver locations and coverage stay in the local history database. GPS sites within 100 m of an anchor share bins, but range calculations use the actual fresh fix; different manual locations (more than 2 m apart) and moved GPS sites get separate maps. Exact receiver and aircraft coordinates associated with a range record are retained locally. Airport selection and Wi-Fi estimates never provide coverage coordinates.

Only fresh measured position ages (at most 5 seconds including snapshot lag), recent messages and valid reported coordinates contribute. Positions before location activation, derived MLAT/TIS-B positions and distances over 1000 km are excluded. GPS samples must be within five seconds of the fix. Coverage is horizontal great-circle distance, not slant range or antenna gain. Old aircraft history has no historical receiver coordinates and is not backfilled into coverage. Non-spatial records and aircraft collection continue without coordinates. Demo data stays in memory; G supplies a simulated GPS fix. No new software dependencies are required.

#### ADS-B radar

Open menu **3**. The existing aircraft table is still the default. Press **M** to toggle the north-up radar. Press **A** and enter YYZ or CYYZ (or any indexed IATA/ICAO code) to center the radar on that airport. Press **C** to use the same country > region > municipality > airport browser as Airband. Selecting an airport opens the radar without restarting the decoder or altering Airband's search location. The airport directory is cached and the first lookup may require internet.

| Key | Action |
| --- | --- |
| M | Toggle radar/table |
| A | Center on airport by code |
| C | Browse for a center airport |
| + / - | Zoom in/out: 10, 25, 50, 100 or 200 km radius |
| Up/Down | Select aircraft on radar; scroll in table |
| L | Toggle callsign labels above aircraft (default off) |
| V | Toggle radar legend (default on) |
| T | Toggle tracked aircraft sidebar (default off; testing branch) |
| I | Open selected aircraft information |
| H | Browse local aircraft history |
| X | Open ADS-B Observatory |
| B | View selected aircraft's native terminal photograph |
| N | Toggle opt-in online enrichment |
| U | Download/update offline aircraft database |
| P | Toggle the highlighted aircraft's flight trail (default off; testing branch) |
| Z | Reset range to 50 km |
| R | Restart receiver |
| E | View receiver logs |
| Esc | Radar to table, then home |

The outer and inner range rings represent the full and half radius. The center is marked +, arrows show reported ground track (not nose heading), and o indicates unknown track. Aircraft markers and optional callsign labels are color-coded by reported barometric altitude (feet), using the legacy altitude field if needed. Ground is gray, below 10,000 ft green, 10,000–19,999 ft cyan, 20,000–29,999 ft blue, 30,000 ft and above magenta, and unknown altitude white. Basic terminal palettes may substitute colors; the on-screen legend shows the actual colors. This is reported altitude, not height above the airport. The selected aircraft is shown in inverse video, preserving its altitude color, with callsign/ICAO, distance, bearing, altitude, speed and position age below the map. L toggles callsigns (ICAO hex when unavailable); labels appear one row above symbols wherever they fit without covering other aircraft or compass marks. The selected aircraft has priority, then nearer aircraft; the screen shows how many labels fit. V toggles the legend to free map space. Both preferences are saved. Positions older than 60 seconds, invalid coordinates, or positions outside the range are omitted from radar; aircraft without coordinates remain available in the table. Closely spaced aircraft can overlap on the terminal grid; use the arrow keys to inspect each aircraft. The terminal cell aspect ratio is approximate; a taller terminal gives a larger plot.

**Tracked aircraft sidebar (testing):** Press T to show or hide the left-hand list, independently of the right-hand legend. It lists all aircraft with messages received in the last 60 seconds, including those outside the map radius or without a usable position. Aircraft with unknown signal age are listed last. Both ADS-B aircraft lists prioritize fresh signals (`seen` under 10 seconds). Fresh aircraft are sorted by ascending great-circle distance from the selected radar airport (regardless of map radius), or by ascending reported barometric altitude if no airport is selected. Ground aircraft come first in altitude order. Fresh aircraft with unknown or stale positions, or unknown altitude in altitude mode, appear last within the fresh group. ICAO ID breaks ties. Signals aged 10 to under 60 seconds follow in newest-message-first order; unknown signal ages come last. Receiver and display refresh rates are unchanged. Callsigns fall back to ICAO hex, colors reflect altitude, and age is shown in seconds. `+` means a recent in-range position is available; `-` means not plotted. Up/Down selects in list order and scrolls automatically; selection follows ICAO ID as the list reorders. The selected aircraft is highlighted on the map when plottable, and P shows only its flight trail. With the list hidden, selection follows the same priority order among plotted aircraft. The preference is saved. Both sidebars can be hidden to maximize map space.

**Aircraft information (testing):** Press I on the selected aircraft in the radar or table to open its information page. The receiver continues collecting messages, and live telemetry updates while the page is open. If contact is lost, the page explicitly shows the last snapshot as not live. The full aircraft table displays ICAO hex, broadcast callsign, airline, ICAO aircraft type, route, altitude, ground speed, latitude, longitude, first archived reception date in UTC and signal age, alongside the total received message count. Age is the final column; track is available on the radar and aircraft information page instead. The separate Flight column is removed to avoid duplicating callsigns; inferred flight identifiers remain available in the radar sidebar and information page. When a radar airport is selected, the table also displays DIST(km), the horizontal great-circle distance from the airport to the latest usable reported aircraft position, rounded to one decimal place. Aircraft outside the radar radius still have a distance; missing or stale positions display a dash. The distance column is hidden when no airport is selected. At widths of 106 columns or more (115 with distance), each aircraft uses one line; narrower terminals use two lines so no columns disappear. T toggles the radar sidebar only. The sidebar uses two lines per aircraft to fit the minimum 78-column terminal; airline names may be shortened.

The optional local database is installed through the testing installer or refreshed by U on the ADS-B screen. It indexes aircraft registration/type/model/year/owner from the [tar1090-db CSV export](https://github.com/wiedehopf/tar1090-db) (contains information from [Mictronics Aircraft Database](https://github.com/Mictronics/aircraft-database), [ODC-BY 1.0](https://opendatacommons.org/licenses/by/1-0/)) and airline ICAO/IATA designators from [OpenFlights](https://openflights.org/data) ([ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/)). The local index is not distributed with ROYAL SDR. It is stored in the channel's XDG cache and can work offline after downloading. Names and registrations may be incomplete or outdated. Airline is inferred from the broadcast callsign prefix, not necessarily the registered owner or marketing carrier. A trailing ~ marks an inferred IATA flight identifier, not a verified published flight number; tactical callsigns are displayed as broadcast.

Online enrichment is OFF by default. Press N to explicitly enable it for your current session. [HexDB](https://hexdb.io/) permits free private hobby use under its [terms](https://hexdb.io/terms); public-facing use requires an appropriate paid plan. Set `HEXDB_API_KEY` in your environment if you have a plan; never commit a key or share it. No key is bundled. The private-use confirmation is intended only for a personal receiver that meets those terms, not a public deployment. Only validated aircraft hex IDs and callsigns are sent to HexDB, never position, history or receiver coordinates. One background request at a time, at least 1.5 seconds between requests; errors back off and results (including misses) are held in a bounded in-memory cache for up to 24 hours. N disables new requests; cached results can remain visible. Route matches are historical database estimates, not verified flight plans, live schedules or ETAs. Missing fields show a dash, and the info page shows route update dates when available. O opens the provider's photo link in the desktop browser, without downloading photo files. R refreshes telemetry without bypassing the API cache; Esc returns to the previous ADS-B view. No new Python packages required.

**Native aircraft photographs (testing):** Highlight an aircraft in the ADS-B table or radar and press F (or B on the I information page). This opens a dedicated native-pixel photo view for that exact ICAO hex; the receiver keeps running. [Planespotters.net](https://www.planespotters.net/) is queried first using its public photo API. If no usable thumbnail is available, [HexDB](https://hexdb.io/) is the fallback when enabled. The first lookup asks for consent: PRIVATE enables both for eligible private hobby use, PLANES enables only Planespotters; when HEXDB_API_KEY is set, YES enables both using your key. Existing online enrichment consent also enables the fallback. N changes fallback consent on the photo page; R retries, O opens the original/source URL in your desktop browser, Y selects auto/kitty/sixel/off, and B or Esc returns to the previous view. Only the selected aircraft's validated hex is sent; no location, flight history, or callsign is included. One photo request at a time, three-second cooldown and backoff on rate-limit/forbidden errors. No photos are stored on disk or redistributed. Thumbnails are fetched directly from the provider's returned HTTPS URL and decoded in memory, with photographer credit and original link (O). See [Planespotters terms](https://www.planespotters.net/legal/termsofuse) and [HexDB terms](https://hexdb.io/terms). Public-facing HexDB use requires an appropriate plan; no key is bundled.

**Embedded aircraft preview (testing):** Press B in either ADS-B table or radar to toggle a bottom-right native thumbnail (off at startup, session-only). The first enable asks for photo-provider consent unless already given. The same setting applies to both views; F opens the full photo viewer and O opens the displayed source link. The table preserves all columns and reserves the bottom rows; the map reserves a right-side panel below the legend when enabled. The panel automatically hides when the terminal is too small, or when Kitty graphics are unavailable; the full viewer remains accessible. Selection changes debounce for 600 ms, with a single request at a time and at least three seconds between requests. The selected image is reused across table, map and full viewer without another lookup; a stale response cannot replace a newer selection. Images remain only in memory, not on disk. No background fleet photo downloads or demo network requests. For the radar with legend and aircraft list, use a larger window (e.g. 120 columns × 40 rows).

Native photo rendering needs optional Pillow (`python3-pil`, offered by the testing installer). Kitty and Sixel pixel protocols are implemented directly, without character-art fallback. Auto mode recognizes Kitty, WezTerm, Ghostty and foot/Sixel terminals; it conservatively disables graphics in unknown terminals and terminal multiplexers. GNOME Terminal support depends on the VTE build/configuration; don't force Sixel unless you know it is supported. Y allows an explicit override. The testing launcher prefers Kitty automatically on a local desktop; use O to open the source page on an unsupported terminal. The view redraws only when its content, protocol or terminal size changes, to avoid continually retransmitting images. Native graphics are cleared when leaving the viewer; the app does not stop the decoder. Demo mode makes no photo requests. Native graphics compatibility and live photo provider availability still need real terminal testing.

**Flight trails (testing):** Press P on the radar to show or hide the last 10 minutes of locally observed positions for the highlighted aircraft only. Use Up/Down to switch aircraft and immediately display its recorded trail. History is collected whenever ADS-B is running, including table view and when trails are hidden. Trails use the altitude colors of recorded samples and are drawn beneath aircraft icons and callsigns. They reproject when zooming or changing the center airport; only the highlighted aircraft's trail is drawn; other aircraft retain their history without cluttering the map. Short segments between recorded points are approximate; long reception gaps, implausible position jumps and out-of-range points break the trail. History is sampled at most once every three seconds per aircraft, limited to 201 points per aircraft and 256 aircraft, and stored only in memory. Restarting the decoder, leaving ADS-B or exiting clears the history. The display preference is saved. Demo aircraft move to demonstrate the feature. No predicted routes, online flight data or new packages are required.

Selecting a distant airport does not extend physical reception range or fetch online aircraft. Only locally decoded positions are plotted. This is a receive-only, approximate situational display, not a navigation or air traffic control system. Demo mode starts with a simulated YYZ center and synthetic Toronto-area aircraft. No additional packages or map tiles are required.

### Satellites (testing)

Open menu **8**. This receive-only section includes ISS voice/SSTV, ISS FM repeater and packet/APRS, SO-50 FM repeater, and Meteor M2-3 and M2-4 weather image presets. Frequencies are starting points, not promises of active transmissions. Check [ARISS](https://www.ariss.org/contact-the-iss.html), [AMSAT FM satellites](https://www.amsat.org/live-fm-satellites/) and [SatNOGS DB](https://db.satnogs.org/) for operating status. Meteor frequencies and LRPT symbol rates can change; edit the frequency and choose the correct decoder rate.

| Key | Action |
| --- | --- |
| Up/Down | Select satellite/downlink preset |
| L | Set observer latitude,longitude in decimal degrees; saved locally |
| H | Reuse the currently selected Airband location (airport coordinates are approximate observer locations) |
| U | Recalculate upcoming passes, refresh orbital data if cache is old |
| F | Edit nominal receive frequency in MHz |
| Enter | Listen to FM audio for voice/packet/SSTV presets |
| A | Toggle continuous software Doppler correction (saved; default off) |
| X | Retune FM using the current predicted Doppler correction once |
| R | Record / stop and save |
| S | Arm a numbered predicted pass for recording; press S again to cancel |
| D | Decode most recent capture (native PD120/PD180 SSTV or SatDump LRPT) |
| G | Browse received images from this and previous sessions |
| Space | Stop receiver or recording/decoding |
| E | Backend logs |
| Esc | Return home; active recording is finalized |

Orbital tracking requires optional Skyfield/SGP4 (offered by the testing installer, or install `python3-skyfield` on supported Debian/Ubuntu distributions). It uses [CelesTrak JSON GP orbital elements](https://celestrak.org/NORAD/elements/) with a six-hour per-object cache/attempt interval; requests send only the satellite catalog number, not your coordinates. Position and pass predictions are calculated locally. The display includes azimuth (true north), elevation, slant range, predicted Doppler shift, element age, and up to eight passes in the next 48 hours above 10 degrees (UTC). Terminals at least 110 columns by 28 rows also show a north-up polar sky plot with the horizon at the outer ring and zenith at the center. The dot indicates the selected satellite when above the horizon. Older than seven days is flagged as stale; forecasts can be wrong even with recent elements. Demo mode uses simulated motion, not actual orbital predictions. Tracking alone does not require an SDR.

**Capture workflow:** Set your observer location, choose a preset, verify its current downlink and wait for a suitable pass. R asks for a recording duration (1–1200 seconds), estimates disk space and requires confirmation. FM presets record 48 kHz mono PCM WAV audio for listening or external SSTV/APRS decoding, such as QSSTV or Dire Wolf. Meteor LRPT records unsigned 8-bit interleaved IQ at 1.024 MS/s (about 123 MB/minute) with rtl_sdr. Recordings and metadata are stored under `${XDG_DATA_HOME:-~/.local/share}/royal-sdr-testing/satellite-captures/`. R or Space stops early and saves what was received. One SDR mode at a time; capture replaces listening. 

**Automatic pass recording:** Press S and select a numbered predicted pass. Confirm to arm a one-shot recording from 30 seconds before the predicted 10° rise until 15 seconds after the 10° set, subject to the 20-minute duration limit, fresh orbital elements and disk space. Keep ROYAL SDR running, the Satellites section open, and the computer awake with the receiver available. S or Space cancels while armed; leaving the section or quitting cancels the schedule. The app does not wake the computer, start a background service, automatically decode, or guarantee a signal. Times are UTC.

**Continuous Doppler correction:** Press A to enable, then Enter to listen to FM or R/S to record. With fresh orbital data and NumPy/SciPy, the receiver tunes to a fixed offset and digitally mixes IQ using the predicted Doppler shift updated once per second, preserving oscillator phase across processing blocks. FM listening and recording use filtered 48 kHz audio; LRPT captures retain the corrected 1.024 MS/s IQ. X still provides a one-time manual FM retune. This is prediction-based, not a signal-lock loop, and does not correct oscillator calibration error. If prediction fails, the last correction is held. Toggling A stops current listening; restart with Enter.

**Weather image decoding:** Install [SatDump](https://docs.satdump.org/) separately and ensure the `satdump` command is on PATH. After a Meteor capture, press D, select 72 or 80 ksymbol/s according to the actual signal, and inspect the decoded output folder. The integration uses SatDump's `pipeline` CLI and `meteor_m2-x_lrpt` / `meteor_m2-x_lrpt_80k` pipelines; older releases may have a different CLI. The raw capture is retained if decoding fails. ISS SSTV is event-based. The native decoder uses VIS identification/parity and line-pair sync checks to recover complete PD120 and PD180 images (640×496) as PNG from mono PCM16 WAV. Press D after an FM/SSTV recording. NumPy/SciPy are required; unsupported modes, weak signals and incomplete frames may produce no image. Use QSSTV for other modes or difficult recordings. The original WAV is retained.

**Image gallery:** Press G to list up to 500 local PNG/JPEG/BMP/WebP images from satellite capture folders, newest first. Up/Down selects, Enter opens the file with the desktop image viewer (xdg-open), U refreshes, and Esc returns to Satellites. Captures persist across sessions; D can decode the latest saved capture after restarting. No image is uploaded. The gallery lists files, not a terminal pixel preview.

 The classic NOAA APT satellites are retired and are not offered as active image presets. A VHF antenna suitable for weather satellites (e.g. 137 MHz V-dipole or QFH) and a VHF/UHF antenna for amateur satellite signals are recommended. No transmit support, automatic antenna rotator or guaranteed signal/image recovery. Native SSTV and continuous correction are experimental and still require physical RF validation.

### Spectrum scanner

B chooses FM broadcast, airband, weather, VHF amateur or UHF amateur. C enters custom start/end frequencies in MHz and requested bin width in kHz, then chooses FM, AM or NFM listening. Space pauses/resumes sweeps. +/- adjusts peak threshold above median sweep power. Up/Down selects a detected peak; Enter tunes to it; Esc returns to the paused scanner. R clears and restarts a scan. The graph shows relative spectral power, not calibrated dBm. Requested bin widths can differ from actual FFT widths. Strong signals may produce multiple peaks; noise, tuner artifacts and interference can appear as peaks, and short transmissions can be missed. A scan takes at least a few seconds and broader ranges can take longer. This is a sweep scanner, not a trunking or digital-voice decoder.

### Settings

Device index (default 0), gain, oscillator PPM correction, HF reception mode. Gain `auto` uses the backend default (ADS-B decoders often default to maximum gain). Settings and stations are stored at `${XDG_CONFIG_HOME:-~/.config}/royal-sdr/settings.json` (main) or `royal-sdr-testing/settings.json` under the same configuration root (testing).

## Hardware notes

- RTL-SDR Blog V4: use V4-compatible drivers and Native HF mode. Some current Blog drivers also auto-switch V3 receivers to direct sampling in Native mode.
- RTL-SDR Blog V3: if auto HF does not work, choose Direct for Q-branch audio with a version of `rtl_fm` supporting `-E direct2`. Explicit Q-branch HF scans are not supported by the stock `rtl_power` backend in this app; use Native with a compatible automatic HF driver for sweeps.
- Many conventional RTL-SDR dongles cannot tune medium-wave AM broadcast without an external upconverter or suitable direct sampling hardware. External upconverter offsets are not automatically handled in this release. AM mode can still tune VHF airband on those sticks. Use a suitable HF antenna for broadcast AM.
- No bias tee is enabled by the app. No transmission, digital voice decoding, or recording in this version.

## Troubleshooting

1. Plug the dongle in. Close SDR applications and enter Diagnostics > T to run a short receiver test. Alternatively, run `rtl_test` in a terminal and Ctrl+C to stop.
2. If USB permission fails, make sure the distribution's RTL-SDR udev rules are installed, then unplug/replug. Avoid running the app with sudo, particularly for desktop audio.
3. If a DVB kernel driver holds the dongle, follow your dongle vendor's driver setup instructions. Do not unload a driver if you use it for television or another device.
4. If an existing ADS-B daemon owns the dongle, stop it temporarily, for example `sudo systemctl stop dump1090-mutability` if that service exists. Restart it after closing Royal SDR if you normally use it.
5. E displays backend logs. If a decoder build doesn't recognize the selected options or lacks RTL support, install a compatible version. For RTL-SDR Blog V4 drivers see https://www.rtl-sdr.com/v4/ .
6. If audio fails, test your desktop sound system. `paplay` requires a PulseAudio-compatible server. If using an ALSA-only system, use aplay without paplay installed or adjust the player selection in the script.

## Validation

Automated checks cover Python compilation, frequency parsing, scanner CSV and peak detection, airport lookup/cache migration, radar geometry and label placement, channel isolation, FM metadata and synthetic IQ processing. See GitHub Actions for actual test results. Full installer execution and live hardware reception remain unverified in the development environment.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Read the [changelog](CHANGELOG.md) for release notes. No open-source license has been selected yet.
