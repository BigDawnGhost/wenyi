//! Build replacement members without changing the original archive.

use std::{
    collections::{BTreeMap, HashMap, HashSet},
    ops::Range,
    path::Path,
};

use anyhow::{ensure, Context, Result};
use indexmap::IndexMap;
use roxmltree::Node;
use serde::Deserialize;

use super::{
    inspect::{index, open_checked},
    navigation::{create, Edit, Outline},
    source::{attribute, attribute_value, leading, local, tail, text_value, Source, Splices, Tree},
};
use crate::epub::{
    archive::{open, read, rewrite},
    ingest::toc_member,
    links::{resolve, validate_path},
};

const MIMETYPE: &[u8] = b"application/epub+zip";

#[derive(Clone, Copy, Deserialize, Eq, Ord, PartialEq, PartialOrd)]
#[serde(rename_all = "lowercase")]
pub(super) enum Field {
    Text,
    Tail,
    Href,
    Src,
}

#[derive(Deserialize)]
pub(super) struct FieldEdit {
    resource: String,
    node: usize,
    field: Field,
    expected: String,
    value: String,
}

#[derive(Deserialize)]
#[serde(untagged)]
pub(super) enum Operation {
    Toc(Edit),
    Field(FieldEdit),
}

pub(super) fn patch(path: &Path, operations: Vec<Operation>) -> Result<IndexMap<String, Vec<u8>>> {
    let mut zip = open_checked(path)?;
    let index = index(&mut zip)?;
    let mut contents = Vec::new();
    let mut fields: IndexMap<String, Vec<FieldEdit>> = IndexMap::new();
    for operation in operations {
        match operation {
            Operation::Toc(edit) => contents.push(edit),
            Operation::Field(edit) => {
                fields.entry(edit.resource.clone()).or_default().push(edit);
            }
        }
    }
    let mut members = IndexMap::new();
    if !contents.is_empty() {
        ensure!(
            !fields
                .keys()
                .any(|name| *name == index.opf || index.toc.contains(name)),
            "Use a separate revision for XML edits to the OPF or TOC files"
        );
        let mut documents = IndexMap::new();
        for name in &index.toc {
            documents.insert(name.clone(), Source::read(name, &read(&mut zip, name)?)?);
        }
        if documents.is_empty() && matches!(contents[0], Edit::Replace { .. }) {
            let package = Source::read(&index.opf, &read(&mut zip, &index.opf)?)?;
            let (text, created) = create(&index.opf, &package.parse()?, |name| {
                zip.index_for_name(name).is_some()
            })?;
            members.insert(index.opf.clone(), package.encode(&text));
            documents = created;
        }
        ensure!(
            !documents.is_empty(),
            "No declared EPUB navigation document"
        );
        let mut rows = IndexMap::new();
        for name in documents.keys() {
            let entries = match zip.index_for_name(name) {
                Some(_) => toc_member(name, &read(&mut zip, name)?),
                None => Vec::new(),
            };
            rows.insert(name.clone(), entries);
        }
        let spine: HashSet<_> = index
            .spine
            .iter()
            .map(String::as_str)
            .filter(|name| zip.index_for_name(name).is_some())
            .collect();
        let outline = Outline::new(&rows, contents, &spine)?;
        for (name, source) in &documents {
            let data = outline.write(name, source, &rows[name], toc_member)?;
            members.insert(name.clone(), data);
        }
    }
    for (name, edits) in fields {
        ensure!(
            index.members.contains(&name),
            "Only declared EPUB text resources can be changed"
        );
        let source = Source::read(&name, &read(&mut zip, &name)?)?;
        let data = edit_fields(&name, &source, edits, name == index.opf, |name| {
            zip.index_for_name(name).is_some()
        })?;
        members.insert(name, data);
    }
    Ok(members)
}

