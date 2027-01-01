# Apps that run on the phone

- **control-plane**: a service that knows the state of the phone and answers over the Unix
  socket `/run/control-plane/control-plane.sock` (send `status`, get one line of JSON).
- **glance**: shows that state on the phone's screen. A short press of the power button turns
  the screen on and off.

## Build and install

Needs `rustup target add aarch64-unknown-linux-gnu`, `cargo install cargo-deb` and
`gcc-aarch64-linux-gnu`.

    courbet apps install --host user@172.16.42.1

From the repository directory. It builds the packages, copies and installs them. The phone's
sudo password is asked for, or read from `SUDO_PASSWORD=...` in `.env` (plain text on your
machine, not committed).
