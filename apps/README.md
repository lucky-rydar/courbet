# Apps that run on the phone

- **control-plane**: a service that knows the state of the phone and answers over the Unix
  socket `/run/control-plane/control-plane.sock` (send `status`, get one line of JSON).
- **glance**: shows that state on the phone's screen. A short press of the power button turns
  the screen on and off.

## Build and install

Needs `rustup target add aarch64-unknown-linux-gnu`, `cargo install cargo-deb` and
`gcc-aarch64-linux-gnu`.

    make -C apps debs
    scp out/apps/debian/*.deb phone:
    ssh -t phone 'sudo apt install ./control-plane_*.deb ./glance_*.deb'
