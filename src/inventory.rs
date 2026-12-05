use anyhow::{Context, Result, ensure};
use serde::Serialize;
use std::{
    fs,
    path::{Path, PathBuf},
};

#[derive(Serialize)]
pub struct Inventory {
    pub project: PathBuf,
    pub sources: Vec<Source>,
    pub available_interfaces: [&'static str; 2],
}

#[derive(Serialize)]
pub struct Source {
    pub language: &'static str,
    pub marker: PathBuf,
}

pub fn analyze(path: &Path) -> Result<Inventory> {
    let project = project_directory(path)?;
    let mut sources = Vec::new();
    scan(&project, &project, 0, &mut sources)?;
    sources.sort_by(|left, right| left.marker.cmp(&right.marker));
    Ok(Inventory {
        project,
        sources,
        available_interfaces: ["http_json", "command_json"],
    })
}

pub fn project_directory(path: &Path) -> Result<PathBuf> {
    let project = path
        .canonicalize()
        .with_context(|| format!("could not open {}", path.display()))?;
    ensure!(
        project.is_dir(),
        "expected a project directory: {}",
        path.display()
    );
    Ok(project)
}

fn scan(root: &Path, directory: &Path, depth: u8, sources: &mut Vec<Source>) -> Result<()> {
    let entries = fs::read_dir(directory)
        .with_context(|| format!("could not scan {}", directory.display()))?;
    for entry in entries {
        let entry = entry?;
        let kind = entry.file_type()?;
        let name = entry.file_name();
        let name = name.to_string_lossy();
        let path = entry.path();
        if kind.is_dir()
            && depth < 3
            && !name.starts_with('.')
            && !matches!(
                name.as_ref(),
                "node_modules" | "vendor" | "target" | "build" | "dist"
            )
        {
            scan(root, &path, depth + 1, sources)?;
        } else if kind.is_file()
            && let Some(language) = language(&name)
        {
            sources.push(Source {
                language,
                marker: path.strip_prefix(root)?.to_path_buf(),
            });
        }
    }
    Ok(())
}

fn language(name: &str) -> Option<&'static str> {
    Some(match name {
        "pom.xml" => "Java (Maven)",
        "build.gradle" | "build.gradle.kts" => "Java or Kotlin (Gradle)",
        "composer.json" | "index.php" => "PHP",
        "go.mod" | "go.work" => "Go",
        "Cargo.toml" => "Rust",
        "package.json" => "JavaScript or TypeScript",
        "pyproject.toml" | "requirements.txt" => "Python",
        "Gemfile" => "Ruby",
        "mix.exs" => "Elixir",
        "build.sbt" => "Scala",
        "pubspec.yaml" => "Dart",
        "Package.swift" => "Swift",
        "Project.toml" => "Julia",
        "build.zig" => "Zig",
        "CMakeLists.txt" | "meson.build" => "Native (C or C++)",
        name if name.ends_with(".csproj") => "C#",
        _ => return None,
    })
}
