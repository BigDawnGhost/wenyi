//! Edit one logical outline and project it into each declared navigation document.

use std::{
    collections::{HashMap, HashSet},
    ops::Range,
};

use anyhow::{anyhow, bail, ensure, Context, Result};
use indexmap::IndexMap;
use percent_encoding::utf8_percent_encode;
use roxmltree::Node;
use serde::Deserialize;

use super::{
    inspect::{first_text, identifiers},
    source::{
        attr, attribute, attribute_value, child, children, epub_type, leading, text_value, Source,
        Splices, Tree, OPS,
    },
};
use crate::epub::{dom::strip, generate::URI, ingest::Toc, links::resolve};

const MAX_LEVEL: usize = 100;
const ROOT: usize = 0;

#[derive(Deserialize)]
pub(super) struct Entry {
    title: String,
    resource_href: String,
    #[serde(default)]
    fragment: Option<String>,
    #[serde(default)]
    children: Vec<Entry>,
}

#[derive(Deserialize)]
#[serde(tag = "op")]
pub(super) enum Edit {
    #[serde(rename = "toc.replace")]
    Replace { entries: Vec<Entry> },
    #[serde(rename = "toc.insert")]
    Insert {
        parent_id: Option<String>,
        index: Option<usize>,
        entry: Entry,
    },
    #[serde(rename = "toc.update")]
    Update {
        entry_id: String,
        title: Option<String>,
        resource_href: Option<String>,
        fragment: Option<String>,
    },
    #[serde(rename = "toc.move")]
    Move {
        entry_id: String,
        parent_id: Option<String>,
        index: Option<usize>,
    },
    #[serde(rename = "toc.remove")]
    Remove {
        entry_id: String,
        #[serde(default)]
        subtree: bool,
    },
}

/// An existing item keeps its original preorder index even when it moves.
#[derive(Default)]
struct Item {
    parent: Option<usize>,
    children: Vec<usize>,
    original: Option<usize>,
    title: Option<String>,
    destination: Option<(String, String)>,
}

/// What one entry must look like to a reader, whichever document it is read from.
type Shape = (Option<usize>, String, String, Option<String>);

fn shape(row: &Toc) -> Shape {
    (
        row.parent_index,
        row.resource_href.clone(),
        row.fragment.clone(),
        row.external.then(|| row.raw_href.clone()),
    )
}

pub(super) struct Outline {
    items: Vec<Item>,
    replaces: bool,
}

impl Outline {
    pub fn new(
        documents: &IndexMap<String, Vec<Toc>>,
        edits: Vec<Edit>,
        spine: &HashSet<&str>,
    ) -> Result<Self> {
        let mut outline = Self {
            items: vec![Item::default()],
            replaces: matches!(edits.first(), Some(Edit::Replace { .. })),
        };
        let mut ids = HashMap::new();
        if !outline.replaces {
            let mut shapes = documents.values().map(|rows| rows.iter().map(shape));
            if let Some(first) = shapes.next() {
                let first: Vec<_> = first.collect();
                ensure!(
                    shapes.all(|other| other.eq(first.iter().cloned())),
                    "Navigation trees disagree; provide an explicit toc.replace"
                );
            }
            for row in documents.values().next().into_iter().flatten() {
                outline.items.push(Item {
                    original: Some(row.node_index),
                    ..Item::default()
                });
                let parent = row.parent_index.map_or(ROOT, |index| index + 1);
                outline.insert(parent, outline.items.len() - 1, None)?;
            }
            for rows in documents.values() {
                ids.extend(
                    rows.iter()
                        .zip(1..)
                        .map(|(row, item)| (row.entry_id.clone(), item)),
                );
            }
        }
        for edit in edits {
            outline.apply(edit, &ids, spine)?;
        }
        ensure!(
            !outline.items[ROOT].children.is_empty(),
            "The TOC must retain at least one entry"
        );
        Ok(outline)
    }

