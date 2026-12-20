# Changelog

- Channel maintenance: offer four active builds (main, main-testing, kitty-main, kitty-testing), with independent launchers and storage. Kitty development targets kitty-testing before promotion to kitty-main.

## 1.12.26.2 - 2026-12-20

- Promote the Kitty testing branch's validated feature set to the stable branch.
- Add Antenna Lab: fixed-gain reception profiles, saved comparisons, CSV export and offline calibrated S11 analysis.
- Add Morse Decoder: receive-only RTL-SDR CW, optional ALSA audio input, PCM WAV, typed Morse and synthetic test input.
- Preserve separate stable/testing settings, launchers and storage. Retain Kitty photo and satellite support.
- Both source testing branches passed GitHub CI before promotion. Physical RF validation remains subject to hardware reception conditions.

## Kitty stable build baseline (before 1.12.26.2)

- Split from legacy testing into the independent Kitty build with its own launcher and storage namespace.

- Add an off-by-default bottom-right native Kitty aircraft preview in ADS-B table and radar views, with adaptive layout, debounced selected-aircraft lookup, attribution and shared full-photo viewer (F).

- Install Kitty for testing desktop use and automatically launch ROYAL SDR in it, preserving current-terminal CLI, SSH, headless and multiplexer behavior without changing system defaults.

- Add on-demand aircraft thumbnail viewer with native Kitty/Sixel graphics, Planespotters-first lookup, opt-in HexDB fallback, photographer attribution and optional Pillow support.

- Display aircraft distance in kilometers in the ADS-B table when a radar airport is selected, using the same calculation as distance sorting.

- Remove redundant Flight column from the ADS-B table. Sort signals under 10 seconds by selected-airport distance or altitude without a center; retain age ordering for older signals and unchanged refresh speed.

- Restore all original ADS-B table telemetry and message count alongside enriched aircraft data, using a responsive one- or two-line layout.

- Add aircraft information page, offline aircraft/airline database and opt-in HexDB enrichment; display flight ID, airline, type and estimated route in both ADS-B lists.

- Add toggleable left-hand ADS-B aircraft list sorted by latest received message, including unpositioned and out-of-range aircraft, with linked selection and scrolling.

- Add one-shot satellite pass recording, phase-continuous predicted Doppler correction, native PD120/PD180 SSTV-to-PNG decoding and a persistent local image gallery.

- Add receive-only Satellites menu with cached orbital data, observer location, azimuth/elevation/range, pass predictions, Doppler guidance, ISS/SO-50/Meteor presets, WAV and IQ capture, and optional SatDump LRPT decoding.

- Add toggleable, altitude-colored ADS-B position trails with ten-minute bounded session history, gap-aware rendering and moving demo aircraft. Only the highlighted aircraft's trail is displayed to reduce clutter.

## 1.12.26.1 - 2026-12-13

- Promote the testing feature set to main. Make the interactive installer the primary installation method, with full dependency setup on both channels.
- Preserve separate stable/testing settings and caches; retain existing stable settings when updating.
- Pin CI to Ubuntu 22.04 for the Python 3.8 test matrix.

- Add altitude-colored ADS-B radar symbols, collision-aware callsign labels, and a toggleable legend with saved display preferences.

- Add north-up ADS-B radar with airport-code/geography center selection, range rings, zoom, aircraft selection and live local position filtering.

- Add airport IATA/ICAO search and searchable country, region, municipality and airport browser with offline cache upgrade.

- Add optional offset-tuned IQ FM receiver with adjustable channel filtering and streaming multiplex demodulation.
- Add live MPX spectrum, ADC level/span/rail hits, pilot and RDS-band contrast, gain optimization and adaptive stereo blend; retain rtl_fm fallback.

- Add adjustable stereo separation, FM-screen tuner gain, partial RDS text, group count and BLER diagnostics.

- Add 48 kHz stereo FM, RDS/RBDS station and RadioText display, optional RT+ artist/title, mono toggle and 75/50 microsecond de-emphasis.
- Offer optional upstream FM decoder builds in the installer; legacy mono remains available without stereodemux.

- Detect existing managed installations and launch normal or demo mode directly from the installer without updating.

- Add interactive APT installer for stable or testing, with isolated checkouts, launch commands, and optional location dependencies.

- Add dedicated civil VHF airband screen and AM listening.
- Nearby airport channel directory using local GPSD, optional Wi-Fi positioning or manual coordinates, with adjustable radius.
- GPS-first automatic location; session opt-in for beaconDB via NetworkManager, Wi-Fi-only shortcut and estimated accuracy display.
- Worldwide OurAirports data cached locally for offline searches; synthetic demo mode.
- Separate configuration and cache paths for testing.
- No physical GPS or receiver validation yet.

## 1.0 - 2026-12-13

- Initial terminal receiver with FM, AM, ADS-B and spectrum scanning.
- Black-and-gold interface, saved stations and persistent configuration.
- Hardware diagnostics, backend logs and simulated demo mode.
- NFM listening from scanner results.

### Known limitations

- Single receiver mode at a time; mono broadcast FM.
- HF reception depends on compatible hardware and drivers.
- Physical SDR reception and audio have not yet been validated by the developer.
