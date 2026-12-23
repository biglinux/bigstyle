// SPDX-License-Identifier: GPL-3.0-or-later
//! Fonts installed from files, for this person alone: `~/.local/share/fonts`.

use std::io;
use std::path::Path;
use std::time::Duration;

use adw::prelude::*;
use big_gtk_kit::file_dialog::{self, FileRequest};
use big_os_kit::confinement::{BWRAP, system_only_namespace};
use big_os_kit::subprocess::BigSubprocessSpec;
use gtk::{gio, glib};

use crate::rows::control_row;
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
            glib::spawn_future_local(async move {
                let folder = glib::user_data_dir().join("fonts");
                let done = gio::spawn_blocking(move || {
                    paths
                        .iter()
                        .map(|path| install(path, &folder))
                        .collect::<Vec<_>>()
                })
                .await;
                if let (Some(row), Ok(done)) = (said.upgrade(), done) {
                    say(&row, &done);
                }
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
    if !installed.is_empty() {
        reread();
    }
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

/// Copy the font `file` into `folder` and return the family it holds.
fn install(file: &Path, folder: &Path) -> io::Result<String> {
    let name = file
        .file_name()
        .ok_or_else(|| io::Error::from(io::ErrorKind::InvalidInput))?;
    if std::fs::metadata(file)?.len() > MAX_FONT_BYTES {
        return Err(io::Error::from(io::ErrorKind::FileTooLarge));
    }
    let family = family_in(file)?;
    std::fs::create_dir_all(folder)?;
    let target = folder.join(name);
    if target.canonicalize().ok() == file.canonicalize().ok() {
        return Ok(family);
    }
    // Written beside it first: a program reading fonts now never finds half of one.
    let mut partial = name.to_owned();
    partial.push(".part");
    let partial = folder.join(partial);
    let copied = std::fs::copy(file, &partial).and_then(|_| std::fs::rename(&partial, &target));
    if let Err(error) = copied {
        // The copy failed already; what is left of it is not a font by its name.
        let _ = std::fs::remove_file(&partial);
        return Err(error);
    }
    Ok(family)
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
    use std::path::PathBuf;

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
        std::fs::remove_dir_all(&place).expect("removed");
    }
}
