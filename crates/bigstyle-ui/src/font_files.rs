// SPDX-License-Identifier: GPL-3.0-or-later
//! Fonts installed from files, for this person alone: `~/.local/share/fonts`.

use std::ffi::OsString;
use std::fs::File;
use std::io::{self, BufRead, BufReader};
use std::path::{Path, PathBuf};
use std::time::Duration;

use adw::prelude::*;
use big_gtk_kit::file_dialog::{self, FileRequest};
use big_os_kit::confinement::{BWRAP, system_only_namespace};
use big_os_kit::file_io::{create_dir_all, open_regular, rename_no_replace};
use big_os_kit::subprocess::BigSubprocessSpec;
use gtk::{gio, glib};

use crate::rows::control_row;
use crate::style::hold;
use crate::tr;

/// Font files are a few megabytes; the largest with Chinese, Japanese and Korean pass
/// a hundred.
const MAX_FONT_BYTES: u64 = 256 * 1024 * 1024;

/// The row that installs font files, and says what came of it.
pub(crate) fn row() -> adw::ActionRow {
    let row = control_row(
        &tr("Install a font"),
        &tr("From a file you downloaded, for your account"),
    );
    let choose = gtk::Button::builder()
        .label(tr("Choose the file…"))
        .valign(gtk::Align::Center)
        .build();
    row.add_suffix(&choose);
    row.set_activatable_widget(Some(&choose));
    let said = row.downgrade();
    choose.connect_clicked(move |choose| {
        let request = FileRequest::open_files()
            .titled(tr("Install a font"))
            .offering_content(tr("Fonts"), &["font/ttf", "font/otf", "font/collection"]);
        let parent = choose.root().and_downcast::<gtk::Window>();
        let said = said.clone();
        file_dialog::present_multiple(parent.as_ref(), request, move |chosen| {
            let paths = file_dialog::local_paths(chosen);
            if paths.is_empty() {
                return;
            }
            let held = hold();
            glib::spawn_future_local(async move {
                let folder = glib::user_data_dir().join("fonts");
                let done = gio::spawn_blocking(move || {
                    paths
                        .iter()
                        .map(|path| install(path, &folder))
                        .collect::<Vec<_>>()
                })
                .await;
                if let Ok(done) = done {
                    if done.iter().any(Result::is_ok) {
                        reread();
                    }
                    if let Some(row) = said.upgrade() {
                        say(&row, &done);
                    }
                }
                drop(held);
            });
        });
    });
    row
}

fn say(row: &adw::ActionRow, done: &[io::Result<String>]) {
    let installed: Vec<&str> = done.iter().flatten().map(String::as_str).collect();
    let refused = done.iter().filter_map(|one| one.as_ref().err()).next();
    let words = if let Some(error) = refused {
        log::info!("a font file was not installed: {error}");
        if error.kind() == io::ErrorKind::InvalidData {
            tr("That file is not a font this computer can read")
        } else {
            tr("The font was not installed: {error}").replace("{error}", &error.to_string())
        }
    } else {
        tr("Installed: {fonts}").replace("{fonts}", &installed.join(", "))
    };
    row.set_subtitle(&words);
    row.announce(&words, gtk::AccessibleAnnouncementPriority::Medium);
}

/// Have this program see the fonts just installed: GTK reads fontconfig again when this
/// setting moves. The others see them when they next start.
fn reread() {
    if let Some(settings) = gtk::Settings::default() {
        settings.set_gtk_fontconfig_timestamp(settings.gtk_fontconfig_timestamp().wrapping_add(1));
    }
}

/// Copy the font `file` into `folder`, under a free name when another file has
/// its own, and return the family it holds.
fn install(file: &Path, folder: &Path) -> io::Result<String> {
    if !file.is_file() {
        return Err(io::Error::from(io::ErrorKind::InvalidInput));
    }
    if std::fs::metadata(file)?.len() > MAX_FONT_BYTES {
        return Err(io::Error::from(io::ErrorKind::FileTooLarge));
    }
    let family = family_in(file)?;
    create_dir_all(folder)?;
    let mut free = names(file).map(|name| folder.join(name));
    // Copied beside it first, hidden from fontconfig: a program reading fonts
    // meanwhile never finds half of one.
    let (partial, mut copy) = create_partial(folder)?;
    let published = File::open(file)
        .and_then(|mut font| io::copy(&mut font, &mut copy))
        .and_then(|_| {
            loop {
                let target = free.next().ok_or(io::ErrorKind::AlreadyExists)?;
                match rename_no_replace(&partial, &target) {
                    Err(error) if error.kind() == io::ErrorKind::AlreadyExists => {
                        // Unreadable, it is another file all the same.
                        if same_content(file, &target).unwrap_or(false) {
                            return std::fs::remove_file(&partial);
                        }
                    }
                    done => return done,
                }
            }
        });
    if let Err(error) = published {
        // What is left of a failed copy is not a font by its name.
        let _ = std::fs::remove_file(&partial);
        return Err(error);
    }
    Ok(family)
}