    fn apply(
        &mut self,
        edit: Edit,
        ids: &HashMap<String, usize>,
        spine: &HashSet<&str>,
    ) -> Result<()> {
        match edit {
            Edit::Replace { entries } => {
                for entry in entries {
                    let item = self.create(entry, spine)?;
                    self.insert(ROOT, item, None)?;
                }
            }
            Edit::Insert {
                parent_id,
                index,
                entry,
            } => {
                let parent = self.parent(parent_id.as_deref(), ids)?;
                let item = self.create(entry, spine)?;
                self.insert(parent, item, index)?;
            }
            Edit::Update {
                entry_id,
                title,
                resource_href,
                fragment,
            } => {
                let item = self.lookup(&entry_id, ids)?;
                self.update(item, title, resource_href, fragment, spine)?;
            }
            Edit::Move {
                entry_id,
                parent_id,
                index,
            } => {
                let item = self.lookup(&entry_id, ids)?;
                let parent = self.parent(parent_id.as_deref(), ids)?;
                ensure!(
                    !self.ancestors(parent).any(|ancestor| ancestor == item),
                    "Cannot move a TOC entry under itself or its descendants"
                );
                self.detach(item);
                self.insert(parent, item, index)?;
            }
            Edit::Remove { entry_id, subtree } => {
                let item = self.lookup(&entry_id, ids)?;
                ensure!(
                    subtree || self.items[item].children.is_empty(),
                    "Removing a non-leaf requires subtree: true"
                );
                self.detach(item);
            }
        }
        Ok(())
    }

    /// The item itself, then its parents.
    fn ancestors(&self, item: usize) -> impl Iterator<Item = usize> + '_ {
        std::iter::successors(Some(item), |&item| self.items[item].parent)
    }

    fn lookup(&self, id: &str, ids: &HashMap<String, usize>) -> Result<usize> {
        ids.get(id)
            .copied()
            .filter(|&item| self.ancestors(item).last() == Some(ROOT))
            .ok_or_else(|| anyhow!("Unknown or removed TOC entry: {id}"))
    }

    fn parent(&self, id: Option<&str>, ids: &HashMap<String, usize>) -> Result<usize> {
        match id {
            Some(id) if !id.is_empty() => self.lookup(id, ids),
            _ => Ok(ROOT),
        }
    }

    fn create(&mut self, entry: Entry, spine: &HashSet<&str>) -> Result<usize> {
        let item = self.items.len();
        self.items.push(Item::default());
        self.update(
            item,
            Some(entry.title),
            Some(entry.resource_href),
            entry.fragment,
            spine,
        )?;
        for child in entry.children {
            let child = self.create(child, spine)?;
            self.insert(item, child, None)?;
        }
        Ok(item)
    }

    fn update(
        &mut self,
        item: usize,
        title: Option<String>,
        resource: Option<String>,
        fragment: Option<String>,
        spine: &HashSet<&str>,
    ) -> Result<()> {
        let item = &mut self.items[item];
        if title.is_some() {
            item.title = title;
        }
        if let Some(resource) = resource {
            ensure!(
                spine.contains(resource.as_str())
                    && !resource.contains(['\\', ':'])
                    && !resource
                        .split('/')
                        .any(|part| matches!(part, "" | "." | "..")),
                "TOC destination must be a spine resource: {resource}"
            );
            item.destination = Some((resource, fragment.unwrap_or_default()));
        }
        Ok(())
    }

    fn insert(&mut self, parent: usize, item: usize, index: Option<usize>) -> Result<()> {
        let siblings = &mut self.items[parent].children;
        let index = index.unwrap_or(siblings.len());
        ensure!(
            index <= siblings.len(),
            "TOC index exceeds the number of siblings"
        );
        siblings.insert(index, item);
        self.items[item].parent = Some(parent);
        Ok(())
    }

    fn detach(&mut self, item: usize) {
        if let Some(parent) = self.items[item].parent.take() {
            self.items[parent].children.retain(|&child| child != item);
        }
    }

    /// Write the outline into one document, then read the result back as a book reader would.
    pub fn write(
        &self,
        path: &str,
        source: &Source,
        rows: &[Toc],
        read: impl FnOnce(&str, &[u8]) -> Vec<Toc>,
    ) -> Result<Vec<u8>> {
        let prepared = if self.replaces {
            Some(source.derived(ensure_list(&source.parse()?)?))
        } else {
            None
        };
        let source = prepared.as_ref().unwrap_or(source);
        let tree = source.parse()?;
        let data = source.encode(&Writer::new(self, path, &tree, rows)?.document()?);
        let mut expected = Vec::new();
        self.shapes(ROOT, None, rows, &mut expected);
        ensure!(
            read(path, &data).iter().map(shape).eq(expected),
            "Wenyi could not reparse the edited navigation tree of {path}"
        );
        Ok(data)
    }

    fn shapes(&self, item: usize, parent: Option<usize>, rows: &[Toc], out: &mut Vec<Shape>) {
        for &child in &self.items[item].children {
            let item = &self.items[child];
            let (_, resource, fragment, external) = match &item.destination {
                Some((resource, fragment)) => (None, resource.clone(), fragment.clone(), None),
                None => shape(&rows[item.original.unwrap()]),
            };
            let index = out.len();
            out.push((parent, resource, fragment, external));
            self.shapes(child, Some(index), rows, out);
        }
    }
}

