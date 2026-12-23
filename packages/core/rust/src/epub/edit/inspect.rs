//! Report the structure, links and text fields of an archive without keeping any tree.

use std::{
    collections::{BTreeSet, HashMap, HashSet},
    io::{Read, Seek, SeekFrom},
    path::Path,
};

use anyhow::{ensure, Result};
use indexmap::{IndexMap, IndexSet};
use roxmltree::Node;
use serde::Serialize;
use serde_json::{json, Value};

use super::source::{
    attr, attribute, child, children, epub_type, full_text, leading, local, tail, Source, Tree,
};
use crate::epub::{
    archive::{open, read, Archive},
    dom::strip,
    extract::{atomic, candidate, heading},
    ingest::{compact, marks, package, toc_entries, Mark, Marks, Package, Toc},
    links::resolve,
    workers::ordered_map,
};

const OBJECT_CHAR: &str = "\u{fffc}";
const XLINK: &str = "http://www.w3.org/1999/xlink";

pub(super) struct Index {
    pub opf: String,
    pub spine: Vec<String>,
    pub toc: Vec<String>,
    /// The package, its navigation and every declared page, whether or not it exists.
    pub members: IndexSet<String>,
}

pub(super) fn open_checked(path: &Path) -> Result<Archive> {
    let zip = open(path)?;
    // The archive reader keeps one of several members with the same name. Count them itself.
    let mut file = std::fs::File::open(path)?;
    file.seek(SeekFrom::Start(zip.central_directory_start()))?;
    let mut directory = Vec::new();
    file.read_to_end(&mut directory)?;
    let (mut count, mut at) = (0, 0);
    while let Some(header) = directory.get(at..at + 46) {
        if !header.starts_with(b"PK\x01\x02") {
            break;
        }
        let size = |n: usize| usize::from(u16::from_le_bytes([header[n], header[n + 1]]));
        at += 46 + size(28) + size(30) + size(32);
        count += 1;
    }
    ensure!(count == zip.len(), "Duplicate EPUB archive members");
    Ok(zip)
}

pub(super) fn index(zip: &mut Archive) -> Result<Index> {
    Ok(Index::new(package(zip)?))
}

impl Index {
    fn new(package: Package) -> Self {
        let mut members = IndexSet::from([package.opf.clone()]);
        members.extend(package.toc_paths.iter().cloned());
        members.extend(package.manifest);
        Self {
            opf: package.opf,
            spine: package.spine.into_iter().map(|spec| spec.href).collect(),
            toc: package.toc_paths,
            members,
        }
    }
}

#[derive(Serialize)]
struct Issue {
    resource: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    node: Option<usize>,
    issue: &'static str,
    #[serde(skip_serializing_if = "Option::is_none")]
    id: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    href: Option<String>,
}

impl Issue {
    fn new(resource: &str, issue: &'static str) -> Self {
        Self {
            resource: resource.to_owned(),
            node: None,
            issue,
            id: None,
            href: None,
        }
    }
}

#[derive(Serialize)]
struct Link {
    resource: String,
    node: usize,
    tag: String,
    field: &'static str,
    raw_href: String,
    resource_href: String,
    fragment: String,
    target_key: String,
    external: bool,
    label: Option<String>,
    r#type: Option<String>,
}

/// One run of text between structural elements, with the XML fields it is made of.
#[derive(Serialize)]
struct Binding {
    id: String,
    resource: String,
    node: usize,
    tag: String,
    anchor: Option<String>,
    role: &'static str,
    #[serde(flatten)]
    run: Run,
}

/// Text as a reader sees it. A piece without a node is protected: no edit may change it.
#[derive(Default, Serialize)]
struct Run {
    pieces: Vec<(Option<usize>, Option<&'static str>, String)>,
    /// What each object character among the protected pieces stands for.
    objects: Vec<Object>,
    /// Whether `〘…〙` in this text is pronunciation printed above the word before it.
    readings: bool,
}

#[derive(Serialize)]
struct Object {
    kind: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    href: Option<String>,
    hint: String,
    note: bool,
}

impl Run {
    fn text(&mut self, node: usize, field: &'static str, text: &str) {
        self.pieces.push((Some(node), Some(field), text.to_owned()));
    }

    fn protected(&mut self, text: &str) {
        self.pieces.push((None, None, text.to_owned()));
    }

