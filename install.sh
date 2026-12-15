#!/usr/bin/env bash
# ROYAL SDR installer for Debian/Ubuntu-based Linux.
set -Eeuo pipefail

repo='https://github.com/goddardYYZ/ROYAL-SDR.git'
base="${XDG_DATA_HOME:-$HOME/.local/share}/royal-sdr/repos"
bin="$HOME/.local/bin"
warn() { printf 'WARNING: %s\n' "$*" >&2; }
die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }
ask() { local answer; read -r -p "$1 [y/N] " answer </dev/tty || return 1; [[ $answer == [yY] || $answer == [yY][eE][sS] ]]; }
has() { command -v "$1" >/dev/null 2>&1; }
decoder() { has dump1090-mutability || has readsb || has dump1090-fa || has dump1090; }
# FM helpers are optional so a failed build never prevents basic reception.
install_fm_tools() (
    set -e
    local work dest
    dest="${XDG_DATA_HOME:-$HOME/.local/share}/royal-sdr/fm-tools"
    sudo apt-get install -y build-essential meson ninja-build pkg-config libliquid-dev libsndfile1-dev nlohmann-json3-dev || exit 1
    work=$(mktemp -d) || exit 1
    trap 'rm -rf -- "$work"' EXIT
    mkdir -p "$dest" || exit 1
    if [[ ! -x "$dest/royal-fm-demux" ]]; then
        git clone --depth 1 https://github.com/windytan/stereodemux.git "$work/stereodemux" &&
        meson setup "$work/stereodemux/build" "$work/stereodemux" --wrap-mode=nodownload &&
        meson compile -C "$work/stereodemux/build" -j 2 &&
        install -m 755 "$work/stereodemux/build/demux" "$dest/royal-fm-demux" || exit 1
    fi
    if [[ ! -x "$dest/redsea" ]] && ! has redsea; then
        git clone --depth 1 --branch v1.0.1 https://github.com/windytan/redsea.git "$work/redsea" &&
        meson setup "$work/redsea/build" "$work/redsea" --wrap-mode=nodownload &&
        meson compile -C "$work/redsea/build" -j 2 &&
        install -m 755 "$work/redsea/build/redsea" "$dest/redsea" || exit 1
    fi
)
trap 'printf "Installation stopped at line %s. Check the error above and rerun.\n" "$LINENO" >&2' ERR

[[ $EUID -ne 0 ]] || die 'Run as your normal user, not with sudo.'
[[ -t 0 && -t 1 ]] || die 'Run in an interactive terminal (not directly through a pipe).'
# Detect only the expected managed checkout, without contacting GitHub.
installed() {
    local branch_name="$1" dir="$base/$1"
    [[ ! -L "$dir" && -d "$dir/.git" && -f "$dir/royal_sdr.py" ]] || return 1
    has git || return 1
    [[ $(git -C "$dir" remote get-url origin 2>/dev/null) == "$repo" ]] || return 1
    [[ $(git -C "$dir" branch --show-current 2>/dev/null) == "$branch_name" ]] || return 1
    # Recognize earlier stable installations so they can be repaired/upgraded.
    return 0
}
status() {
    if installed "$1"; then printf 'installed'; else printf 'not installed'; fi
}

if [[ -t 1 && "${TERM:-dumb}" != dumb && -z "${NO_COLOR:-}" ]]; then
    printf '\033[1;33mROYAL / SDR\033[0m\n'
else
    printf 'ROYAL / SDR\n'
fi
printf 'Interactive installer / launcher\n\n'
printf '1) GNOME / native stable (main)          [%s]\n' "$(status main)"
printf '2) GNOME / native testing (main-testing) [%s]\n' "$(status main-testing)"
printf '3) Kitty stable (kitty-main)             [%s]\n' "$(status kitty-main)"
printf '4) Kitty testing (kitty-testing)         [%s]\n' "$(status kitty-testing)"
printf '5) Exit\n\n'
if installed testing; then
    printf 'Old testing checkout detected. It is preserved; select Kitty testing to install the new branch separately.\n\n'
fi
while true; do
    read -r -p 'Select version [1]: ' choice
    case "${choice:-1}" in
        1|main) branch=main; launcher=royal-sdr; break ;;
        2|main-testing) branch=main-testing; launcher=royal-sdr-main-testing; break ;;
        3|kitty-main) branch=kitty-main; launcher=royal-sdr-kitty; break ;;
        4|kitty-testing) branch=kitty-testing; launcher=royal-sdr-kitty-testing; break ;;
        5|q|Q) exit 0 ;;
        *) printf 'Choose 1, 2, 3, 4 or 5.\n' ;;
    esac
