<p align="center"><img src="assets/banner.svg" alt="ROYAL SDR" width="720"></p>

# ROYAL SDR

![Version](https://img.shields.io/badge/version-1.0-gold) ![Platform](https://img.shields.io/badge/platform-Linux-black) ![Python](https://img.shields.io/badge/python-3.8%2B-blue)

**One receiver. Four ways to explore the spectrum.**

| Mode | Function |
| --- | --- |
| FM | Broadcast radio, favorites and audio controls |
| AM | Broadcast AM on compatible hardware and VHF airband |
| ADS-B | Local 1090 MHz aircraft tracking |
| Scanner | Spectrum sweeps, peak detection and tune-to-signal |



A black-and-gold, keyboard-driven Linux terminal application for a USB RTL-SDR. Receive-only, local processing, no network services or account required. One radio mode at a time. Python 3.8+ with the standard-library curses module; no pip packages.

## Quick start (Ubuntu / Linux Mint)

```bash
sudo apt update
sudo apt install git python3 rtl-sdr pulseaudio-utils dump1090-mutability
git clone https://github.com/goddardYYZ/ROYAL-SDR.git
cd ROYAL-SDR
python3 royal_sdr.py --demo
python3 royal_sdr.py
```

If prompted during decoder installation, do not enable automatic startup if you intend to use the dongle exclusively in this program. Ubuntu provides `dump1090-mutability` through Universe. If your distribution doesn't provide it, use a compatible `readsb` build with RTL-SDR support. Not every packaged readsb build includes RTL support. On Debian/other Linux distributions, package availability varies. FM, AM and scanner work without an ADS-B decoder. Audio uses paplay first, then aplay or SoX play if paplay is not installed. If PulseAudio/PipeWire-Pulse is not running, install and configure your preferred Linux audio backend; paplay is selected whenever installed.

Optional: install the script as a normal terminal command (no root):

```bash
mkdir -p ~/.local/bin
install -m 755 royal_sdr.py ~/.local/bin/royal-sdr
~/.local/bin/royal-sdr
```

If `~/.local/bin` is on PATH, use `royal-sdr` directly. Try demo mode without hardware or installed receiver tools. Demo data are synthetic, and demo mode does not save settings.

## Controls

Home: Up/Down, Enter, or shortcuts 1–6. Q quits; Esc returns to the previous screen or exits at home. E opens backend logs on receiver screens. Terminal size: at least 78 columns by 24 rows; 100×30 recommended. UTF-8 terminal recommended.

### FM / AM / NFM radio

- Left/Right: coarse tuning. Brackets: fine tuning.
- F: direct frequency entry. Use e.g. `99.9 MHz`, `680 kHz`, `121.5 MHz`. Default unit is shown in the prompt. Ctrl+U clears the input; Enter confirms.
- + / -: volume. M: mute. Space: stop/start. R: retry.
- S: save named station. L: list saved stations; Enter tunes and D deletes.
- FM broadcast is mono, using rtl_fm WFM and 32 kHz PCM; AM/NFM use 24 kHz PCM. The meter measures demodulated audio, not calibrated RF strength. AM supports compatible HF hardware and VHF airband tuning. NFM listening is accessible via the scanner.

### Aircraft

Live local 1090 MHz Mode S / ADS-B table. ICAO, callsign, altitude, ground speed, track, position, message age and counts when reported. Missing data display as dashes. Up/Down scrolls; R restarts. A suitable 1090 MHz antenna and unobstructed placement improve reception. No online flight data are used. The decoder runs locally without enabling network ports.

### Spectrum scanner

B chooses FM broadcast, airband, weather, VHF amateur or UHF amateur. C enters custom start/end frequencies in MHz and requested bin width in kHz, then chooses FM, AM or NFM listening. Space pauses/resumes sweeps. +/- adjusts peak threshold above median sweep power. Up/Down selects a detected peak; Enter tunes to it; Esc returns to the paused scanner. R clears and restarts a scan. The graph shows relative spectral power, not calibrated dBm. Requested bin widths can differ from actual FFT widths. Strong signals may produce multiple peaks; noise, tuner artifacts and interference can appear as peaks, and short transmissions can be missed. A scan takes at least a few seconds and broader ranges can take longer. This is a sweep scanner, not a trunking or digital-voice decoder.

### Settings

Device index (default 0), gain, oscillator PPM correction, HF reception mode. Gain `auto` uses the backend default (ADS-B decoders often default to maximum gain). Settings and stations are stored at `${XDG_CONFIG_HOME:-~/.config}/royal-sdr/settings.json`.

## Hardware notes

- RTL-SDR Blog V4: use V4-compatible drivers and Native HF mode. Some current Blog drivers also auto-switch V3 receivers to direct sampling in Native mode.
- RTL-SDR Blog V3: if auto HF does not work, choose Direct for Q-branch audio with a version of `rtl_fm` supporting `-E direct2`. Explicit Q-branch HF scans are not supported by the stock `rtl_power` backend in this app; use Native with a compatible automatic HF driver for sweeps.
- Many conventional RTL-SDR dongles cannot tune medium-wave AM broadcast without an external upconverter or suitable direct sampling hardware. External upconverter offsets are not automatically handled in v1.0. AM mode can still tune VHF airband on those sticks. Use a suitable HF antenna for broadcast AM.
- No bias tee is enabled by the app. No transmission, digital voice decoding, RDS, stereo FM, recording, or aircraft map in this version.

## Troubleshooting

1. Plug the dongle in. Close SDR applications and enter Diagnostics > T to run a short receiver test. Alternatively, run `rtl_test` in a terminal and Ctrl+C to stop.
2. If USB permission fails, make sure the distribution's RTL-SDR udev rules are installed, then unplug/replug. Avoid running the app with sudo, particularly for desktop audio.
3. If a DVB kernel driver holds the dongle, follow your dongle vendor's driver setup instructions. Do not unload a driver if you use it for television or another device.
4. If an existing ADS-B daemon owns the dongle, stop it temporarily, for example `sudo systemctl stop dump1090-mutability` if that service exists. Restart it after closing Royal SDR if you normally use it.
5. E displays backend logs. If a decoder build doesn't recognize the selected options or lacks RTL support, install a compatible version. For RTL-SDR Blog V4 drivers see https://www.rtl-sdr.com/v4/ .
6. If audio fails, test your desktop sound system. `paplay` requires a PulseAudio-compatible server. If using an ALSA-only system, use aplay without paplay installed or adjust the player selection in the script.

## Validation

Python compilation, frequency parsing, scanner CSV and peak detection, demo aircraft data, and interactive terminal navigation were tested. Real SDR hardware, antennas, desktop audio and decoder reception could not be tested in the development environment.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Read the [changelog](CHANGELOG.md) for release notes. No open-source license has been selected yet.
