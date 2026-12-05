use anyhow::{Context, Result, ensure};
use reqwest::{Client, Url, redirect::Policy};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::{
    path::{Path, PathBuf},
    process::Stdio,
    time::Duration,
};
use tokio::{
    io::{AsyncReadExt, AsyncWriteExt},
    process::Command,
    time::timeout,
};

const LIMIT: usize = 1024 * 1024;
const DEADLINE: Duration = Duration::from_secs(15);
pub const REPLAY_PATH: &str = "/api/dioxus-anything";

#[derive(Debug, Serialize, Deserialize)]
pub struct Operation {
    pub label: String,
    pub source: Source,
}

#[derive(Debug, Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
pub enum Source {
    Http {
        url: String,
        query: String,
    },
    Command {
        program: PathBuf,
        args: Vec<String>,
        cwd: PathBuf,
    },
}

impl Operation {
    pub fn validate(&self) -> Result<()> {
        ensure!(!self.label.trim().is_empty(), "operation label is empty");
        match &self.source {
            Source::Http { url, query } => {
                ensure!(!query.trim().is_empty(), "query parameter name is empty");
                let url = http_url(url)?;
                ensure!(
                    !url.query_pairs().any(|(name, _)| name == query.as_str()),
                    "endpoint already includes the input query parameter"
                );
            }
            Source::Command { program, cwd, .. } => {
                ensure!(!program.as_os_str().is_empty(), "program is empty");
                ensure!(
                    cwd.is_absolute() && cwd.is_dir(),
                    "command source directory is unavailable"
                );
            }
        }
        Ok(())
    }

    pub async fn run(&self, client: &Client, input: &str) -> Result<Outcome> {
        match &self.source {
            Source::Http { url, query } => {
                let (status, body) = get_json(client, http_url(url)?, query, input).await?;
                Ok(Outcome::Http { status, body })
            }
            Source::Command { program, args, cwd } => run_command(program, args, cwd, input).await,
        }
    }
}

#[derive(Debug, PartialEq, Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
pub enum Outcome {
    Http { status: u16, body: Value },
    Command { exit_code: i32, body: Value },
}

impl Outcome {
    pub fn status_label(&self) -> String {
        match self {
            Self::Http { status, .. } => format!("HTTP {status}"),
            Self::Command { exit_code, .. } => format!("Exit {exit_code}"),
        }
    }

    pub fn body(&self) -> &Value {
        match self {
            Self::Http { body, .. } | Self::Command { body, .. } => body,
        }
    }
}

pub fn http_url(value: &str) -> Result<Url> {
    let url = Url::parse(value).context("expected an absolute HTTP(S) URL")?;
    ensure!(
        matches!(url.scheme(), "http" | "https") && url.host_str().is_some(),
        "expected an absolute HTTP(S) URL"
    );
    ensure!(
        url.username().is_empty() && url.password().is_none() && url.fragment().is_none(),
        "HTTP URLs must omit credentials and fragments"
    );
    Ok(url)
}

pub fn client() -> Result<Client> {
    Client::builder()
        .timeout(DEADLINE)
        .redirect(Policy::none())
        .build()
        .context("could not initialize the HTTP client")
}

pub async fn get_json(
    client: &Client,
    mut url: Url,
    query: &str,
    input: &str,
) -> Result<(u16, Value)> {
    url.query_pairs_mut().append_pair(query, input);
    let mut response = client
        .get(url)
        .header(reqwest::header::ACCEPT, "application/json")
        .send()
        .await
        .map_err(|error| error.without_url())
        .context("HTTP request failed")?;
    let status = response.status().as_u16();
    let mut body = Vec::new();
    while let Some(chunk) = response
        .chunk()
        .await
        .map_err(|error| error.without_url())?
    {
        ensure!(
            body.len() + chunk.len() <= LIMIT,
            "HTTP response exceeds 1 MiB"
        );
        body.extend_from_slice(&chunk);
    }
    let body = serde_json::from_slice(&body)
        .with_context(|| format!("HTTP {status} returned a response that is not JSON"))?;
    Ok((status, body))
}

async fn run_command(program: &Path, args: &[String], cwd: &Path, input: &str) -> Result<Outcome> {
    let program = if program.is_relative() && program.components().count() > 1 {
        cwd.join(program)
    } else {
        program.to_path_buf()
    };
    let mut child = Command::new(&program)
        .current_dir(cwd)
        .args(args)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .kill_on_drop(true)
        .spawn()
        .with_context(|| format!("could not start {}", program.display()))?;
    let mut stdin = child.stdin.take().context("could not open command stdin")?;
    let stdout = child
        .stdout
        .take()
        .context("could not open command stdout")?;
    timeout(DEADLINE, async {
        let write = async move { stdin.write_all(input.as_bytes()).await };
        let read = async move {
            let mut output = Vec::new();
            stdout
                .take(LIMIT as u64 + 1)
                .read_to_end(&mut output)
                .await?;
            Ok(output)
        };
        let (_, output) = tokio::try_join!(write, read)?;
        ensure!(output.len() <= LIMIT, "command output exceeds 1 MiB");
        let exit_code = child
            .wait()
            .await?
            .code()
            .context("command terminated without an exit code")?;
        let body = serde_json::from_slice(&output)
            .with_context(|| format!("command exited with {exit_code} and stdout was not JSON"))?;
        Ok(Outcome::Command { exit_code, body })
    })
    .await
    .context("command timed out after 15 seconds")?
}