fn edit_fields(
    resource: &str,
    source: &Source,
    edits: Vec<FieldEdit>,
    opf: bool,
    exists: impl Fn(&str) -> bool,
) -> Result<Vec<u8>> {
    let tree = source.parse()?;
    let entry = |node: Node<'_, '_>| opf && local(node) == "item";
    let mut declared: HashSet<String> = tree
        .nodes()
        .filter(|(_, node)| entry(*node))
        .filter_map(|(_, node)| attribute(node, None, "href"))
        .map(|href| resolve(resource, href.value()).path)
        .collect();
    let mut changes: BTreeMap<(usize, Field), (Range<usize>, String)> = BTreeMap::new();
    for edit in edits {
        ensure!(edit.node < tree.len(), "Unknown EPUB node");
        let node = tree.node(edit.node);
        let key = (edit.node, edit.field);
        let (range, current) = match changes.get(&key) {
            Some((range, current)) => (Some(range.clone()), Some(current.as_str())),
            None => field(&tree, node, edit.field),
        };
        let range = range
            .filter(|_| current == Some(&edit.expected))
            .context("EPUB edit does not match the expected value")?;
        match edit.field {
            Field::Text | Field::Tail => {
                let owner = if edit.field == Field::Text {
                    Some(node)
                } else {
                    node.parent_element()
                };
                ensure!(
                    owner.is_some_and(|n| !matches!(local(n).as_ref(), "script" | "style")),
                    "Script and style edits are not supported"
                );
            }
            Field::Href | Field::Src => {
                let link = resolve(resource, &edit.value);
                ensure!(
                    !link.external && exists(&link.path),
                    "Replacement links must point inside the EPUB"
                );
                if entry(node) {
                    let file = resolve(resource, &edit.expected).path;
                    ensure!(
                        !exists(&file),
                        "Cannot redirect the manifest entry of {file}: the file would leave the \
                         book. Only an entry whose file is missing can be repaired"
                    );
                    ensure!(
                        !declared.contains(&link.path),
                        "Cannot declare {} in the manifest: another entry already does",
                        link.path
                    );
                    declared.insert(link.path);
                }
            }
        }
        changes.insert(key, (range, edit.value));
    }
    let mut splices = Splices::default();
    for ((_, field), (range, value)) in changes {
        let value = match field {
            Field::Text | Field::Tail => text_value(&value)?,
            Field::Href | Field::Src => attribute_value(&value)?,
        };
        splices.replace(range, value);
    }
    Ok(source.encode(&splices.render(&source.text, 0..source.text.len())))
}

fn field<'a>(
    tree: &Tree<'_>,
    node: Node<'a, '_>,
    field: Field,
) -> (Option<Range<usize>>, Option<&'a str>) {
    let link = |name| {
        let attribute = attribute(node, None, name);
        (
            attribute.map(|a| a.range_value()),
            attribute.map(|a| a.value()),
        )
    };
    match field {
        Field::Text => (tree.text_range(node, false), leading(node)),
        Field::Tail => (tree.text_range(node, true), tail(node)),
        Field::Href => link("href"),
        Field::Src => link("src"),
    }
}

/// Copy the archive with the changed members in place and new ones at the end.
pub(super) fn render(
    source: &Path,
    mut members: HashMap<String, Vec<u8>>,
    destination: &Path,
) -> Result<()> {
    let mut zip = open(source)?;
    let mut created: Vec<_> = members
        .keys()
        .filter(|name| zip.index_for_name(name).is_none())
        .cloned()
        .collect();
    created.sort();
    let mut extra = Vec::new();
    for name in created {
        validate_path(&name)?;
        extra.push((name.clone(), members.remove(&name).unwrap()));
    }
    let extra: Vec<_> = extra
        .iter()
        .map(|(name, data)| (name.as_str(), data.as_slice()))
        .collect();
    rewrite(
        &mut zip,
        destination,
        Some(MIMETYPE),
        |_, name| Ok(members.remove(name)),
        &extra,
    )
}
