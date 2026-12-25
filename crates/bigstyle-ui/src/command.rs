// SPDX-License-Identifier: GPL-3.0-or-later
//! The `bigstyle` command: one call, its answer or its refusal.

use std::fmt;
use std::path::{Path, PathBuf};
use std::time::Duration;

use big_os_kit::subprocess::{BigSubprocessError, BigSubprocessSpec, find_program};

use crate::tr;

/// The installed command, looked up on `PATH`.
#[must_use]
pub fn installed() -> Option<PathBuf> {
    find_program("bigstyle")
}

/// Why a call gave no answer; its text can be shown as it is.
#[derive(Debug)]
pub enum Failure {
    /// BigStyle is not installed.
    Missing,
    /// It could not be started, or did not finish in time.
    Run(BigSubprocessError),
    /// It refused, in these words.
    Refused(String),
    /// It printed something other than the shape it documents.
    Printed(String),
}

impl fmt::Display for Failure {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Missing => f.write_str(&tr("BigStyle is not installed")),
            Self::Run(error) => error.fmt(f),
            Self::Refused(said) => f.write_str(said),
            Self::Printed(detail) => f.write_str(
                &tr("BigStyle answered in a form this page cannot read: {detail}")
                    .replace("{detail}", detail),
            ),
        }
    }
}

/// What a call that worked said.
#[derive(Debug)]
pub struct Answer {
    /// Its standard output.
    pub printed: String,
    /// What it left out or could not read, each in its words.
    pub warnings: Vec<String>,
}

/// Run `program` with `args`, and `input` on its standard input: what it
/// printed. Blocks for as long as BigStyle takes, about a second for a change.
///
/// # Errors
///
/// [`Failure::Run`] when it could not be started or took over a minute, and
/// [`Failure::Refused`] with the last line it said when it exits with an error.
pub fn run<A: AsRef<str>>(
    program: &Path,
    args: &[A],
    input: Option<String>,
) -> Result<Answer, Failure> {
    let output = BigSubprocessSpec::builder()
        .program(program)
        .args(args.iter().map(AsRef::as_ref))
        .maybe_stdin(input.map(String::into_bytes))
        .timeout(Duration::from_secs(60))
        .build()
        .run()
        .map_err(Failure::Run)?;
    let said = output.stderr_lossy();
    if output.status.success() {
        return Ok(Answer {
            printed: output.stdout_lossy(),
            warnings: said
                .lines()
                .filter_map(|line| line.strip_prefix("bigstyle: warning: "))
                .map(str::to_owned)
                .collect(),
        });
    }
    let last = said
        .lines()
        .rev()
        .find(|line| !line.trim().is_empty())
        .unwrap_or_default();
    // argparse's prefix only repeats the program's name.
    let last = last
        .strip_prefix("bigstyle: error: ")
        .unwrap_or(last)
        .trim();
    Err(Failure::Refused(if last.is_empty() {
        format!("{} exited with {:?}", program.display(), output.status)
    } else {
        last.to_owned()
    }))
}
