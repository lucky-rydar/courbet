//! Answer requests on the socket.

use std::{io, path::Path, sync::Arc, time::Duration};

use protocol::{Status, STATUS_REQUEST};
use tokio::{
    io::{AsyncBufReadExt, AsyncWriteExt, BufReader},
    net::{UnixListener, UnixStream},
};

pub type Source = Arc<dyn Fn() -> Status + Send + Sync>;

pub fn bind(path: &Path) -> io::Result<UnixListener> {
    let _ = std::fs::remove_file(path); // left over from a previous run
    let listener = UnixListener::bind(path)?;
    // the answers are read-only, so every local user may ask
    std::fs::set_permissions(path, std::os::unix::fs::PermissionsExt::from_mode(0o666))?;
    Ok(listener)
}

async fn talk(stream: UnixStream, source: Source) -> io::Result<()> {
    let (read, mut write) = stream.into_split();
    let mut lines = BufReader::new(read).lines();
    while let Some(line) = lines.next_line().await? {
        let mut answer = match line.trim() {
            STATUS_REQUEST => serde_json::to_string(&source())?,
            _ => r#"{"error":"unknown request"}"#.to_string(),
        };
        answer.push('\n');
        write.write_all(answer.as_bytes()).await?;
    }
    Ok(())
}

pub async fn serve(listener: UnixListener, source: Source) {
    loop {
        match listener.accept().await {
            Ok((stream, _)) => {
                tokio::spawn(talk(stream, source.clone()));
            }
            Err(e) => {
                eprintln!("accept: {e}");
                tokio::time::sleep(Duration::from_secs(1)).await;
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[tokio::test]
    async fn answers_status_over_the_socket() {
        let path = std::env::temp_dir().join(format!("cp-{}.sock", std::process::id()));
        let listener = bind(&path).unwrap();
        let source: Source = Arc::new(|| Status { hostname: "courbet".into(), ..Status::default() });
        tokio::spawn(serve(listener, source));

        let mut stream = BufReader::new(UnixStream::connect(&path).await.unwrap());
        for (request, expected) in [("status\n", "courbet"), ("reboot\n", "unknown request")] {
            stream.write_all(request.as_bytes()).await.unwrap();
            let mut answer = String::new();
            stream.read_line(&mut answer).await.unwrap();
            assert!(answer.contains(expected), "{answer}");
        }
        std::fs::remove_file(path).unwrap();
    }
}
