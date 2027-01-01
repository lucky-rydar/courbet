# Debian packages for the phone, written to out/apps/debian/
TARGET := aarch64-unknown-linux-gnu

debs:
	cargo build --release --target $(TARGET)
	cargo deb -p control-plane --target $(TARGET) --no-build --no-strip
	cargo deb -p glance --target $(TARGET) --no-build --no-strip

test:
	cargo test
