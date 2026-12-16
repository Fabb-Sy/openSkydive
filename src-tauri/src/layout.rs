//! Where the bar sits: centred at the top of the screen, just under the menu bar, or where it was dragged.

use serde::{Deserialize, Serialize};

pub const GAP_BELOW_MENU_BAR: f64 = 16.0;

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
    (x, work_area.y + GAP_BELOW_MENU_BAR)
}

pub const POPOVER_GAP: f64 = 6.0;

/// Where a popover goes for a tray icon: below it when the icon is in the top half, above it otherwise,
/// centred on the icon but kept inside the work area.
pub fn popover_origin(icon: Area, work_area: Area, width: f64, height: f64) -> (f64, f64) {
    let centred = icon.x + icon.w / 2.0 - width / 2.0;
    let x = centred.min(work_area.x + work_area.w - width).max(work_area.x);
    let icon_at_top = icon.y + icon.h / 2.0 < work_area.y + work_area.h / 2.0;
    let y = if icon_at_top {
        icon.y + icon.h + POPOVER_GAP
    } else {
        icon.y - height - POPOVER_GAP
    };
    (x, y)
}

/// The size the bar may take on the given work area.
pub fn clamp_size(work_area: Area, width: f64, height: f64) -> (f64, f64) {
    (width.min(work_area.w), height.min(work_area.h - GAP_BELOW_MENU_BAR))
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

/// Where a person dragged the bar: its horizontal centre and its top edge, in logical pixels.
/// The centre, so the pill and the wider panel stay on the same point.
#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct Spot {
    pub centre_x: f64,
    pub top: f64,
}

/// How close to a screen's centre line, in logical pixels, a dragged bar snaps onto it.
pub const SNAP: f64 = 12.0;

/// Keeps a bar of this size wholly inside the area, its left and top edges winning when it is too big.
fn clamp_spot(spot: Spot, area: Area, width: f64, height: f64) -> Spot {
    let half = width / 2.0;
    Spot {
        centre_x: spot.centre_x.min(area.x + area.w - half).max(area.x + half),
        top: spot.top.min(area.y + area.h - height).max(area.y),
    }
}

/// The top-left corner for a bar of the given size at a saved spot.
pub fn spot_origin(spot: Spot, area: Area, width: f64, height: f64) -> (f64, f64) {
    let kept = clamp_spot(spot, area, width, height);
    (kept.centre_x - width / 2.0, kept.top)
}

pub fn spot_of((x, y, w, _): Placement) -> Spot {
    Spot {
        centre_x: x + w / 2.0,
        top: y,
    }
}

fn distance((x, y): (f64, f64), area: Area) -> f64 {
    let dx = (area.x - x).max(x - (area.x + area.w)).max(0.0);
    let dy = (area.y - y).max(y - (area.y + area.h)).max(0.0);
    dx.hypot(dy)
}

/// The area holding the point, or else the one closest to it, such as the screen under a menu bar.
pub fn nearest_area(point: (f64, f64), areas: &[Area]) -> Option<Area> {
    areas
        .iter()
        .copied()
        .min_by(|a, b| distance(point, *a).total_cmp(&distance(point, *b)))
}

