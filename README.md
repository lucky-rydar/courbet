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

The `debian` profile comes with Plasma Mobile: the phone logs into it without a password,
at 275 % scale, and never switches its screen off. Remove the packages from
`userspace.packages` for a system without a desktop.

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