fn is_ncx(tree: &Tree<'_>) -> bool {
    tree.root().tag_name().name() == "ncx"
}

fn words(value: Option<&str>) -> impl Iterator<Item = &str> {
    value.unwrap_or_default().split_whitespace()
}

/// Select the contents list, never landmarks, page lists or lists in the text.
fn contents<'a, 'i>(tree: &'a Tree<'i>) -> Vec<Node<'a, 'i>> {
    let navs: Vec<_> = tree
        .nodes()
        .map(|(_, node)| node)
        .filter(|n| n.tag_name().name() == "nav" && n.parent_element().is_some())
        .collect();
    let kind = |n: Node<'a, 'i>| {
        epub_type(n)
            .filter(|s| !s.is_empty())
            .or_else(|| attr(n, "type"))
    };
    let role = |n: Node<'a, 'i>| attr(n, "role");
    let scopes: Vec<_> = navs
        .iter()
        .copied()
        .filter(|&n| {
            words(kind(n)).any(|word| word == "toc") || words(role(n)).any(|word| word == "doc-toc")
        })
        .collect();
    match navs[..] {
        [only]
            if scopes.is_empty()
                && kind(only).is_none_or(str::is_empty)
                && role(only).is_none_or(str::is_empty) =>
        {
            navs
        }
        _ => scopes,
    }
}

/// Give a document that is replaced completely one list to write to.
fn ensure_list(tree: &Tree<'_>) -> Result<String> {
    let mut edits = Splices::default();
    if is_ncx(tree) {
        let root = tree.root();
        if child(root, "navMap").is_none() {
            let prefix = tree.prefix(root);
            edits.append(tree, root, &format!("<{prefix}navMap></{prefix}navMap>"));
        }
    } else {
        match contents(tree)[..] {
            [] => {
                if let Some(body) = child(tree.root(), "body") {
                    let p = tree.prefix(body);
                    let list = format!(
                        "<{p}nav xmlns:epub=\"{OPS}\" epub:type=\"toc\"><{p}ol></{p}ol></{p}nav>"
                    );
                    match body.children().find(|n| !n.is_text()) {
                        Some(first) => edits.insert(first.range().start, list),
                        None => edits.append(tree, body, &list),
                    }
                }
            }
            [nav] => {
                if !words(epub_type(nav)).any(|word| word == "toc") {
                    if let Some(kind) = attribute(nav, Some(OPS), "type") {
                        edits.replace(kind.range_value(), "toc");
                    } else if let Some(prefix) = prefix_for(nav, OPS) {
                        edits.add_attribute(tree, nav, &format!("{prefix}:type=\"toc\""));
                    } else {
                        let free = ["epub", "epub-ops", "wenyi-epub"]
                            .into_iter()
                            .find(|prefix| nav.lookup_namespace_uri(Some(prefix)).is_none())
                            .context("No free prefix for epub:type")?;
                        edits.add_attribute(
                            tree,
                            nav,
                            &format!("xmlns:{free}=\"{OPS}\" {free}:type=\"toc\""),
                        );
                    }
                }
                if !nav.descendants().any(|n| n.tag_name().name() == "ol") {
                    let prefix = tree.prefix(nav);
                    edits.append(tree, nav, &format!("<{prefix}ol></{prefix}ol>"));
                }
            }
            _ => {}
        }
    }
    Ok(edits.render(tree.text, 0..tree.text.len()))
}

fn prefix_for<'a>(node: Node<'a, '_>, uri: &str) -> Option<&'a str> {
    node.namespaces()
        .find(|ns| {
            ns.uri() == uri
                && ns
                    .name()
                    .is_some_and(|name| node.lookup_namespace_uri(Some(name)) == Some(uri))
        })
        .and_then(|ns| ns.name())
}