    fn object(&mut self, object: Object) {
        self.protected(OBJECT_CHAR);
        self.objects.push(object);
    }
}

#[derive(Serialize)]
struct Report {
    opf: String,
    resources: IndexSet<String>,
    spine: Vec<String>,
    toc_paths: Vec<String>,
    navigation: Vec<Toc>,
    issues: Vec<Issue>,
    #[serde(flatten)]
    content: Option<Content>,
}

#[derive(Default, Serialize)]
struct Content {
    bindings: Vec<Binding>,
    links: Vec<Link>,
    metadata: IndexMap<String, String>,
    anchors: IndexMap<String, BTreeSet<String>>,
}

#[derive(Default)]
struct Member {
    issues: Vec<Issue>,
    anchors: BTreeSet<String>,
    links: Vec<Link>,
    bindings: Vec<Binding>,
    metadata: IndexMap<String, String>,
}

pub(super) fn anchors<'a>(node: Node<'a, '_>) -> impl Iterator<Item = &'a str> {
    let id = attr(node, "id").filter(|s| !s.is_empty());
    let name = (local(node) == "a").then(|| attr(node, "name")).flatten();
    id.into_iter()
        .chain(name.filter(|s| !s.is_empty() && id != Some(s)))
}

pub(super) fn report(path: &Path, content: bool) -> Result<Vec<u8>> {
    let mut zip = open_checked(path)?;
    let package = package(&mut zip)?;
    let marks = if content {
        Some(marks(&mut zip, &package)?)
    } else {
        None
    };
    let index = Index::new(package);
    let mut sources = Vec::new();
    // Spine first, then what only the manifest or the navigation declares.
    let order: IndexSet<&String> = index.spine.iter().chain(&index.members).collect();
    for name in order {
        let data = match zip.index_for_name(name) {
            Some(_) => Some(read(&mut zip, name)?),
            None => None,
        };
        sources.push((name, data));
    }
    let members = ordered_map(sources, |(name, data)| {
        let member = match data.map(|data| member(name, &data, *name == index.opf, marks.as_ref()))
        {
            Some(Ok(member)) => member,
            missing_or_invalid => Member {
                issues: vec![Issue::new(
                    name,
                    if missing_or_invalid.is_some() {
                        "invalid_xml"
                    } else {
                        "missing_resource"
                    },
                )],
                ..Member::default()
            },
        };
        (name, member)
    });
    let mut issues = Vec::new();
    let mut found = Content::default();
    for (name, member) in members {
        issues.extend(member.issues);
        found.links.extend(member.links);
        found.bindings.extend(member.bindings);
        found.metadata.extend(member.metadata);
        found.anchors.insert(name.clone(), member.anchors);
    }
    for link in found.links.iter().filter(|link| !link.external) {
        let exists = zip.index_for_name(&link.resource_href).is_some();
        let lands = link.fragment.is_empty()
            || !index.members.contains(&link.resource_href)
            || found
                .anchors
                .get(&link.resource_href)
                .is_some_and(|anchors| anchors.contains(&link.fragment));
        if !exists || !lands {
            issues.push(Issue {
                node: Some(link.node),
                href: Some(link.raw_href.clone()),
                ..Issue::new(&link.resource, "broken_link")
            });
        }
    }
    let navigation = toc_entries(&mut zip, &index.toc)?;
    Ok(serde_json::to_vec(&Report {
        opf: index.opf,
        resources: index.members,
        spine: index.spine,
        toc_paths: index.toc,
        navigation,
        issues,
        content: marks.is_some().then_some(found),
    })?)
}

fn member(resource: &str, data: &[u8], opf: bool, marks: Option<&Marks>) -> Result<Member> {
    let source = Source::read(resource, data)?;
    let tree = source.parse()?;
    let mut found = Member::default();
    for (node, element) in tree.nodes() {
        for name in anchors(element) {
            if !found.anchors.insert(name.to_owned()) {
                found.issues.push(Issue {
                    id: Some(name.to_owned()),
                    ..Issue::new(resource, "duplicate_id")
                });
            }
        }
        for (field, namespace, name) in [
            ("href", None, "href"),
            ("src", None, "src"),
            ("{http://www.w3.org/1999/xlink}href", Some(XLINK), "href"),
        ] {
            let Some(raw) = attribute(element, namespace, name).map(|a| a.value()) else {
                continue;
            };
            if raw.is_empty() {
                continue;
            }
            let target = resolve(resource, raw);
            let tag = local(element);
            let label = if marks.is_none() {
                None
            } else if tag == "a" {
                Some(strip(&full_text(element)).to_owned())
            } else {
                attr(element, "title").map(str::to_owned)
            };
            found.links.push(Link {
                resource: resource.to_owned(),
                node,
                field,
                raw_href: raw.to_owned(),
                target_key: target.key(),
                resource_href: target.path,
                fragment: target.fragment,
                external: target.external,
                label,
                r#type: attr(element, "type")
                    .filter(|s| !s.is_empty())
                    .or_else(|| epub_type(element))
                    .map(str::to_owned),
                tag: tag.into_owned(),
            });
        }
    }
    if let Some(marks) = marks {
        found.bindings = bindings(resource, &tree, opf, marks);
        if opf {
            for element in children(tree.root(), "metadata").flat_map(|n| n.children()) {
                let name = local(element);
                if matches!(name.as_ref(), "title" | "language") {
                    found
                        .metadata
                        .entry(name.into_owned())
                        .or_insert_with(|| strip(&full_text(element)).to_owned());
                }
            }
        }
    }
    Ok(found)
}

/// Split on structural elements, not inline markup. Never join text across objects.
fn bindings(resource: &str, tree: &Tree<'_>, opf: bool, marks: &Marks) -> Vec<Binding> {
    let mut walk = Walk {
        resource,
        tree,
        marks: marks.get(resource),
        found: Vec::new(),
    };
    let root = tree.root();
    if opf {
        for element in children(root, "metadata").flat_map(|n| n.children()) {
            if matches!(
                local(element).as_ref(),
                "title"
                    | "creator"
                    | "contributor"
                    | "description"
                    | "subject"
                    | "publisher"
                    | "rights"
            ) {
                walk.element(element, "metadata");
            }
        }
    } else if local(root) == "ncx" {
        for (_, element) in tree.nodes().filter(|(_, n)| local(*n) == "text") {
            if let Some(parent) = element.parent_element() {
                let title = local(parent) == "doctitle";
                walk.element(element, if title { "metadata" } else { "navigation" });
            }
        }
    } else {
        for title in children(root, "head").flat_map(|head| children(head, "title")) {
            walk.element(title, "page-title");
        }
        for body in children(root, "body") {
            walk.element(body, "body");
        }
    }
    walk.found
}

struct Walk<'a, 'i> {
    resource: &'a str,
    tree: &'a Tree<'i>,
    marks: Option<&'a HashMap<(String, String), Mark>>,
    found: Vec<Binding>,
}

impl<'i> Walk<'_, 'i> {
    // The parser bounds the depth of the tree, and with it this recursion.
    fn element(&mut self, element: Node<'_, 'i>, role: &'static str) {
        let mut run = Run::default();
        self.inline(element, element, role, &mut run);
        self.flush(element, role, &mut run);
    }