done
target="$base/$branch"
printf '\nBranch: %s\nInstall directory: %s\nCommand: %s\n' "$branch" "$target" "$launcher"
if installed "$branch"; then
    printf '\nExisting installation detected.\n'
    printf '1) Start ROYAL SDR\n2) Start demo mode\n3) Update / repair installation\n4) Exit\n\n'
    while true; do
        read -r -p 'Choose [1]: ' action
        case "${action:-1}" in
            1|2)
                if ! has python3; then
                    warn 'Python 3 is missing. Choose 3 to repair the installation.'
                    continue
                fi
                # Launch the verified local checkout without sudo, APT or a Git pull.
                export ROYAL_SDR_CHANNEL="$branch"
                args=()
                if [[ ${action:-1} == 2 ]]; then args+=(--demo); fi
                if [[ $branch == kitty-main || $branch == kitty-testing ]]; then
                    if [[ ! -f "$target/launch.sh" ]]; then
                        warn 'Kitty launcher missing. Choose 3 to repair the installation.'
                        continue
                    fi
                    exec bash "$target/launch.sh" "${args[@]}"
                fi
                exec python3 "$target/royal_sdr.py" "${args[@]}"
                ;;
            3) break ;;
            4|q|Q) exit 0 ;;
            *) printf 'Choose 1, 2, 3 or 4.\n' ;;
        esac
    done
fi

has apt-get && has sudo || die 'Installation and repair require APT and sudo (Debian/Ubuntu/Linux Mint).'
ask 'Install/update software and required APT packages?' || exit 0

# Refuse to touch a different repository, branch or locally modified checkout.
if [[ -e "$target" || -L "$target" ]]; then
    [[ ! -L "$target" && -d "$target/.git" ]] || die "Existing directory is not a managed checkout: $target"
    has git || die 'Git is needed to verify the existing checkout.'
    [[ $(git -C "$target" remote get-url origin) == "$repo" ]] || die 'Existing checkout has a different origin.'
    [[ $(git -C "$target" branch --show-current) == "$branch" ]] || die 'Existing checkout is on a different branch.'
    [[ -z $(git -C "$target" status --porcelain) ]] || die 'Local changes detected. Commit or move them before updating.'
fi
managed='# Managed by ROYAL SDR installer'
if [[ -e "$bin/$launcher" || -L "$bin/$launcher" ]]; then
    [[ ! -L "$bin/$launcher" && -f "$bin/$launcher" ]] || die "Unexpected launcher at $bin/$launcher"
    if ! grep -Fxq "$managed" "$bin/$launcher"; then
        ask "Replace existing launcher $bin/$launcher?" || die 'Existing launcher left unchanged.'
    fi
fi

printf '\n[1/4] Installing core dependencies...\n'
sudo apt-get update
sudo apt-get install -y git python3 rtl-sdr ca-certificates
if ! has paplay && ! has aplay && ! has play; then
    sudo apt-get install -y pulseaudio-utils
fi

partial=0
if ! decoder; then
    candidate=$(LC_ALL=C apt-cache policy dump1090-mutability | awk '/Candidate:/ {print $2; exit}')
    if [[ -n $candidate && $candidate != '(none)' ]]; then
        # A fresh decoder should not automatically take ownership of the dongle.
        printf 'dump1090-mutability dump1090-mutability/auto-start boolean false\n' |
            sudo debconf-set-selections
        sudo apt-get install -y dump1090-mutability || warn 'ADS-B decoder package installation failed.'
    else
        warn 'No dump1090-mutability package in enabled repositories. ADS-B needs a compatible RTL-enabled decoder.'
    fi
fi
if ! decoder; then
    ask 'Continue without ADS-B support?' || die 'Install a compatible decoder and rerun.'
    partial=1
fi
if has systemctl && systemctl is-active --quiet dump1090-mutability.service; then
    warn 'An existing ADS-B service is running and may own the dongle. Stop it yourself if needed.'
fi
if ! has gpsd || ! has cgps; then
        if ask 'Install optional GPSD and GPS clients for USB GPS support?'; then
            if ! sudo apt-get install -y gpsd gpsd-clients; then warn 'GPSD installation failed; other location methods remain available.'; partial=1; fi
        else
            warn 'GPSD installation skipped; manual coordinates and Wi-Fi still work when available.'
        fi
    fi
    if ! has nmcli; then
        warn 'Wi-Fi positioning needs NetworkManager. Installing it can affect your network setup.'
        if ask 'Install optional NetworkManager for Wi-Fi positioning?'; then
            if ! sudo apt-get install -y network-manager; then warn 'NetworkManager installation failed; other location methods remain available.'; partial=1; fi
        else
            warn 'Wi-Fi positioning unavailable without nmcli; manual location still works.'
        fi
    fi

    if ! python3 -c 'import numpy, scipy' >/dev/null 2>&1; then
        if ! sudo apt-get install -y python3-numpy python3-scipy; then
            warn 'IQ DSP dependencies unavailable; rtl_fm fallback remains available.'
            partial=1
        fi
    fi
    fm_dest="${XDG_DATA_HOME:-$HOME/.local/share}/royal-sdr/fm-tools"
    if [[ ! -x "$fm_dest/royal-fm-demux" ]] || { [[ ! -x "$fm_dest/redsea" ]] && ! has redsea; }; then
        if ask 'Install FM stereo and RDS decoders from upstream source (recommended)?'; then
            if ! install_fm_tools; then
                warn 'FM decoder build failed; legacy mono audio remains available. See README for details.'
                partial=1
            fi
        else
            warn 'FM stereo/RDS installation skipped; legacy mono remains available.'
        fi
    fi

