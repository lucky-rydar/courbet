mod device;
mod render;

use std::{io, time::Duration};

use protocol::{Status, SOCKET, STATUS_REQUEST};
use tokio::{
    io::{AsyncBufReadExt, AsyncWriteExt, BufReader},
    net::UnixStream,
    signal::unix::{signal, SignalKind},
};

const REFRESH: Duration = Duration::from_secs(1);

async fn ask() -> io::Result<Status> {
    let exchange = async {
        let mut stream = BufReader::new(UnixStream::connect(SOCKET).await?);
        stream.write_all(format!("{STATUS_REQUEST}\n").as_bytes()).await?;
        let mut answer = String::new();
        stream.read_line(&mut answer).await?;
        Ok::<_, io::Error>(serde_json::from_str(&answer)?)
    };
    tokio::time::timeout(Duration::from_secs(2), exchange).await.map_err(io::Error::other)?
}

#[tokio::main(flavor = "current_thread")]
async fn main() -> io::Result<()> {
    let screen = device::Screen::open()?;
    let mut button = device::power_button()?;
    let mut stop = signal(SignalKind::terminate())?;
    let mut tick = tokio::time::interval(REFRESH);
    let mut on = false;
    screen.light(false)?;
    screen.write("\x1b[2J")?;

    loop {
        tokio::select! {
            pressed = button.recv() => {
                if pressed.is_none() {
                    return Err(io::Error::other("lost the power button"));
                }
                on = !on;
                if on {
                    tick.reset_immediately(); // draw at once
                    screen.write("\x1b[2J")?;
                    screen.light(true)?;
                } else {
                    screen.light(false)?;
                    screen.write("\x1b[2J")?;
                }
            }
            _ = tick.tick(), if on => {
                let lines = match ask().await {
                    Ok(status) => render::lines(&status),
                    Err(e) => vec![format!("control-plane does not answer: {e}")],
                };
                screen.write(&render::frame(&lines))?;
            }
            _ = stop.recv() => break,
        }
    }
    // leave a usable console behind
    screen.write("\x1b[2J\x1b[H\x1b[?25h")?;
    screen.light(true)
}
