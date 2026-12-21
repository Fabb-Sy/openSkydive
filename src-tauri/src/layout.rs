//! Centre the island near the top of the primary work area.

fn top_gap(area: Area) -> f64 {
    (area.h * 0.08).round()
}

/// A rectangle in logical (scale-independent) pixels.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Area {
    pub x: f64,
    pub y: f64,
    pub w: f64,
    pub h: f64,
}

/// The top-left corner for a bar of the given size on the given work area.
pub fn bar_origin(work_area: Area, width: f64) -> (f64, f64) {
    let x = work_area.x + ((work_area.w - width) / 2.0).max(0.0);
    (x, work_area.y + top_gap(work_area))
}

/// The size the bar may take on the given work area.
pub fn clamp_size(work_area: Area, width: f64, height: f64) -> (f64, f64) {
    (width.min(work_area.w), height.min(work_area.h - top_gap(work_area)))
}

/// Where the bar was last put and how big it was: `(x, y, w, h)` in logical pixels.
pub type Placement = (f64, f64, f64, f64);

/// Whether the window must be moved or resized; asking the window to stay put still redraws it.
pub fn needs_move(last: Option<Placement>, next: Placement) -> bool {
    let Some((x, y, w, h)) = last else {
        return true;
    };
    let (nx, ny, nw, nh) = next;
    [(x, nx), (y, ny), (w, nw), (h, nh)]
        .iter()
        .any(|(a, b)| (a - b).abs() >= 0.5)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_first_placement_always_moves() {
        assert!(needs_move(None, (10.0, 20.0, 520.0, 48.0)));
    }

    #[test]
    fn the_same_placement_does_not_move() {
        let at = (1020.0, 41.0, 520.0, 48.0);
        assert!(!needs_move(Some(at), at));
    }

    #[test]
    fn a_change_in_height_alone_moves() {
        assert!(needs_move(
            Some((1020.0, 41.0, 520.0, 48.0)),
            (1020.0, 41.0, 520.0, 96.0)
        ));
    }

    #[test]
    fn less_than_half_a_pixel_does_not_move() {
        assert!(!needs_move(
            Some((1020.0, 41.0, 520.0, 48.0)),
            (1020.2, 41.0, 520.0, 48.3)
        ));
    }

    const SCREEN: Area = Area {
        x: 0.0,
        y: 25.0,
        w: 1440.0,
        h: 875.0,
    };

    #[test]
    fn the_bar_is_centred_horizontally() {
        assert_eq!(bar_origin(SCREEN, 400.0).0, 520.0);
    }

    #[test]
    fn the_bar_sits_just_below_the_top_of_the_work_area() {
        assert_eq!(bar_origin(SCREEN, 400.0).1, 95.0);
    }

    #[test]
    fn a_second_screen_to_the_right_is_offset_by_its_origin() {
        let right = Area {
            x: 1440.0,
            y: 0.0,
            w: 1920.0,
            h: 1080.0,
        };
        assert_eq!(bar_origin(right, 400.0), (2200.0, 86.0));
    }

    #[test]
    fn a_bar_wider_than_the_screen_starts_at_its_left_edge() {
        assert_eq!(bar_origin(SCREEN, 2000.0).0, 0.0);
    }

    #[test]
    fn a_bar_is_never_taller_or_wider_than_the_work_area() {
        assert_eq!(clamp_size(SCREEN, 2000.0, 2000.0), (1440.0, 805.0));
        assert_eq!(clamp_size(SCREEN, 400.0, 48.0), (400.0, 48.0));
    }
}
