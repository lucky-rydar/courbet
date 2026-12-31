# courbet

Debian with a mainline kernel on the Xiaomi Mi 11 Lite 4G (`courbet`, SM7150), as a small
home server: one command to fetch, build, flash and look after the phone.

**Flashing erases the phone.** It needs an unlocked bootloader, and there is no way back
here to Android other than flashing the stock firmware yourself.

## Install

    git clone git@github.com:lucky-rydar/courbet.git && cd courbet
    uv tool install -e .
    courbet doctor

Commands work anywhere inside the project directory (or set `COURBET_HOME`).

## Use

    courbet build all               # fetch sources, build kernel, boot.img and rootfs.img
    courbet flash                   # phone in fastboot mode (power + volume down)
    courbet flash --via user@host   # same, from another machine over SSH

    courbet status                  # on or off, battery, temperature, address
    courbet battery --watch         # record readings to out/battery-*.csv
    courbet ssh / reboot / poweroff

Over a USB cable the phone is `172.16.42.1`. `-V` shows the full output of each step;
logs are always saved in `out/<profile>/logs/`.

## Profiles

`profiles/debian.yaml` says what is built. A source is a pinned git repository or a local
directory (`{ path: ~/dev/linux }`), which is built as it is: no checkout, no patches.

    courbet profile new mine        # a profile that extends debian
    courbet -p mine build kernel
    courbet build kernel --source ~/dev/linux

Personal settings go in `local.yaml` (see `local.example.yaml`). Passwords are asked for and
not stored (`COURBET_USER_PASSWORD`, `COURBET_WIFI_PASSWORD` for unattended builds).

The default image has no mDNS. To reach the phone by name, add `avahi-daemon` to
`userspace.packages`, or set `hosts` in `local.yaml`.

## Battery warning

There is no charger driver for this phone's charging chip (PM6150) in this kernel. The
system can measure the battery but does not control charging and does not shut down when
the battery runs low. Charging behaviour has not been verified: do not leave it charging
unattended.

## Credits

The port builds on [kevinwidjaja21/linux](https://github.com/kevinwidjaja21/linux),
[qualixxe/mainline-courbet](https://github.com/qualixxe/mainline-courbet) and
[sm7150-mainline/firmware-xiaomi-courbet](https://github.com/sm7150-mainline/firmware-xiaomi-courbet).
They are downloaded at build time, not copied into this repository.