struct Writer<'a, 'i> {
    outline: &'a Outline,
    path: &'a str,
    tree: &'a Tree<'i>,
    ncx: bool,
    list: Node<'a, 'i>,
    originals: Vec<Node<'a, 'i>>,
    ids: HashSet<String>,
    ordinal: usize,
    depth: usize,
}

impl<'a, 'i> Writer<'a, 'i> {
    fn new(outline: &'a Outline, path: &'a str, tree: &'a Tree<'i>, rows: &[Toc]) -> Result<Self> {
        let ncx = is_ncx(tree);
        let lists: Vec<_> = if ncx {
            children(tree.root(), "navMap").collect()
        } else {
            let scopes = contents(tree);
            let [scope] = scopes[..] else {
                bail!("Cannot identify a unique NAV table of contents");
            };
            children(scope, "ol").collect()
        };
        let [list] = lists[..] else {
            bail!(if ncx {
                "Expected one NCX navMap"
            } else {
                "Expected one direct NAV contents list"
            });
        };
        let mut writer = Self {
            outline,
            path,
            tree,
            ncx,
            list,
            originals: Vec::new(),
            ids: identifiers(tree),
            ordinal: 0,
            depth: 0,
        };
        if !outline.replaces {
            writer.bind(list, rows)?;
            ensure!(
                writer.originals.len() == rows.len(),
                "TOC markup does not match the inspected entries; use toc.replace"
            );
        }
        Ok(writer)
    }