/// The name of `file`, then the same with a number before its extension.
fn names(file: &Path) -> impl Iterator<Item = OsString> {
    let stem = file.file_stem().unwrap_or_default().to_owned();
    let extension = file.extension().map(ToOwned::to_owned);
    (1..1000).map(move |number| {
        let mut name = stem.clone();
        if number > 1 {
            name.push(format!(" ({number})"));
        }
        if let Some(extension) = &extension {
            name.push(".");
            name.push(extension);
        }
        name
    })
}

fn create_partial(folder: &Path) -> io::Result<(PathBuf, File)> {
    let mut number = 0;
    loop {
        let path = folder.join(format!(".bigstyle-{}-{number}.part", std::process::id()));
        match File::create_new(&path) {
            Err(error) if error.kind() == io::ErrorKind::AlreadyExists => number += 1,
            made => return made.map(|file| (path, file)),
        }
    }
}

fn same_content(one: &Path, other: &Path) -> io::Result<bool> {
    let (one, other) = (open_regular(one)?, open_regular(other)?);
    if one.metadata()?.len() != other.metadata()?.len() {
        return Ok(false);
    }
    let (mut one, mut other) = (BufReader::new(one), BufReader::new(other));
    loop {
        let (left, right) = (one.fill_buf()?, other.fill_buf()?);
        let length = left.len().min(right.len());
        if left[..length] != right[..length] {
            return Ok(false);
        }
        if length == 0 {
            return Ok(left.len() == right.len());
        }
        one.consume(length);
        other.consume(length);
    }
}

/// The family of the font `file`, read by fontconfig apart from the person's files;
/// `InvalidData` when it holds none.
fn family_in(file: &Path) -> io::Result<String> {
    let mut arguments = system_only_namespace();
    arguments.extend(["--ro-bind".into(), file.as_os_str().to_owned()]);
    arguments.extend(
        [
            "/font",
            "--",
            "/usr/bin/fc-query",
            "--index=0",
            "--format=%{family[0]}",
            "/font",
        ]
        .map(Into::into),
    );
    let output = BigSubprocessSpec::builder()
        .program(BWRAP)
        .args(arguments)
        .timeout(Duration::from_secs(20))
        .build()
        .run()
        .map_err(io::Error::other)?;
    let family = output.stdout_lossy().trim().to_owned();
    if output.status.success() && !family.is_empty() {
        Ok(family)
    } else {
        Err(io::Error::from(io::ErrorKind::InvalidData))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A file that only calls itself a font leaves the folder as it was.
    #[test]
    fn only_fonts_are_installed() {
        let place = std::env::temp_dir().join(format!("bigstyle-fonts-{}", std::process::id()));
        let folder = place.join("fonts");
        std::fs::create_dir_all(&place).expect("a scratch folder");
        let fake = place.join("fake.ttf");
        std::fs::write(&fake, "not a font").expect("written");
        let error = install(&fake, &folder).expect_err("not a font");
        assert_eq!(error.kind(), io::ErrorKind::InvalidData);
        assert!(!folder.exists());

        let listed = std::process::Command::new("fc-match")
            .args(["--format=%{file}", "sans"])
            .output()
            .expect("fontconfig is installed");
        let font = PathBuf::from(String::from_utf8(listed.stdout).expect("a path"));
        let family = install(&font, &folder).expect("installed");
        assert!(!family.is_empty());
        let copy = folder.join(font.file_name().expect("a name"));
        assert_eq!(
            std::fs::read(&copy).expect("copied"),
            std::fs::read(&font).expect("read")
        );
        // Chosen again it is there already; another font of that name keeps its own.
        install(&font, &folder).expect("installed");
        assert_eq!(files(&folder).len(), 1);
        std::fs::write(&copy, "another font").expect("written");
        std::fs::write(folder.join("mine.part"), "kept").expect("written");
        install(&font, &folder).expect("installed");
        assert_eq!(std::fs::read(&copy).expect("read"), b"another font");
        let mut added = files(&folder);
        added.retain(|file| *file != copy && !file.ends_with("mine.part"));
        let [second] = added.try_into().expect("the font under a free name");
        assert_eq!(
            std::fs::read(second).expect("copied"),
            std::fs::read(&font).expect("read")
        );
        std::fs::remove_dir_all(&place).expect("removed");
    }

    fn files(folder: &Path) -> Vec<PathBuf> {
        std::fs::read_dir(folder)
            .expect("the folder")
            .map(|entry| entry.expect("an entry").path())
            .collect()
    }
}
