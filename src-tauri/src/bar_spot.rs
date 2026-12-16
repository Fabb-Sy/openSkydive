//! The spot a person dragged the bar to, kept in its own file so saving settings never overwrites it.

use std::fs;
use std::io;
use std::path::PathBuf;

use crate::layout::Spot;

pub struct SpotFile {
    path: PathBuf,
}

impl SpotFile {
    pub fn new(path: PathBuf) -> Self {
        Self { path }
    }

    /// The saved spot; none when nothing was saved or the file cannot be read as one, which is logged.
    pub fn load(&self) -> Option<Spot> {
        let text = match fs::read_to_string(&self.path) {
            Ok(text) => text,
            Err(error) if error.kind() == io::ErrorKind::NotFound => return None,
            Err(error) => return self.unreadable(&error),
        };
        serde_json::from_str(&text).unwrap_or_else(|error| self.unreadable(&error))
    }

    fn unreadable(&self, error: &dyn std::fmt::Display) -> Option<Spot> {
        eprintln!("openSkydive: ignoring {}: {error}", self.path.display());
        None
    }

    /// Saves the spot, or forgets it so the bar goes back to its default place.
    pub fn save(&self, spot: Option<Spot>) -> io::Result<()> {
        let Some(spot) = spot else {
            return match fs::remove_file(&self.path) {
                Err(error) if error.kind() == io::ErrorKind::NotFound => Ok(()),
                other => other,
            };
        };
        if let Some(dir) = self.path.parent() {
            fs::create_dir_all(dir)?;
        }
        fs::write(&self.path, serde_json::to_string(&spot)?)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn file() -> (tempfile::TempDir, SpotFile) {
        let dir = tempfile::tempdir().unwrap();
        let file = SpotFile::new(dir.path().join("nested").join("bar-spot.json"));
        (dir, file)
    }

    #[test]
    fn nothing_saved_means_the_default_place() {
        let (_dir, file) = file();
        assert_eq!(file.load(), None);
    }

    #[test]
    fn a_saved_spot_comes_back() {
        let (_dir, file) = file();
        let spot = Spot {
            centre_x: 420.5,
            top: 64.0,
        };
        file.save(Some(spot)).unwrap();
        assert_eq!(file.load(), Some(spot));
    }

    #[test]
    fn forgetting_the_spot_goes_back_to_the_default_place() {
        let (_dir, file) = file();
        file.save(Some(Spot {
            centre_x: 1.0,
            top: 2.0,
        }))
        .unwrap();
        file.save(None).unwrap();
        assert_eq!(file.load(), None);
        file.save(None).unwrap();
    }

    #[test]
    fn a_damaged_file_means_the_default_place() {
        let (_dir, file) = file();
        fs::create_dir_all(file.path.parent().unwrap()).unwrap();
        fs::write(&file.path, "{\"centreX\": \"left\"}").unwrap();
        assert_eq!(file.load(), None);
    }

    #[test]
    fn the_file_names_its_fields_in_camel_case() {
        let (_dir, file) = file();
        file.save(Some(Spot {
            centre_x: 3.0,
            top: 4.0,
        }))
        .unwrap();
        assert_eq!(fs::read_to_string(&file.path).unwrap(), r#"{"centreX":3.0,"top":4.0}"#);
    }
}
