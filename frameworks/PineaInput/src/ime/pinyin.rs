//! Shared, read-only Mandarin dictionary. The numeric spelling is precomputed
//! for each entry, so T9 never explores an exponential tree of letter choices.
use std::sync::OnceLock;

#[derive(Clone, Copy)]
struct Entry {
    roman: &'static str,
    digits: &'static str,
    words: &'static str,
}
#[derive(Clone, Copy)]
pub(super) struct Choice {
    pub word: &'static str,
    pub used: usize,
    pub roman: &'static str,
}

fn entries(source: &'static str) -> Vec<Entry> {
    source
        .lines()
        .filter_map(|line| {
            let (roman, tail) = line.split_once(' ')?;
            let (digits, words) = tail.split_once(' ')?;
            Some(Entry {
                roman,
                digits,
                words,
            })
        })
        .collect()
}
fn dictionary() -> &'static (Vec<Entry>, Vec<Entry>) {
    static LEX: OnceLock<(Vec<Entry>, Vec<Entry>)> = OnceLock::new();
    LEX.get_or_init(|| {
        (
            entries(include_str!("pinyin.txt")),
            entries(include_str!("phrases.txt")),
        )
    })
}
pub(super) fn init() {
    let _ = dictionary();
}

pub(super) fn suggest(input: &str, spelling: &mut usize, out: &mut Vec<Choice>) {
    out.clear();
    if input.is_empty() {
        return;
    }
    let (single, phrases) = dictionary();
    let t9 = input.as_bytes()[0].is_ascii_digit();
    let key = |e: &Entry| if t9 { e.digits } else { e.roman };
    let mut exact = Vec::new();
    let mut complete = Vec::new();
    let mut prefixes = Vec::new();
    let mut future = Vec::new();
    for e in single {
        let k = key(e);
        if k == input {
            exact.push(e)
        } else if input.starts_with(k) {
            prefixes.push(e)
        } else if k.starts_with(input) {
            complete.push(e)
        }
    }
    prefixes.sort_by_key(|e| std::cmp::Reverse(e.roman.len()));
    for e in phrases {
        let k = key(e);
        if input.starts_with(k) {
            out.push(Choice {
                word: e.words,
                used: k.len(),
                roman: e.roman,
            });
        } else if input.len() >= 3 && k.starts_with(input) && future.len() < 4 {
            future.push(Choice {
                word: e.words,
                used: input.len(),
                roman: e.roman,
            });
        }
    }
    out.sort_by_key(|e| std::cmp::Reverse(e.used));
    let heads = out.len();
    let rows = if !exact.is_empty() {
        exact
    } else if !complete.is_empty() {
        complete
    } else {
        prefixes
    };
    // The left badge cycles through readings for an ambiguous numeric code.
    // In mixed mode interleave initial characters instead of hiding common
    // alternatives behind dozens of less likely homophones.
    if *spelling > rows.len() {
        *spelling = 0
    }
    if *spelling > 0 {
        out.clear()
    }
    let mut later = Vec::new();
    for (n, e) in rows.iter().enumerate() {
        if *spelling != 0 && *spelling - 1 != n {
            continue;
        }
        for (offset, (i, ch)) in e.words.char_indices().enumerate() {
            if *spelling == 0 && e.roman.len() > input.len() && offset >= 2 {
                break;
            }
            let v = Choice {
                word: &e.words[i..i + ch.len_utf8()],
                used: input.len().min(e.roman.len()),
                roman: e.roman,
            };
            if offset == 0 {
                out.push(v);
                if n == 0 && *spelling == 0 && input.len() >= 3 {
                    out.append(&mut future);
                }
            } else {
                later.push(v)
            }
        }
    }
    if *spelling == 0 && out.len() == heads {
        out.extend(future)
    }
    out.extend(later);
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn complete_resources() {
        let (letters, phrases) = dictionary();
        assert_eq!(letters.len(), 401);
        assert!(phrases.len() > 200);
        assert_eq!(
            letters
                .iter()
                .map(|e| e.words.chars().count())
                .sum::<usize>(),
            6765
        );
        for entry in letters.iter().chain(phrases) {
            assert!(entry.roman.bytes().all(|b| b.is_ascii_lowercase()));
            let digits = entry
                .roman
                .bytes()
                .map(|b| b"22233344455566677778889999"[(b - b'a') as usize] as char)
                .collect::<String>();
            assert_eq!(entry.digits, digits);
            assert!(!entry.words.is_empty());
        }
    }
}
