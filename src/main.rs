mod inventory;
#[path = "../templates/app/src/source.rs"]
mod source;

use anyhow::{Context, Result, ensure};
use clap::{Args, Parser, Subcommand, ValueEnum};
use serde::{Deserialize, Serialize};
use source::{Operation, Outcome, REPLAY_PATH, Source, get_json};
use std::{
    fs,
    io::Write,
    path::{Path, PathBuf},
    process::{Command, ExitCode},
};

#[derive(Parser)]
#[command(version, about = "Move one existing feature at a time to Dioxus")]
struct Cli {
    #[command(subcommand)]
    command: Action,
}

#[derive(Subcommand)]
enum Action {
    /// Identify source ecosystems by project manifests.
    Analyze { project: PathBuf },
    /// Generate a Dioxus web application for an existing HTTP or command operation.
    Convert {
        project: PathBuf,
        #[command(flatten)]
        source: SourceArgs,
        #[arg(long)]
        out: PathBuf,
    },
    /// Record expected statuses and JSON results from the source.
    Record {
        #[arg(long, default_value = ".")]
        project: PathBuf,
        #[command(flatten)]
        source: SourceArgs,
        #[arg(long = "case", required = true)]
        cases: Vec<String>,
        #[arg(long)]
        out: PathBuf,
    },
    /// Replay recorded inputs through a running generated Dioxus app.
    Verify {
        baseline: PathBuf,
        #[arg(long)]
        app: String,
    },
    /// Profile a representative command using fast-anything or samply.
    Profile {
        #[arg(long, value_enum, default_value_t = Profiler::Fast)]
        profiler: Profiler,
        #[arg(long, default_value = ".")]
        project: PathBuf,
        #[arg(last = true, required = true)]
        command: Vec<String>,
    },
}

#[derive(Clone, Copy, ValueEnum)]
enum Profiler {
    Fast,
    Native,
}

#[derive(Args)]
struct SourceArgs {
    /// URL of a read-only GET endpoint returning JSON on success and error.
    #[arg(long, required_unless_present = "program", conflicts_with = "program")]
    url: Option<String>,
    /// Query parameter used by the source endpoint for the form input.
    #[arg(long, default_value = "q")]
    query: String,
    #[arg(long, default_value = "Dioxus application")]
    label: String,
    /// Executable that reads UTF-8 on stdin and returns JSON on stdout.
    #[arg(long)]
    program: Option<PathBuf>,
    /// Fixed arguments passed to --program.
    #[arg(last = true, requires = "program")]
    args: Vec<String>,
}

impl SourceArgs {
    fn operation(self, project: &Path) -> Result<Operation> {
        let cwd = inventory::project_directory(project)?;
        let source = match (self.url, self.program) {
            (Some(url), None) => Source::Http {
                url,
                query: self.query,
            },
            (None, Some(program)) => Source::Command {
                program,
                args: self.args,
                cwd,
            },
            _ => anyhow::bail!("choose exactly one of --url and --program"),
        };
        let operation = Operation {
            label: self.label,
            source,
        };
        operation.validate()?;
        Ok(operation)
    }
}

#[derive(Serialize, Deserialize)]
struct Baseline {
    version: u32,
    cases: Vec<Case>,
}

#[derive(Serialize, Deserialize)]
struct Case {
    input: String,
    outcome: Outcome,
}

#[tokio::main]
async fn main() -> ExitCode {
    match run(Cli::parse().command).await {
        Ok(code) => ExitCode::from(code),
        Err(error) => {
            eprintln!("error: {error:#}");
            ExitCode::FAILURE
        }
    }
}

async fn run(action: Action) -> Result<u8> {
    match action {
        Action::Analyze { project } => println!(
            "{}",
            serde_json::to_string_pretty(&inventory::analyze(&project)?)?
        ),
        Action::Convert {
            project,
            source,
            out,
        } => {
            convert(source.operation(&project)?, &out)?;
            println!("Generated Dioxus app: {}", out.display());
        }
        Action::Record {
            project,
            source,
            cases,
            out,
        } => record(source.operation(&project)?, cases, &out).await?,
        Action::Verify { baseline, app } => verify(&baseline, &app).await?,
        Action::Profile {
            profiler,
            project,
            command,
        } => return profile(profiler, &project, &command),
    }
    Ok(0)
}