    fn item(&self) -> &'static str {
        if self.ncx {
            "navPoint"
        } else {
            "li"
        }
    }

    /// Match the items of the markup to the entries the edit was planned against.
    fn bind(&mut self, list: Node<'a, 'i>, rows: &[Toc]) -> Result<()> {
        for item in children(list, self.item()) {
            let row = rows
                .get(self.originals.len())
                .context("TOC markup does not match the inspected entries; use toc.replace")?;
            let href = if self.ncx {
                child(item, "content").and_then(|n| attr(n, "src"))
            } else {
                child(item, "a").and_then(|n| attr(n, "href"))
            };
            ensure!(
                href.unwrap_or_default() == row.raw_href
                    && attr(item, "id").unwrap_or_default() == row.node_id,
                "TOC binding differs from inspection; use toc.replace"
            );
            self.originals.push(item);
            if self.ncx {
                self.bind(item, rows)?;
            } else {
                let lists: Vec<_> = children(item, "ol").collect();
                ensure!(lists.len() <= 1, "Ambiguous nested NAV lists");
                for list in lists {
                    self.bind(list, rows)?;
                }
            }
        }
        Ok(())
    }

    fn document(mut self) -> Result<String> {
        let mut edits = Splices::default();
        self.refill(self.list, ROOT, 1, &mut edits)?;
        if self.ncx {
            let head = children(self.tree.root(), "head").flat_map(|head| children(head, "meta"));
            for meta in head.filter(|n| attr(*n, "name") == Some("dtb:depth")) {
                edits.set(self.tree, meta, "content", &self.depth.to_string())?;
            }
        }
        Ok(edits.render(self.tree.text, 0..self.tree.text.len()))
    }

    /// Take the items out of a list and write those of the outline after what remains.
    fn refill(
        &mut self,
        list: Node<'a, 'i>,
        parent: usize,
        level: usize,
        edits: &mut Splices,
    ) -> Result<()> {
        for item in children(list, self.item()) {
            edits.replace(self.with_tail(item), "");
        }
        let content = self.items(parent, level)?;
        if !content.is_empty() {
            edits.append(self.tree, list, &content);
        }
        Ok(())
    }

    /// Whitespace after an item moves and disappears with it.
    fn with_tail(&self, node: Node<'a, 'i>) -> Range<usize> {
        let end = self.tree.text_range(node, true).map(|range| range.end);
        node.range().start..end.unwrap_or(node.range().end)
    }

    fn items(&mut self, parent: usize, level: usize) -> Result<String> {
        let mut out = String::new();
        for &index in &self.outline.items[parent].children {
            ensure!(level <= MAX_LEVEL, "TOC nesting exceeds 100 levels");
            self.ordinal += 1;
            self.depth = self.depth.max(level);
            out += &match self.outline.items[index].original {
                Some(original) => self.original(index, self.originals[original], level)?,
                None => self.created(index, level)?,
            };
        }
        Ok(out)
    }

    fn free_id(&mut self) -> String {
        let mut name = format!("wenyi-nav-{}", self.ordinal);
        while !self.ids.insert(name.clone()) {
            name += "-new";
        }
        name
    }

    fn created(&mut self, index: usize, level: usize) -> Result<String> {
        let item = &self.outline.items[index];
        let title = text_value(item.title.as_deref().unwrap_or_default())?;
        let href = self.href(index)?.context("Missing TOC destination")?;
        let p = self.tree.prefix(self.list);
        if self.ncx {
            let (id, order) = (self.free_id(), self.ordinal);
            let children = self.items(index, level + 1)?;
            return Ok(format!(
                "<{p}navPoint id=\"{id}\" playOrder=\"{order}\"><{p}navLabel><{p}text>{title}\
                 </{p}text></{p}navLabel><{p}content src=\"{href}\"/>{children}</{p}navPoint>"
            ));
        }
        let mut children = self.items(index, level + 1)?;
        if !children.is_empty() {
            children = format!("<{p}ol>{children}</{p}ol>");
        }
        Ok(format!(
            "<{p}li><{p}a href=\"{href}\">{title}</{p}a>{children}</{p}li>"
        ))
    }

    fn original(&mut self, index: usize, item: Node<'a, 'i>, level: usize) -> Result<String> {
        let mut edits = Splices::default();
        let (label, link) = if self.ncx {
            if attr(item, "id").is_none_or(str::is_empty) {
                let id = self.free_id();
                edits.set(self.tree, item, "id", &id)?;
            }
            edits.set(self.tree, item, "playOrder", &self.ordinal.to_string())?;
            let label = children(item, "navLabel").find_map(|label| child(label, "text"));
            (label, child(item, "content"))
        } else {
            let label = child(item, "a").or_else(|| child(item, "span"));
            (label, label)
        };
        let (label, link) = label
            .zip(link)
            .context("Incomplete TOC entry; provide an explicit toc.replace")?;
        if let Some(title) = &self.outline.items[index].title {
            let text = text_value(title)?;
            edits.fill(self.tree, innermost(label)?, &text);
        }
        if let Some(href) = self.href(index)? {
            if self.ncx {
                edits.set_raw(self.tree, link, "src", href);
            } else {
                self.rename(link, "a", &mut edits);
                edits.set_raw(self.tree, link, "href", href);
            }
        }
        if self.ncx {
            self.refill(item, index, level + 1, &mut edits)?;
        } else if let Some(nested) = child(item, "ol") {
            if self.outline.items[index].children.is_empty() {
                edits.replace(self.with_tail(nested), "");
            } else {
                self.refill(nested, index, level + 1, &mut edits)?;
            }
        } else {
            let children = self.items(index, level + 1)?;
            if !children.is_empty() {
                let p = self.tree.prefix(item);
                edits.append(self.tree, item, &format!("<{p}ol>{children}</{p}ol>"));
            }
        }
        Ok(edits.render(self.tree.text, self.with_tail(item)))
    }

    fn rename(&self, node: Node<'a, 'i>, name: &str, edits: &mut Splices) {
        let old = self.tree.tag(node);
        let new = format!("{}{name}", self.tree.prefix(node));
        if old == new {
            return;
        }
        let start = node.range().start + 1;
        edits.replace(start..start + old.len(), new.as_str());
        if let (_, Some(end)) = self.tree.content(node) {
            edits.replace(end + 2..end + 2 + old.len(), new);
        }
    }

    /// The new destination of an entry, relative to this document and ready for an attribute.
    fn href(&self, index: usize) -> Result<Option<String>> {
        let Some((resource, fragment)) = &self.outline.items[index].destination else {
            return Ok(None);
        };
        let mut href = utf8_percent_encode(&relative(self.path, resource), URI).to_string();
        if !fragment.is_empty() {
            let fragment = utf8_percent_encode(fragment, URI).to_string();
            href = format!("{href}#{}", fragment.replace('/', "%2F"));
        }
        attribute_value(&href).map(Some)
    }
}

/// Keep a simple inline wrapper. Never silently flatten a rich label.
fn innermost<'a, 'i>(mut label: Node<'a, 'i>) -> Result<Node<'a, 'i>> {
    loop {
        let mut inner = label.children().filter(|n| !n.is_text());
        let Some(first) = inner.next() else {
            return Ok(label);
        };
        let text = label.children().filter(|n| n.is_text());
        ensure!(
            inner.next().is_none()
                && text
                    .filter_map(|n| n.text())
                    .all(|text| strip(text).is_empty()),
            "Cannot safely update a mixed-content TOC label"
        );
        ensure!(
            matches!(
                first.tag_name().name(),
                "span" | "em" | "strong" | "b" | "i"
            ),
            "Cannot safely update this TOC label"
        );
        label = first;
    }
}

