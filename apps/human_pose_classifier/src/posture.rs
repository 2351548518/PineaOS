//! Single-detection COCO-17 rules matching Sipeed human_pose_classifier 1.0.1.
//! Coordinates are screen pixels, with +Y downwards. The left/right labels
//! refer to the detected person. Results follow the original display order.

type V = (f64, f64);

fn mid(a: V, b: V) -> V {
    ((a.0 + b.0) * 0.5, (a.1 + b.1) * 0.5)
}

fn angle(a: V, b: V) -> f64 {
    (a.0 * b.1 - a.1 * b.0)
        .atan2(a.0 * b.0 + a.1 * b.1)
        .to_degrees()
}

fn reverse(a: V) -> V {
    (-a.0, -a.1)
}

/// One flattened x,y pair per joint, nose first, right ankle last.
/// No rolling window is shared between people or camera frames.
pub fn classify(points: &[i32]) -> String {
    if points.len() != 34 {
        return "关键点不完整".into();
    }
    let vector = |a: usize, b: usize| {
        (
            points[2 * b] as f64 - points[2 * a] as f64,
            points[2 * b + 1] as f64 - points[2 * a + 1] as f64,
        )
    };
    let pair = |a, b| [vector(a, b), vector(a + 1, b + 1)];
    let trunk = pair(11, 5);
    let body = mid(trunk[0], trunk[1]);
    let tilt = angle((0., -1.), body).abs();
    let thigh = pair(11, 13);
    let hip = thigh.map(|v| angle(body, v));
    let extended = hip.iter().any(|a| a.abs() >= 160.);
    let stance = if tilt >= 80. {
        "躺下"
    } else if !extended {
        "坐下"
    } else if tilt < 30. {
        "直立"
    } else {
        "斜躺"
    };

    let upper = pair(5, 7);
    let forearm = pair(7, 9);
    let mut horizontal = 0u8;
    let mut raised = 0u8;
    let mut heart = true;
    for i in 0..2 {
        let lift = angle(reverse(trunk[i]), upper[i]).abs();
        let straight = angle(reverse(upper[i]), forearm[i]).abs() >= 160.;
        if straight {
            if (80.0..110.0).contains(&lift) {
                horizontal |= 1 << i;
            }
            // In the original classifier, a vertical upper arm is a separate
            // class and only participates in the bent-arm heart gesture.
            if (110.0..160.0).contains(&lift) {
                raised |= 1 << i;
            }
        }
        heart &=
            !straight && lift >= 110. && angle(reverse(body), vector(5 + i, 9 + i)).abs() > 160.;
    }

    let mut text = String::with_capacity(42);
    text.push_str(stance);
    text.push_str(match horizontal {
        1 => "\n向左1",
        2 => "\n向右1",
        3 => "\n双手平举",
        _ => "",
    });
    text.push_str(match raised {
        1 => "\n举左手",
        2 => "\n举右手",
        3 => "\n举双手",
        _ => "",
    });
    if heart {
        text.push_str("\n双手比心");
    }

    // The original leg-spread test uses *signed* left and right hip angles.
    if horizontal == 3
        && hip[0] > 110.
        && hip[0] < 165.
        && -hip[1] > 110.
        && -hip[1] < 165.
        && angle(body, mid(thigh[0], thigh[1])).abs() > 170.
    {
        let shins = pair(13, 15);
        if (0..2).all(|i| angle(reverse(thigh[i]), shins[i]).abs() >= 160.) {
            text.push_str("\n大字型");
        }
    }
    text
}

#[cfg(test)]
mod tests {
    use super::*;

    fn base() -> [i32; 34] {
        [
            100, 53, 109, 51, 91, 51, 116, 55, 84, 55, 120, 90, 80, 90, 120, 120, 80, 120, 120,
            150, 80, 150, 120, 140, 80, 140, 120, 180, 80, 180, 120, 220, 80, 220,
        ]
    }

    #[test]
    fn torso_and_legs() {
        let mut p = base();
        assert_eq!(classify(&p), "直立");
        p[26..30].copy_from_slice(&[160, 140, 120, 140]);
        assert_eq!(classify(&p), "坐下");
        p[10..14].copy_from_slice(&[170, 90, 130, 90]);
        p[26..30].copy_from_slice(&[80, 180, 40, 180]);
        assert_eq!(classify(&p), "斜躺");
        p[10..14].copy_from_slice(&[170, 140, 130, 140]);
        assert_eq!(classify(&p), "躺下");
    }

    #[test]
    fn independent_arms_and_order() {
        let mut p = base();
        p[14..22].copy_from_slice(&[150, 90, 80, 120, 180, 90, 80, 150]);
        assert_eq!(classify(&p), "直立\n向左1");
        p[14..22].copy_from_slice(&[120, 120, 50, 90, 120, 150, 20, 90]);
        assert_eq!(classify(&p), "直立\n向右1");
        p[14..22].copy_from_slice(&[150, 90, 50, 60, 180, 90, 20, 30]);
        assert_eq!(classify(&p), "直立\n向左1\n举右手");
        p[14..22].copy_from_slice(&[150, 60, 50, 90, 180, 30, 20, 90]);
        assert_eq!(classify(&p), "直立\n向右1\n举左手");
        p[14..22].copy_from_slice(&[150, 60, 50, 60, 180, 30, 20, 30]);
        assert_eq!(classify(&p), "直立\n举双手");
        p[14..22].copy_from_slice(&[120, 60, 80, 60, 120, 30, 80, 30]);
        assert_eq!(classify(&p), "直立");
    }

    #[test]
    fn both_elbows_and_wrists_for_heart() {
        let mut p = base();
        p[14..22].copy_from_slice(&[150, 60, 50, 60, 107, 10, 93, 10]);
        assert_eq!(classify(&p), "直立\n双手比心");
        p[20] = 170;
        assert_eq!(classify(&p), "直立");
    }

    #[test]
    fn star_requires_straight_knees_and_outward_legs() {
        let mut p = base();
        p[14..22].copy_from_slice(&[150, 90, 50, 90, 180, 90, 20, 90]);
        assert_eq!(classify(&p), "直立\n双手平举");
        p[26..34].copy_from_slice(&[132, 180, 68, 180, 144, 220, 56, 220]);
        assert_eq!(classify(&p), "直立\n双手平举\n大字型");
        p[30] = 170;
        assert_eq!(classify(&p), "直立\n双手平举");
        p[26..34].copy_from_slice(&[108, 180, 92, 180, 96, 220, 104, 220]);
        assert_eq!(classify(&p), "直立\n双手平举");
    }

    #[test]
    fn malformed_and_multiple_people() {
        assert_eq!(classify(&[]), "关键点不完整");
        assert_eq!(classify(&[0; 35]), "关键点不完整");
        let mut p = base();
        p[14..22].copy_from_slice(&[150, 60, 50, 60, 180, 30, 20, 30]);
        assert_ne!(classify(&p), classify(&base()));
        assert_eq!(classify(&p.map(|x| x * 3 + 800)), classify(&p));
        let wide =
            std::array::from_fn::<_, 34, _>(|i| if i % 3 == 0 { i32::MAX } else { i32::MIN });
        assert!(!classify(&wide).is_empty());
    }
}