    fn bind(&mut self, element: Node<'_, 'i>, role: &'static str, key: &str, run: Run) {
        self.found.push(Binding {
            id: format!("{}:{key}", self.resource),
            resource: self.resource.to_owned(),
            node: self.tree.index(element),
            tag: local(element).into_owned(),
            anchor: attr(element, "id").map(str::to_owned),
            role,
            run,
        });
    }

    fn flush(&mut self, element: Node<'_, 'i>, role: &'static str, run: &mut Run) {
        let run = std::mem::take(run);
        let first = run.pieces.iter().find_map(|(node, field, text)| {
            let (node, field) = ((*node)?, (*field)?);
            (!strip(text).is_empty()).then(|| format!("{node}:{field}"))
        });
        if let Some(key) = first {
            self.bind(element, role, &key, run);
        }
    }

    fn inline(
        &mut self,
        owner: Node<'_, 'i>,
        parent: Node<'_, 'i>,
        role: &'static str,
        run: &mut Run,
    ) {
        let index = self.tree.index(parent);
        if let Some(text) = leading(parent) {
            run.text(index, "text", text);
        }
        for (order, child) in parent.children().filter(|n| !n.is_text()).enumerate() {
            if !child.is_element() {
                // Comments and unresolved entities have no stable element index.
                self.flush(owner, role, run);
                if let Some(text) = tail(child).filter(|text| !strip(text).is_empty()) {
                    let mut fixed = Run::default();
                    fixed.protected(text);
                    self.bind(owner, role, &format!("{index}:comment:{order}"), fixed);
                }
                continue;
            }
            let name = local(child);
            if name == "br" {
                run.protected("\n");
            } else if atomic(&name)
                || matches!(name.as_ref(), "script" | "style" | "template" | "noscript")
                || attr(child, "hidden").is_some()
                || attr(child, "aria-hidden") == Some("true")
            {
                run.object(Object {
                    kind: name.into_owned(),
                    href: None,
                    hint: self.tree.markup(child),
                    note: false,
                });
            } else if container(&name) {
                self.flush(owner, role, run);
                self.element(child, inherited(child, &name, role));
            } else if let Some((href, mark)) = self.mark(child) {
                run.object(Object {
                    kind: mark.relation.clone(),
                    href: Some(href.to_owned()),
                    hint: mark.note.clone(),
                    note: true,
                });
            } else if name == "ruby" {
                self.ruby(owner, child, role, run);
            } else if !matches!(name.as_ref(), "rt" | "rp") {
                self.inline(owner, child, role, run);
            }
            if let Some(text) = tail(child) {
                run.text(self.tree.index(child), "tail", text);
            }
        }
    }