/// Where the bar goes when the pointer has moved `dx`, `dy` since the drag began at `from`.
pub fn dragged(from: Spot, dx: f64, dy: f64, areas: &[Area], width: f64, height: f64) -> Spot {
    let moved = Spot {
        centre_x: from.centre_x + dx,
        top: from.top + dy,
    };
    let Some(area) = nearest_area((moved.centre_x, moved.top), areas) else {
        return moved;
    };
    let centre = area.x + area.w / 2.0;
    let snapped = if (moved.centre_x - centre).abs() < SNAP {
        Spot {
            centre_x: centre,
            ..moved
        }
    } else {
        moved
    };
    clamp_spot(snapped, area, width, height)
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
        assert_eq!(bar_origin(SCREEN, 400.0).1, 41.0);
    }

    #[test]
    fn a_second_screen_to_the_right_is_offset_by_its_origin() {
        let right = Area {
            x: 1440.0,
            y: 0.0,
            w: 1920.0,
            h: 1080.0,
        };
        assert_eq!(bar_origin(right, 400.0), (2200.0, 16.0));
    }

    #[test]
    fn a_bar_wider_than_the_screen_starts_at_its_left_edge() {
        assert_eq!(bar_origin(SCREEN, 2000.0).0, 0.0);
    }

    const MAC_ICON: Area = Area {
        x: 1200.0,
        y: 0.0,
        w: 24.0,
        h: 24.0,
    };
    const WINDOWS_ICON: Area = Area {
        x: 1700.0,
        y: 1050.0,
        w: 24.0,
        h: 30.0,
    };
    const FULL_HD: Area = Area {
        x: 0.0,
        y: 0.0,
        w: 1920.0,
        h: 1040.0,
    };

    #[test]
    fn a_popover_hangs_below_an_icon_at_the_top() {
        assert_eq!(popover_origin(MAC_ICON, SCREEN, 400.0, 100.0), (1012.0, 30.0));
    }

    #[test]
    fn a_popover_sits_above_an_icon_at_the_bottom() {
        assert_eq!(popover_origin(WINDOWS_ICON, FULL_HD, 400.0, 100.0), (1512.0, 944.0));
    }

    #[test]
    fn a_popover_stays_on_screen_at_the_right_edge() {
        let corner = Area {
            x: 1430.0,
            y: 0.0,
            w: 24.0,
            h: 24.0,
        };
        assert_eq!(popover_origin(corner, SCREEN, 400.0, 100.0).0, 1040.0);
    }

    #[test]
    fn a_popover_stays_on_screen_at_the_left_edge() {
        let corner = Area {
            x: 0.0,
            y: 0.0,
            w: 24.0,
            h: 24.0,
        };
        assert_eq!(popover_origin(corner, SCREEN, 400.0, 100.0).0, 0.0);
    }

    #[test]
    fn a_bar_is_never_taller_or_wider_than_the_work_area() {
        assert_eq!(clamp_size(SCREEN, 2000.0, 2000.0), (1440.0, 875.0 - GAP_BELOW_MENU_BAR));
        assert_eq!(clamp_size(SCREEN, 400.0, 48.0), (400.0, 48.0));
    }

    const RIGHT_SCREEN: Area = Area {
        x: 1440.0,
        y: 0.0,
        w: 1920.0,
        h: 1080.0,
    };

    #[test]
    fn a_saved_spot_centres_the_bar_on_it() {
        let spot = Spot {
            centre_x: 300.0,
            top: 200.0,
        };
        assert_eq!(spot_origin(spot, SCREEN, 400.0, 48.0), (100.0, 200.0));
    }

    #[test]
    fn a_spot_by_the_edge_keeps_the_bar_on_screen() {
        let spot = Spot {
            centre_x: 1400.0,
            top: 880.0,
        };
        assert_eq!(spot_origin(spot, SCREEN, 400.0, 48.0), (1040.0, 852.0));
    }

    #[test]
    fn the_spot_of_a_placement_is_its_centre_and_top() {
        assert_eq!(
            spot_of((100.0, 41.0, 640.0, 48.0)),
            Spot {
                centre_x: 420.0,
                top: 41.0
            }
        );
    }

    #[test]
    fn a_drag_moves_the_spot_with_the_pointer() {
        let from = Spot {
            centre_x: 300.0,
            top: 100.0,
        };
        assert_eq!(
            dragged(from, 50.0, 30.0, &[SCREEN], 400.0, 48.0),
            Spot {
                centre_x: 350.0,
                top: 130.0
            }
        );
    }

    #[test]
    fn a_drag_near_the_centre_line_snaps_to_it() {
        let from = Spot {
            centre_x: 300.0,
            top: 100.0,
        };
        assert_eq!(dragged(from, 410.0, 0.0, &[SCREEN], 400.0, 48.0).centre_x, 720.0);
        assert_eq!(dragged(from, 400.0, 0.0, &[SCREEN], 400.0, 48.0).centre_x, 700.0);
        assert_eq!(dragged(from, 408.0, 0.0, &[SCREEN], 400.0, 48.0).centre_x, 708.0);
    }

    #[test]
    fn a_drag_past_the_edge_stops_at_it() {
        let from = Spot {
            centre_x: 300.0,
            top: 100.0,
        };
        assert_eq!(
            dragged(from, -500.0, -200.0, &[SCREEN], 400.0, 48.0),
            Spot {
                centre_x: 200.0,
                top: 25.0
            }
        );
    }

    #[test]
    fn a_drag_onto_a_second_screen_lands_on_it() {
        let from = Spot {
            centre_x: 1300.0,
            top: 100.0,
        };
        let to = dragged(from, 600.0, 0.0, &[SCREEN, RIGHT_SCREEN], 400.0, 48.0);
        assert_eq!(
            to,
            Spot {
                centre_x: 1900.0,
                top: 100.0
            }
        );
    }

    #[test]
    fn a_point_off_every_screen_belongs_to_the_nearest_one() {
        assert_eq!(nearest_area((700.0, 5.0), &[SCREEN, RIGHT_SCREEN]), Some(SCREEN));
        assert_eq!(
            nearest_area((3000.0, 500.0), &[SCREEN, RIGHT_SCREEN]),
            Some(RIGHT_SCREEN)
        );
        assert_eq!(nearest_area((0.0, 0.0), &[]), None);
    }

    #[test]
    fn a_point_below_two_stacked_screens_belongs_to_the_lower_one() {
        let lower = Area {
            x: 0.0,
            y: 900.0,
            w: 1440.0,
            h: 900.0,
        };
        assert_eq!(nearest_area((700.0, 1850.0), &[SCREEN, lower]), Some(lower));
    }
}