fn convert(operation: Operation, output: &Path) -> Result<()> {
    let operation = serde_json::to_vec_pretty(&operation)?;
    fs::create_dir(output).with_context(|| {
        format!(
            "could not create a new output directory at {}",
            output.display()
        )
    })?;
    fs::create_dir(output.join("src"))?;
    fs::write(
        output.join("Cargo.toml"),
        include_str!("../templates/app/Cargo.toml"),
    )?;
    fs::write(
        output.join("Cargo.lock"),
        include_str!("../templates/app/Cargo.lock"),
    )?;
    fs::write(
        output.join("src/main.rs"),
        include_str!("../templates/app/src/main.rs"),
    )?;
    fs::write(
        output.join("src/source.rs"),
        include_str!("../templates/app/src/source.rs"),
    )?;
    fs::write(output.join("operation.json"), operation)?;
    Ok(())
}

async fn record(operation: Operation, inputs: Vec<String>, output: &Path) -> Result<()> {
    let client = source::client()?;
    let mut cases = Vec::with_capacity(inputs.len());
    for input in inputs {
        let outcome = operation
            .run(&client, &input)
            .await
            .with_context(|| format!("recording case {}", cases.len() + 1))?;
        cases.push(Case { input, outcome });
    }
    let baseline = Baseline { version: 1, cases };
    let parent = output
        .parent()
        .filter(|path| !path.as_os_str().is_empty())
        .unwrap_or(Path::new("."));
    let mut staging = tempfile::NamedTempFile::new_in(parent)?;
    serde_json::to_writer_pretty(staging.as_file_mut(), &baseline)?;
    staging.as_file_mut().write_all(b"\n")?;
    staging
        .persist_noclobber(output)
        .with_context(|| format!("could not create a new baseline at {}", output.display()))?;
    println!(
        "Recorded {} case(s): {}",
        baseline.cases.len(),
        output.display()
    );
    Ok(())
}

async fn verify(baseline: &Path, app: &str) -> Result<()> {
    let baseline: Baseline = serde_json::from_slice(&fs::read(baseline)?)?;
    ensure!(
        baseline.version == 1 && !baseline.cases.is_empty(),
        "expected a nonempty version 1 baseline"
    );
    let url = source::http_url(app)?.join(REPLAY_PATH)?;
    let client = source::client()?;
    let mut failures = 0;
    for (index, case) in baseline.cases.iter().enumerate() {
        let number = index + 1;
        let replay = async {
            let (status, body) = get_json(&client, url.clone(), "input", &case.input).await?;
            ensure!(
                status == 200,
                "Dioxus replay returned HTTP {status}: {body}"
            );
            Ok(serde_json::from_value::<Outcome>(body)?)
        }
        .await;
        match replay {
            Ok(actual) if actual == case.outcome => {
                println!("PASS {number} ({})", actual.status_label());
            }
            Ok(actual) => {
                failures += 1;
                println!(
                    "FAIL {number} (expected {}, received {}, JSON match: {})",
                    case.outcome.status_label(),
                    actual.status_label(),
                    case.outcome.body() == actual.body()
                );
            }
            Err(error) => {
                failures += 1;
                println!("FAIL {number} ({error})");
            }
        }
    }
    ensure!(
        failures == 0,
        "{failures} of {} case(s) failed",
        baseline.cases.len()
    );
    println!("Verified {} case(s)", baseline.cases.len());
    Ok(())
}

fn profile(profiler: Profiler, project: &Path, command: &[String]) -> Result<u8> {
    let (program, arguments): (&str, &[&str]) = match profiler {
        Profiler::Fast => ("fast-anything", &["scan", "--json", "--"]),
        Profiler::Native => ("samply", &["record"]),
    };
    let status = Command::new(program)
        .current_dir(inventory::project_directory(project)?)
        .args(arguments)
        .args(command)
        .status()
        .with_context(|| {
            format!("could not execute {program}. Make sure it is installed and on PATH")
        })?;
    Ok(status
        .code()
        .and_then(|code| u8::try_from(code).ok())
        .unwrap_or(1))
}
