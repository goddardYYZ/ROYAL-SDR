# Changelog

- Channel maintenance: offer four active builds (main, main-testing, kitty-main, kitty-testing), with independent launchers and storage. Kitty development targets kitty-testing before promotion to kitty-main.

## 1.12.26.2 - 2026-12-20

- Promote the GNOME/native testing branch's validated feature set to the stable branch.
- Add Antenna Lab: fixed-gain reception profiles, saved comparisons, CSV export and offline calibrated S11 analysis.
- Add Morse Decoder: receive-only RTL-SDR CW, optional ALSA audio input, PCM WAV, typed Morse and synthetic test input.
- Preserve separate stable/testing settings, launchers and storage. Keep the native build lightweight and photo-free.
- Both source testing branches passed GitHub CI before promotion. Physical RF validation remains subject to hardware reception conditions.

## Installer / channel maintenance

- Offer separate GNOME stable, GNOME testing and Kitty builds without changing stable receiver features.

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