fn relative(from: &str, to: &str) -> String {
    let base: Vec<_> = from.split('/').collect();
    let base = &base[..base.len() - 1];
    let target: Vec<_> = to.split('/').collect();
    let shared = base
        .iter()
        .zip(&target[..target.len() - 1])
        .take_while(|(a, b)| a == b)
        .count();
    let mut parts = vec![".."; base.len() - shared];
    parts.extend(&target[shared..]);
    parts.join("/")
}

/// Supply missing navigation only for an explicit replacement in a book with none.
///
/// Return the package with the new declarations, then the empty documents by path.
pub(super) fn create(
    opf: &str,
    package: &Tree<'_>,
    exists: impl Fn(&str) -> bool,
) -> Result<(String, IndexMap<String, Source>)> {
    let root = package.root();
    let version = attr(root, "version").unwrap_or_default();
    let version = version.split('.').next().unwrap_or_default();
    let (manifest, spine) = child(root, "manifest")
        .zip(child(root, "spine"))
        .filter(|_| matches!(version, "2" | "3"))
        .context("Creating navigation requires an EPUB 2 or 3 package, manifest and spine")?;
    let unique = attr(root, "unique-identifier");
    let uid = children(root, "metadata")
        .flat_map(|n| children(n, "identifier"))
        .find(|n| attr(*n, "id") == unique)
        .and_then(leading);
    let (uid, title) = uid
        .zip(first_text(root, "title"))
        .context("Creating navigation requires a book title and unique identifier")?;
    let (uid, title) = (attribute_value(uid)?, text_value(title)?);
    let ids = identifiers(package);
    let declared: HashSet<_> = children(manifest, "item")
        .map(|item| resolve(opf, attr(item, "href").unwrap_or_default()).path)
        .collect();
    let directory = opf.rsplit_once('/').map_or("", |(directory, _)| directory);
    let place = |name: &str| {
        if directory.is_empty() {
            name.to_owned()
        } else {
            format!("{directory}/{name}")
        }
    };
    let mut documents = IndexMap::new();
    let mut edits = Splices::default();
    let mut items = String::new();
    let mut register = |kind: &str, extension: &str, media: &str, properties: &str| {
        let mut id = format!("wenyi-{kind}");
        while ids.contains(&id)
            || exists(&place(&format!("{id}{extension}")))
            || declared.contains(&place(&format!("{id}{extension}")))
        {
            id += "-new";
        }
        items += &format!(
            "<{}item id=\"{id}\" href=\"{id}{extension}\" media-type=\"{media}\"{properties}/>",
            package.prefix(manifest)
        );
        (place(&format!("{id}{extension}")), id)
    };
    if version == "3" {
        let (path, _) = register(
            "nav",
            ".xhtml",
            "application/xhtml+xml",
            " properties=\"nav\"",
        );
        let page = format!(
            "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n\
             <html xmlns=\"http://www.w3.org/1999/xhtml\" xmlns:epub=\"{OPS}\">\
             <head><title>{title}</title></head>\
             <body><nav epub:type=\"toc\"><ol></ol></nav></body></html>"
        );
        documents.insert(path.clone(), Source::new(&path, page));
    }
    let (path, id) = register("ncx", ".ncx", "application/x-dtbncx+xml", "");
    let page = format!(
        "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n\
         <ncx xmlns=\"http://www.daisy.org/z3986/2005/ncx/\" version=\"2005-1\"><head>\
         <meta name=\"dtb:uid\" content=\"{uid}\"/><meta name=\"dtb:depth\" content=\"1\"/>\
         <meta name=\"dtb:totalPageCount\" content=\"0\"/>\
         <meta name=\"dtb:maxPageNumber\" content=\"0\"/></head>\
         <docTitle><text>{title}</text></docTitle><navMap></navMap></ncx>"
    );
    documents.insert(path.clone(), Source::new(&path, page));
    edits.append(package, manifest, &items);
    edits.set(package, spine, "toc", &id)?;
    Ok((edits.render(package.text, 0..package.text.len()), documents))
}
