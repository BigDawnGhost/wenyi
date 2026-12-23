//! Compare the content of two archives, whatever their compression and timestamps.

use std::{
    collections::{BTreeSet, HashMap, HashSet},
    path::Path,
};

use anyhow::Result;
use serde::Serialize;

use super::{
    inspect::{all_anchors, attribute_name, open_checked},
    source::{leading, tail, Source, Tree},
};
use crate::epub::{archive::read, workers::ordered_map};

#[derive(Serialize)]
struct Change {
    id: String,
    resource: String,
    node: usize,
    field: String,
    before: Option<String>,
    after: Option<String>,
}

#[derive(Serialize)]
struct Lost {
    resource: String,
    anchor: String,
}

#[derive(Default, Serialize)]
struct Comparison {
    added: Vec<String>,
    removed: Vec<String>,
    modified_members: Vec<String>,
    anchors_removed: Vec<Lost>,
    structural_members: Vec<String>,
    changes: Vec<Change>,
}

#[derive(Default)]
struct Member {
    anchors: Vec<Lost>,
    structural: bool,
    changes: Vec<Change>,
}

pub(super) fn compare(before: &Path, after: &Path, resources: Vec<String>) -> Result<Vec<u8>> {
    let (mut old, mut new) = (open_checked(before)?, open_checked(after)?);
    let resources: HashSet<_> = resources.into_iter().collect();
    let mut found = Comparison::default();
    let names: Vec<_> = old.file_names().map(str::to_owned).collect();
    let mut pairs = Vec::new();
    let mut gone = Vec::new();
    for name in names {
        let first = read(&mut old, &name)?;
        if new.index_for_name(&name).is_none() {
            gone.push((name, first, None));
            continue;
        }
        let second = read(&mut new, &name)?;
        if first != second {
            found.modified_members.push(name.clone());
            pairs.push((name, first, Some(second)));
        }
    }
    gone.sort();
    found.removed = gone.iter().map(|(name, ..)| name.clone()).collect();
    found.added = new
        .file_names()
        .filter(|name| old.index_for_name(name).is_none())
        .map(str::to_owned)
        .collect();
    found.added.sort();
    pairs.extend(gone);
    pairs.retain(|(name, ..)| resources.contains(name));
    let members = ordered_map(pairs, |(name, first, second)| {
        let member = member(&name, &first, second.as_deref()).unwrap_or(Member {
            structural: true,
            ..Member::default()
        });
        (name, member)
    });
    for (name, member) in members {
        found.anchors_removed.extend(member.anchors);
        found.changes.extend(member.changes);
        if member.structural {
            found.structural_members.push(name);
        }
    }
    Ok(serde_json::to_vec(&found)?)
}

fn member(name: &str, before: &[u8], after: Option<&[u8]>) -> Result<Member> {
    let before = Source::read(name, before)?;
    let after = after.map(|data| Source::read(name, data)).transpose()?;
    let old = before.parse()?;
    let new = after.as_ref().map(Source::parse).transpose()?;
    let mut kept: HashMap<String, usize> = HashMap::new();
    for anchor in new.iter().flat_map(all_anchors) {
        *kept.entry(anchor).or_default() += 1;
    }
    let anchors = all_anchors(&old)
        .into_iter()
        .filter(|anchor| match kept.get_mut(anchor) {
            Some(count) if *count > 0 => {
                *count -= 1;
                false
            }
            _ => true,
        })
        .map(|anchor| Lost {
            resource: name.to_owned(),
            anchor,
        })
        .collect();
    let new = new.filter(|new| same_structure(&old, new));
    Ok(Member {
        anchors,
        structural: new.is_none(),
        changes: new.map_or_else(Vec::new, |new| changes(name, &old, &new)),
    })
}

fn same_structure(old: &Tree<'_>, new: &Tree<'_>) -> bool {
    old.len() == new.len()
        && old.nodes().zip(new.nodes()).all(|((_, a), (_, b))| {
            let size = |n: roxmltree::Node<'_, '_>| n.children().filter(|n| !n.is_text()).count();
            a.tag_name() == b.tag_name() && size(a) == size(b)
        })
}

fn changes(name: &str, old: &Tree<'_>, new: &Tree<'_>) -> Vec<Change> {
    let mut found = Vec::new();
    for ((index, a), (_, b)) in old.nodes().zip(new.nodes()) {
        let mut push = |field: &str, before: Option<&str>, after: Option<&str>| {
            if before != after {
                found.push(Change {
                    id: format!("{name}:{index}:{field}"),
                    resource: name.to_owned(),
                    node: index,
                    field: field.to_owned(),
                    before: before.map(str::to_owned),
                    after: after.map(str::to_owned),
                });
            }
        };
        push("text", leading(a), leading(b));
        push("tail", tail(a), tail(b));
        let values = |node: roxmltree::Node<'_, '_>| -> HashMap<String, String> {
            node.attributes()
                .map(|a| (attribute_name(&a), a.value().to_owned()))
                .collect()
        };
        let (before, after) = (values(a), values(b));
        if before != after {
            let keys: BTreeSet<_> = before.keys().chain(after.keys()).collect();
            for key in keys {
                push(
                    &format!("@{key}"),
                    before.get(key).map(String::as_str),
                    after.get(key).map(String::as_str),
                );
            }
        }
    }
    found
}
