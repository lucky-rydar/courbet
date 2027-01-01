mod device;
mod graphics;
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

/// How the status gets onto the screen. Text is the fallback that needs no GPU.
enum View {
    Graphic(Box<graphics::Graphics>),
    Text,
}

impl View {
    fn open(text_only: bool) -> View {
        if !text_only {
            match graphics::Graphics::open() {
                Ok(graphics) => {
                    eprintln!("drawing with {}", graphics.gpu_name());
                    return View::Graphic(Box::new(graphics));
                }
                Err(e) => eprintln!("no graphics, showing text: {e}"),
            }
        }
        View::Text
    }

    async fn draw(&mut self, screen: &device::Screen) -> io::Result<()> {
        let status = ask().await.map_err(|e| format!("control-plane does not answer: {e}"));
        if let View::Graphic(graphics) = self {
            match graphics.draw(status.as_ref().map_err(String::as_str)) {
                Ok(()) => return Ok(()),
                Err(e) => {
                    eprintln!("graphics failed, showing text: {e}");
                    *self = View::Text; // dropping the graphics gives the console back
                    screen.write("\x1b[2J")?;
                }
            }
        }
        let lines = match status {
            Ok(status) => render::lines(&status),
            Err(message) => vec![message],
        };
        screen.write(&render::frame(&lines))
    }
}

#[tokio::main(flavor = "current_thread")]
async fn main() -> io::Result<()> {
    let text_only = std::env::args().any(|a| a == "--text");
    let screen = device::Screen::open()?;
    screen.light(false)?;
    screen.write("\x1b[2J")?;
    let mut view = View::open(text_only);
    let mut button = device::power_button()?;
    let mut stop = signal(SignalKind::terminate())?;
    let mut tick = tokio::time::interval(REFRESH);
    let mut on = false;

    loop {
        tokio::select! {
            pressed = button.recv() => {
                if pressed.is_none() {
                    return Err(io::Error::other("lost the power button"));
                }
                on = !on;
                if on {
                    screen.write("\x1b[2J")?;
                    view.draw(&screen).await?; // before the light, so no old picture flashes
                    screen.light(true)?;
                    tick.reset();
                } else {
                    screen.light(false)?;
                    screen.write("\x1b[2J")?;
                }
            }
            _ = tick.tick(), if on => view.draw(&screen).await?,
            _ = stop.recv() => break,
        }
    }
    // leave a usable console behind
    drop(view);
    screen.write("\x1b[2J\x1b[H\x1b[?25h")?;
    screen.light(true)
}
