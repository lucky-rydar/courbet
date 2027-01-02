# courbet

Builds Debian with a mainline kernel for the Xiaomi Mi 11 Lite 4G (`courbet`, SM7150) and
flashes it.

**Flashing erases the phone.** It needs an unlocked bootloader, and there is no way back
here to Android other than flashing the stock firmware yourself.

## Install

    uv tool install git+https://github.com/lucky-rydar/courbet
    courbet doctor                  # are the build tools there?

Update with `uv tool upgrade courbet`.

## Use

Pick a directory for the sources and images and run everything from it:

    mkdir ~/courbet && cd ~/courbet
    courbet create-local            # user name, SSH key, Wi-Fi network
    courbet profile list
    courbet build -p debian         # sources, kernel, boot.img, rootfs.img
    courbet flash -p debian         # phone in fastboot mode (power + volume down)

`-p` names the profile: it says what gets built. Everything the tool produces goes to
`out/`: sources in `out/src/`, images in `out/<profile>/`. Use `-C DIR` or `COURBET_HOME`
to run from elsewhere.

`courbet fetch -p debian` only downloads and patches the sources.
Flash from another machine: `courbet flash -p debian --via user@host`.

To replace only the kernel of a running phone, keeping its data:

    courbet build -p debian --kernel-only
    courbet flash -p debian --ssh user@phone

The old boot partition is saved on the phone as `/var/backups/courbet-boot.img`.
If the new kernel does not start, flash a `boot.img` that worked with
`fastboot flash boot`.

### Services

The `debian` profile comes with Cockpit and Podman. Open
`https://<phone>:9090` (the certificate is self-signed), log in with the phone's
user and turn on administrative access; containers are under "Podman
containers". Give a container the restart policy "always" to have it come back
after a reboot. Short image names are looked up on Docker Hub; images must
exist for arm64.

### Charging

The kernel stops charging at 80 % and starts again below 75 %; the phone keeps
running from the cable. To change it until the next reboot (100 turns it off):

    echo 90 | sudo tee /sys/class/power_supply/qcom_qg/charge_control_end_threshold

The percent is estimated from the battery voltage, so it is approximate.

With a USB PD charger the phone asks for 9 V and takes up to 15 W (negotiation
with a real charger is not tested yet). A wall charger without PD (a QC one
behind a USB-A cable, say) gets up to 3 A at 5 V, also 15 W; the hardware takes
less if the voltage sags. A computer's port is taken at its word. The port only
takes power: no USB host mode. The charge current depends on the battery temperature, because the
hardware's own compensation is off: none below 0 °C or from 45 °C, 1 A below
15 °C or from 40 °C, otherwise 3 A (2 A above 4.25 V). To cap it until the next
reboot, in microamps:

    echo 1500000 | sudo tee /sys/class/power_supply/qcom_qg/constant_charge_current

All of this is the kernel's doing: while the phone is off it does not apply.
`-V` shows the full output of each step; logs are always saved in `out/<profile>/logs/`.

## Your own profile

    courbet profile new mine        # creates ./profiles/mine/, extending debian
    courbet build -p mine

A profile is a directory with `profile.yaml` and any patches or config fragments it uses
(see [the debian one](profiles/debian)). A source is a pinned git repository or a
local directory, which is built as it is: no checkout, no patches. To build your own kernel,
put this in `profiles/mine/profile.yaml`:

    extends: debian
    sources:
      linux: { path: ~/dev/linux }

## Apps on the phone

See [apps/](apps/README.md): `courbet apps install --host user@address`.

## local.yaml

Optional personal settings in the directory you run from, written by `courbet create-local`.
Do not commit it.

    user: alice                        # login created on the phone
    ssh_keys: [~/.ssh/id_ed25519.pub]  # public keys allowed to log in
    wifi_ssid: my-network

Passwords are asked for and not stored (`COURBET_USER_PASSWORD` and `COURBET_WIFI_PASSWORD`
for unattended builds).

## On the phone

Over a USB cable it is `ssh user@172.16.42.1`. There is no mDNS in the default image; add
`avahi-daemon` to `userspace.packages` to reach it as `courbet.local`.

## Development

    uv tool install -e .
    uvx --with-editable . pytest

## Battery warning

There is no charger driver for this phone's charging chip (PM6150) in this kernel. The
system can measure the battery (`cat /sys/class/power_supply/qcom_qg/uevent`) but does not
control charging and does not shut down when the battery runs low. Charging behaviour has
not been verified: do not leave it charging unattended.

## Credits

The port builds on [kevinwidjaja21/linux](https://github.com/kevinwidjaja21/linux),
[qualixxe/mainline-courbet](https://github.com/qualixxe/mainline-courbet) and
[sm7150-mainline/firmware-xiaomi-courbet](https://github.com/sm7150-mainline/firmware-xiaomi-courbet).
They are downloaded at build time, not copied into this repository.
