#!/bin/bash
# Build a Debian arm64 image. Runs as root; `courbet build` sets the variables.
set -euo pipefail
: "${ROOTFS:?}" "${IMAGE:?}" "${STAGE:?}" "${OVERLAY:?}" "${PLASMA:?}" "${MODULES:?}" "${RELEASE:?}" "${USERNAME:?}" "${OWNER:?}"
R="$ROOTFS"

cleanup() { umount "$R/proc" 2>/dev/null || true; }
trap cleanup EXIT

update-binfmts --enable qemu-aarch64 || true
cleanup
if mountpoint -q "$R/proc"; then echo "$R/proc is still mounted"; exit 1; fi
rm -rf --one-file-system "$R"

debootstrap --arch=arm64 --variant=minbase --components=main,non-free-firmware \
    --include=ca-certificates "$RELEASE" "$R" http://deb.debian.org/debian

cat > "$R/etc/apt/sources.list" <<S
deb http://deb.debian.org/debian $RELEASE main non-free-firmware
deb http://deb.debian.org/debian $RELEASE-updates main non-free-firmware
deb http://security.debian.org/debian-security $RELEASE-security main non-free-firmware
S
mount -t proc proc "$R/proc"
chroot "$R" apt-get update
chroot "$R" env DEBIAN_FRONTEND=noninteractive apt-get -y upgrade
# PACKAGES is split into words on purpose; names are validated by courbet
chroot "$R" env DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    systemd-sysv systemd-timesyncd udev dbus kmod sudo openssh-server \
    network-manager wpasupplicant dnsmasq-base nftables iproute2 iputils-ping iw \
    nano less curl htop e2fsprogs \
    firmware-atheros firmware-qcom-soc rmtfs qrtr-tools tqftpserv protection-domain-mapper \
    ${PACKAGES:-}

# kernel modules and device firmware (the DTB asks for qcom/sm7150/xiaomi/courbet)
cp -a "$MODULES" "$R/usr/lib/"
chown -R root:root "$R/usr/lib/modules"
if [ -n "${FIRMWARE:-}" ]; then
    cp -r "$FIRMWARE/." "$R/usr/lib/firmware/"
    mkdir -p "$R/usr/lib/firmware/qcom/sm7150/xiaomi"
    ln -sfn ../courbet "$R/usr/lib/firmware/qcom/sm7150/xiaomi/courbet"
fi

echo courbet > "$R/etc/hostname"
printf '127.0.0.1 localhost\n127.0.1.1 courbet\n' > "$R/etc/hosts"
echo 'PARTLABEL=userdata / ext4 defaults,noatime 0 1' > "$R/etc/fstab"

# files shipped with courbet, then the personal ones
cp -r "$OVERLAY/." "$R/"
[ ! -d "$STAGE/root" ] || cp -r "$STAGE/root/." "$R/"
chmod 755 "$R/usr/local/sbin/usb-gadget"
chmod 600 "$R"/etc/NetworkManager/system-connections/*.nmconnection

chroot "$R" useradd -m -s /bin/bash -G sudo,adm "$USERNAME"
chroot "$R" chpasswd -e < "$STAGE/passhash"
if [ -s "$STAGE/authorized_keys" ]; then
    install -d -m 700 "$R/home/$USERNAME/.ssh"
    install -m 600 "$STAGE/authorized_keys" "$R/home/$USERNAME/.ssh/authorized_keys"
    chroot "$R" chown -R "$USERNAME:$USERNAME" "/home/$USERNAME/.ssh"
fi

# with Plasma Mobile in the profile: log straight into it
if [ -x "$R/usr/bin/startplasmamobile" ]; then
    [ -x "$R/usr/sbin/greetd" ] || { echo "plasma-mobile needs greetd in the profile's packages"; exit 1; }
    cat > "$R/etc/greetd/config.toml" <<S
[terminal]
vt = 7

[default_session]
command = "/usr/sbin/agreety --cmd /bin/bash"
user = "_greetd"

# logged in once at boot, without a password
[initial_session]
command = "env XDG_SESSION_TYPE=wayland XDG_CURRENT_DESKTOP=KDE /usr/lib/aarch64-linux-gnu/libexec/plasma-dbus-run-session-if-needed /usr/bin/startplasmamobile"
user = "$USERNAME"
S
    # screen scale, and never switch the panel off: it does not come back
    install -d "$R/home/$USERNAME/.config"
    install -m 644 "$PLASMA"/* "$R/home/$USERNAME/.config/"
    chroot "$R" chown -R "$USERNAME:$USERNAME" "/home/$USERNAME/.config"
    chroot "$R" systemctl enable greetd
fi

chroot "$R" systemctl enable usb-gadget grow-root ssh NetworkManager
# a server must not suspend
chroot "$R" systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target

chroot "$R" apt-get clean
cleanup

SIZE_MB=$(( $(du -sxm "$R" | cut -f1) * 13 / 10 + 512 ))
rm -f "$IMAGE" "$IMAGE.raw"
mke2fs -q -t ext4 -b 4096 -L debian -d "$R" "$IMAGE.raw" "${SIZE_MB}M"
img2simg "$IMAGE.raw" "$IMAGE"
rm "$IMAGE.raw"
chown "$OWNER" "$IMAGE"
rm -rf --one-file-system "$R"   # only the image is kept
ls -lh "$IMAGE"