    /// Show a word before its whole reading, the way translation reads it.
    fn ruby(&mut self, owner: Node<'_, 'i>, ruby: Node<'_, 'i>, role: &'static str, run: &mut Run) {
        let start = run.pieces.len();
        self.inline(owner, ruby, role, run);
        let reading: String = ruby
            .descendants()
            .filter(|n| n.is_element() && local(*n) == "rt")
            .map(full_text)
            .collect();
        let reading = reading.split_whitespace().collect::<Vec<_>>().join(" ");
        let based = run
            .pieces
            .get(start..)
            .is_some_and(|word| word.iter().any(|(_, _, text)| !strip(text).is_empty()));
        if based && !reading.is_empty() {
            run.protected(&format!("〘{reading}〙"));
            run.readings = true;
        }
    }

    /// An element that prints nothing but a note mark.
    fn mark<'n>(&self, element: Node<'n, 'i>) -> Option<(&'n str, &Mark)> {
        let marks = self.marks?;
        let mut links = element
            .descendants()
            .filter(|n| n.is_element() && local(*n) == "a")
            .filter_map(|n| attr(n, "href"));
        let href = links.next().filter(|_| links.next().is_none())?;
        let mark = marks.get(&(href.to_owned(), compact(&full_text(element))))?;
        Some((href, mark))
    }
}

fn container(name: &str) -> bool {
    candidate(name)
        || matches!(
            name,
            "section"
                | "article"
                | "nav"
                | "main"
                | "aside"
                | "header"
                | "footer"
                | "body"
                | "pre"
                | "figure"
                | "address"
                | "caption"
                | "table"
                | "tr"
                | "ol"
                | "ul"
                | "dl"
        )
}

fn inherited(element: Node<'_, '_>, name: &str, role: &'static str) -> &'static str {
    let has = |value: Option<&str>, names: &[&str]| {
        value.is_some_and(|v| v.split_whitespace().any(|word| names.contains(&word)))
    };
    if has(epub_type(element), &["footnote", "endnote", "rearnote"])
        || has(attr(element, "role"), &["doc-footnote", "doc-endnote"])
    {
        "note"
    } else if name == "nav" {
        "navigation"
    } else if matches!(role, "navigation" | "note") {
        role
    } else if heading(name) {
        "title"
    } else {
        "body"
    }
}

/// List the elements of one member that hold text, an anchor or a link.
pub(super) fn nodes(path: &Path, resource: &str) -> Result<Vec<u8>> {
    let mut zip = open_checked(path)?;
    ensure!(
        index(&mut zip)?.members.contains(resource),
        "Unknown EPUB text resource"
    );
    let source = Source::read(resource, &read(&mut zip, resource)?)?;
    let tree = source.parse()?;
    let filled = |text: Option<&str>| text.is_some_and(|text| !strip(text).is_empty());
    let mut rows: Vec<Value> = Vec::new();
    for (index, element) in tree.nodes() {
        let value = |name| attr(element, name).filter(|s| !s.is_empty());
        if !filled(leading(element))
            && !filled(tail(element))
            && anchors(element).next().is_none()
            && value("href").is_none()
            && value("src").is_none()
        {
            continue;
        }
        rows.push(json!({
            "node": index,
            "tag": element.tag_name().name(),
            "text": leading(element),
            "tail": tail(element),
            "parent": element.parent_element().map(|parent| tree.index(parent)),
            "children": element
                .children()
                .filter(|n| n.is_element())
                .map(|n| tree.index(n))
                .collect::<Vec<_>>(),
            "attributes": element
                .attributes()
                .map(|a| (attribute_name(&a), a.value()))
                .collect::<IndexMap<_, _>>(),
            "id": attr(element, "id"),
            "href": attr(element, "href"),
            "src": attr(element, "src"),
        }));
    }
    Ok(serde_json::to_vec(&json!({
        "resource": resource,
        "total": rows.len(),
        "nodes": rows,
    }))?)
}

pub(super) fn attribute_name(attribute: &roxmltree::Attribute<'_, '_>) -> String {
    match attribute.namespace() {
        Some(uri) => format!("{{{uri}}}{}", attribute.name()),
        None => attribute.name().to_owned(),
    }
}

/// Every anchor of a member, once for each element that holds it.
pub(super) fn all_anchors(tree: &Tree<'_>) -> Vec<String> {
    tree.nodes()
        .flat_map(|(_, element)| anchors(element).map(str::to_owned).collect::<Vec<_>>())
        .collect()
}

pub(super) fn identifiers(tree: &Tree<'_>) -> HashSet<String> {
    tree.nodes()
        .filter_map(|(_, element)| attr(element, "id").map(str::to_owned))
        .collect()
}

pub(super) fn first_text<'a>(root: Node<'a, '_>, name: &'static str) -> Option<&'a str> {
    children(root, "metadata")
        .find_map(|metadata| child(metadata, name))
        .and_then(leading)
}