if [[ $branch == kitty-main || $branch == kitty-testing ]]; then
    if ! has kitty; then
        printf '\nInstalling Kitty for ROYAL SDR native graphics...\n'
        if ! sudo apt-get install -y kitty; then
            warn 'Kitty unavailable; ROYAL SDR will use the current terminal.'
            partial=1
        fi
    fi
    if ! python3 -c 'from PIL import Image' >/dev/null 2>&1; then
        if ask 'Install optional Pillow for native aircraft photo rendering?'; then
            if ! sudo apt-get install -y python3-pil; then
                warn 'Pillow unavailable; native aircraft photo viewer disabled.'
                partial=1
            fi
        fi
    fi
    if ! python3 -c 'import skyfield, sgp4.omm' >/dev/null 2>&1; then
        if ask 'Install optional Skyfield orbital tracking for Satellites?'; then
            if ! sudo apt-get install -y python3-skyfield; then
                warn 'Skyfield unavailable; satellite reception/recording still works. See README.'
                partial=1
            fi
        fi
    fi
fi

printf '\n[2/4] Downloading ROYAL SDR (%s)...\n' "$branch"
mkdir -p "$base"
if [[ -d "$target/.git" ]]; then
    git -C "$target" pull --ff-only origin "$branch"
else
    git clone --single-branch --branch "$branch" "$repo" "$target"
fi
[[ -f "$target/royal_sdr.py" ]] || die 'Missing application entry point.'
for module in airband fm_stereo fm_iq adsb_radar release_info; do
    [[ -f "$target/$module.py" ]] || die "Missing application module: $module"
done
if [[ $branch == kitty-main || $branch == kitty-testing ]]; then
    for module in satellites sat_doppler sat_sstv; do
        [[ -f "$target/$module.py" ]] || die "Missing satellite module: $module"
    done
fi

if [[ $branch == kitty-main || $branch == kitty-testing ]]; then
    [[ -f "$target/aircraft_info.py" && -f "$target/aircraft_photo.py" ]] || die 'Missing aircraft information/photo module.'
    [[ -f "$target/launch.sh" ]] || die 'Missing Kitty-aware launch script.'
    bash -n "$target/launch.sh"
    if ask 'Download/update optional offline aircraft and airline database?'; then
        if ! ROYAL_SDR_CHANNEL="$branch" python3 "$target/aircraft_info.py" --download; then
            warn 'Aircraft database unavailable; receiver still works.'
            partial=1
        fi
    fi
fi

printf '\n[3/4] Checking installation...\n'
python3 -c 'import sys, curses; assert sys.version_info >= (3, 8), "Python 3.8 or newer required"'
for tool in rtl_fm rtl_sdr rtl_power rtl_test; do
    has "$tool" || die "Missing receiver tool: $tool"
done
if ! has paplay && ! has aplay && ! has play; then
    die 'No supported audio player available.'
fi
ROYAL_SDR_CHANNEL="$branch" python3 "$target/royal_sdr.py" --version
(cd "$target" && ROYAL_SDR_CHANNEL="$branch" python3 -c 'import airband, fm_stereo, fm_iq, adsb_radar, release_info')

printf '\n[4/4] Creating launch command...\n'
mkdir -p "$bin"
tmp=$(mktemp "$bin/.$launcher.XXXXXX")
trap 'rm -f -- "$tmp"' EXIT
{
    printf '#!/usr/bin/env bash\n%s\n' "$managed"
    printf 'export ROYAL_SDR_CHANNEL=%q\n' "$branch"
    if [[ $branch == kitty-main || $branch == kitty-testing ]]; then
        printf 'exec bash %q "$@"\n' "$target/launch.sh"
    else
        printf 'exec python3 %q "$@"\n' "$target/royal_sdr.py"
    fi
} > "$tmp"
chmod 755 "$tmp"
mv -f -- "$tmp" "$bin/$launcher"
trap - EXIT

if [[ $partial == 1 ]]; then
    printf '\nInstalled with limited features (see warnings above).\n'
else
    printf '\nInstallation complete.\n'
fi
printf 'Launch: %s\nDemo:   %s --demo\n' "$bin/$launcher" "$bin/$launcher"
case ":$PATH:" in
    *":$bin:"*) printf 'You can also type: %s\n' "$launcher" ;;
    *) printf 'To use the short command, add ~/.local/bin to your PATH.\n' ;;
esac
printf 'For updates, rerun this installer and select the same branch.\n'
printf 'Hardware and audio setup may still be needed; use Diagnostics in the app.\n\n'
printf '1) Start ROYAL SDR\n2) Start demo mode\n3) Finish\n'
read -r -p 'Choose [1]: ' choice
case "${choice:-1}" in
    1) exec "$bin/$launcher" ;;
    2) exec "$bin/$launcher" --demo ;;
    *) exit 0 ;;
esac
