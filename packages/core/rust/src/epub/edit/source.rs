//! Strict XML views over the source text. An edit replaces ranges, so every other byte stays.

use std::{borrow::Cow, collections::HashSet, ops::Range, sync::LazyLock};

use anyhow::{anyhow, ensure, Context, Result};
use encoding_rs::{Encoding, UTF_8};
use regex::Regex;
use roxmltree::{Document, Node, NodeType};

use crate::epub::{
    dom::{escape, utf16_signature},
    ingest::xml,
    tokenizer::xml_encoding,
};

pub(super) const OPS: &str = "http://www.idpf.org/2007/ops";
const MAX_DEPTH: usize = 256;

// XHTML often names entities of an external DTD, such as &nbsp;, that no reader loads. Parse
// them as opaque nodes and restore the reference afterwards.
const ENTITY: &str = "<?wenyi-entity ";
const AMPERSAND: &str = "&#0000038;";

static DECLARED: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"<!ENTITY[ \t\r\n]+([^ \t\r\n%]+)[ \t\r\n]").unwrap());
static NAME: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"^[\p{L}_:][\p{L}\p{N}_:.\-]*$").unwrap());

/// One decoded XML member that remembers how to write itself back.
pub(super) struct Source {
    name: String,
    pub text: String,
    bom: bool,
    recoded: bool,
}

impl Source {
    pub fn read(name: &str, data: &[u8]) -> Result<Self> {
        Self::decode(name, data).with_context(|| invalid(name))
    }

    fn decode(name: &str, data: &[u8]) -> Result<Self> {
        let (encoding, body) = match Encoding::for_bom(data) {
            Some((encoding, size)) => (encoding, &data[size..]),
            None => {
                let encoding = if let Some(encoding) = utf16_signature(data) {
                    encoding
                } else if let Some(label) = xml_encoding(data) {
                    let label = &data[label];
                    Encoding::for_label(label).ok_or_else(|| {
                        anyhow!("unsupported encoding {}", String::from_utf8_lossy(label))
                    })?
                } else {
                    UTF_8
                };
                (encoding, data)
            }
        };
        // Readable without a signature, the declaration cannot really be in UTF-16.
        let mislabeled =
            encoding != UTF_8 && encoding.output_encoding() == UTF_8 && body.starts_with(b"<?");
        let encoding = if mislabeled { UTF_8 } else { encoding };
        let text = encoding
            .decode_without_bom_handling_and_without_replacement(body)
            .ok_or_else(|| anyhow!("bytes do not match the {} encoding", encoding.name()))?;
        Ok(Self {
            name: name.to_owned(),
            text: mask_entities(&text)?.into_owned(),
            bom: encoding == UTF_8 && body.len() < data.len(),
            recoded: encoding != UTF_8 || mislabeled,
        })
    }

    pub fn new(name: &str, text: String) -> Self {
        Self {
            name: name.to_owned(),
            text,
            bom: false,
            recoded: false,
        }
    }

    /// The same member with other text, for an edit made in two steps.
    pub fn derived(&self, text: String) -> Self {
        Self {
            name: self.name.clone(),
            text,
            ..*self
        }
    }

    pub fn parse(&self) -> Result<Tree<'_>> {
        xml(&self.text)
            .and_then(|doc| Tree::new(&self.text, doc))
            .with_context(|| invalid(&self.name))
    }

    /// Encode changed text as UTF-8, keeping the declaration consistent with it.
    pub fn encode(&self, text: &str) -> Vec<u8> {
        let mut text = Cow::Borrowed(text);
        if self.recoded {
            if let Some(label) = xml_encoding(text.as_bytes()) {
                text.to_mut().replace_range(label, "UTF-8");
            }
        }
        let mut out = if self.bom { "\u{feff}" } else { "" }.to_owned();
        unmask_entities(&text, &mut out);
        out.into_bytes()
    }
}

fn invalid(name: &str) -> String {
    format!("Invalid XML in {name}")
}

fn predefined(name: &str) -> bool {
    name.starts_with('#') || matches!(name, "amp" | "lt" | "gt" | "quot" | "apos")
}

/// Find the end of a DOCTYPE, the entities it declares, and whether it may name others.
fn doctype(text: &str) -> Option<(usize, HashSet<&str>, bool)> {
    let bytes = text.as_bytes();
    let mut subset = None;
    let mut inside = false;
    let mut at = 0;
    while at < bytes.len() {
        match bytes[at] {
            quote @ (b'"' | b'\'') => at += 1 + text[at + 1..].find(quote as char)?,
            b'<' if text[at..].starts_with("<!--") => at += text[at..].find("-->")? + 2,
            b'<' if text[at..].starts_with("<?") => at += text[at..].find("?>")? + 1,
            b'[' if !inside => {
                subset = Some(at);
                inside = true;
            }
            b']' => inside = false,
            b'>' if !inside => {
                let head = &text[..subset.unwrap_or(at)];
                let declarations = &text[subset.unwrap_or(at)..at];
                let declared: HashSet<_> = DECLARED
                    .captures_iter(declarations)
                    .map(|groups| groups.get(1).unwrap().as_str())
                    .collect();
                let external = head
                    .split_ascii_whitespace()
                    .any(|word| word.starts_with("SYSTEM") || word.starts_with("PUBLIC"))
                    || declarations.contains('%');
                return Some((at + 1, declared, external));
            }
            _ => {}
        }
        at += 1;
    }
    None
}

/// Leave malformed markup alone: the parser reports it with a better message.
fn mask_entities(text: &str) -> Result<Cow<'_, str>> {
    if !text.contains('&') {
        return Ok(Cow::Borrowed(text));
    }
    let mut out = String::new();
    let mut copied = 0;
    let mut declared = HashSet::new();
    let mut external = false;
    let mut at = 0;
    let mut quote = None; // Inside a start tag, its open quote.
    let mut tag = false;
    while let Some(step) = text[at..].find(['<', '&', '"', '\'', '>']) {
        at += step;
        let rest = &text[at..];
        let skipped = match text.as_bytes()[at] {
            b'<' if !tag => {
                let end = if rest.starts_with("<!--") {
                    rest.find("-->").map(|n| n + 3)
                } else if rest.starts_with("<![CDATA[") {
                    rest.find("]]>").map(|n| n + 3)
                } else if rest.starts_with("<?") {
                    ensure!(!rest.starts_with(ENTITY), "reserved processing instruction");
                    rest.find("?>").map(|n| n + 2)
                } else if rest.starts_with("<!DOCTYPE") {
                    doctype(rest).map(|(end, names, open)| {
                        (declared, external) = (names, open);
                        end
                    })
                } else {
                    tag = true;
                    Some(1)
                };
                let Some(end) = end else { break };
                end
            }
            b'>' if tag && quote.is_none() => {
                tag = false;
                1
            }
            mark @ (b'"' | b'\'') if tag => {
                match quote {
                    None => quote = Some(mark),
                    Some(open) if open == mark => quote = None,
                    _ => {}
                }
                1
            }
            b'&' => {
                let Some(end) = rest.find(';') else { break };
                let name = &rest[1..end];
                ensure!(rest[..=end] != *AMPERSAND, "reserved character reference");
                if predefined(name) || !NAME.is_match(name) || (tag && declared.contains(name)) {
                    1
                } else {
                    ensure!(
                        external || declared.contains(name),
                        "entity '{name}' is not defined"
                    );
                    out.push_str(&text[copied..at]);
                    if tag {
                        out.push_str(AMPERSAND);
                        copied = at + 1;
                    } else {
                        out.push_str(ENTITY);
                        out.push_str(name);
                        out.push_str("?>");
                        copied = at + end + 1;
                    }
                    end + 1
                }
            }
            _ => 1,
        };
        at += skipped;
    }
    if copied == 0 {
        return Ok(Cow::Borrowed(text));
    }
    out.push_str(&text[copied..]);
    Ok(Cow::Owned(out))
}

fn unmask_entities(text: &str, out: &mut String) {
    let mut rest = text;
    while let Some(at) = rest.find(ENTITY) {
        out.push_str(&rest[..at].replace(AMPERSAND, "&"));
        rest = &rest[at + ENTITY.len()..];
        let end = rest.find("?>").unwrap_or(rest.len());
        out.push('&');
        out.push_str(&rest[..end]);
        out.push(';');
        rest = rest.get(end + 2..).unwrap_or_default();
    }
    out.push_str(&rest.replace(AMPERSAND, "&"));
}

/// Elements in document order. That position is an element's identity in plans and reports.
pub(super) struct Tree<'a> {
    pub text: &'a str,
    doc: Document<'a>,
    ids: Vec<roxmltree::NodeId>,
    positions: Vec<usize>,
}

impl<'a> Tree<'a> {
    fn new(text: &'a str, doc: Document<'a>) -> Result<Self> {
        let mut ids = Vec::new();
        let mut depths: Vec<usize> = Vec::new();
        let mut positions = Vec::new();
        for node in doc.descendants() {
            // Node IDs count every node, in the order they are visited here.
            positions.push(ids.len());
            depths.push(0);
            if !node.is_element() {
                continue;
            }
            let depth = 1 + node.parent().map_or(0, |p| depths[p.id().get_usize()]);
            ensure!(
                depth <= MAX_DEPTH,
                "elements nest deeper than {MAX_DEPTH} levels"
            );
            *depths.last_mut().unwrap() = depth;
            // The parser reads `:name` as a name without a prefix.
            ensure!(
                !text[node.range().start + 1..].starts_with(':')
                    && !node.attributes().any(|a| text[a.range()].starts_with(':')),
                "a name starts with a colon"
            );
            ensure!(
                !node
                    .namespaces()
                    .any(|ns| ns.name().is_some() && ns.uri().is_empty()),
                "a prefix is bound to no namespace"
            );
            ids.push(node.id());
        }
        Ok(Self {
            text,
            doc,
            ids,
            positions,
        })
    }

    pub fn len(&self) -> usize {
        self.ids.len()
    }

    pub fn node(&self, index: usize) -> Node<'_, 'a> {
        self.doc.get_node(self.ids[index]).unwrap()
    }

    pub fn root(&self) -> Node<'_, 'a> {
        self.doc.root_element()
    }

    pub fn nodes(&self) -> impl Iterator<Item = (usize, Node<'_, 'a>)> {
        (0..self.len()).map(|index| (index, self.node(index)))
    }

    pub fn index(&self, node: Node<'_, '_>) -> usize {
        self.positions[node.id().get_usize()]
    }

    /// Where the content starts, and where it ends unless the element closes itself.
    pub fn content(&self, node: Node<'_, '_>) -> (usize, Option<usize>) {
        let range = node.range();
        let raw = &self.text[range.clone()];
        let mut quote = None;
        let start = raw
            .bytes()
            .position(|byte| match quote {
                Some(open) => {
                    if byte == open {
                        quote = None;
                    }
                    false
                }
                None => {
                    if matches!(byte, b'"' | b'\'') {
                        quote = Some(byte);
                    }
                    byte == b'>'
                }
            })
            .map_or(raw.len(), |n| n + 1);
        let end = (start < raw.len()).then(|| range.start + raw.rfind("</").unwrap());
        (range.start + start, end)
    }

    /// The source range of an element's leading text or of the text after it.
    pub fn text_range(&self, node: Node<'_, '_>, tail: bool) -> Option<Range<usize>> {
        let (start, next) = if tail {
            (node.range().end, node.next_sibling())
        } else {
            (self.content(node).0, node.first_child())
        };
        let next = std::iter::successors(next, |n| n.next_sibling()).find(|n| !n.is_text());
        let end = match next {
            Some(node) => node.range().start,
            None if tail => self.content(node.parent_element()?).1?,
            None => self.content(node).1?,
        };
        Some(start..end)
    }

    pub fn prefix(&self, node: Node<'_, '_>) -> &'a str {
        let name = self.tag(node);
        name.rsplit_once(':')
            .map_or("", |(prefix, _)| &name[..prefix.len() + 1])
    }

    /// An element as written, with everything inside it.
    pub fn markup(&self, node: Node<'_, '_>) -> String {
        let mut out = String::new();
        unmask_entities(&self.text[node.range()], &mut out);
        out
    }

    /// The qualified name as written.
    pub fn tag(&self, node: Node<'_, '_>) -> &'a str {
        self.text[node.range().start + 1..]
            .split([' ', '\t', '\r', '\n', '/', '>'])
            .next()
            .unwrap()
    }
}

/// The text before the first child, without the text of the children.
pub(super) fn leading<'a>(node: Node<'a, '_>) -> Option<&'a str> {
    content_text(node.first_child())
}

pub(super) fn tail<'a>(node: Node<'a, '_>) -> Option<&'a str> {
    content_text(node.next_sibling())
}

fn content_text<'a>(node: Option<Node<'a, '_>>) -> Option<&'a str> {
    node.filter(|n| n.is_text())
        .and_then(|n| n.text())
        .filter(|text| !text.is_empty())
}

/// Read an attribute without a namespace; roxmltree would also match `epub:type` as `type`.
pub(super) fn attr<'a>(node: Node<'a, '_>, name: &str) -> Option<&'a str> {
    attribute(node, None, name).map(|a| a.value())
}

pub(super) fn attribute<'a, 'i>(
    node: Node<'a, 'i>,
    namespace: Option<&str>,
    name: &str,
) -> Option<roxmltree::Attribute<'a, 'i>> {
    node.attributes()
        .find(|a| a.name() == name && a.namespace() == namespace)
}

pub(super) fn epub_type<'a>(node: Node<'a, '_>) -> Option<&'a str> {
    attribute(node, Some(OPS), "type").map(|a| a.value())
}

pub(super) fn local<'a>(node: Node<'_, 'a>) -> Cow<'a, str> {
    let name = node.tag_name().name();
    if name.chars().any(char::is_uppercase) {
        Cow::Owned(name.to_lowercase())
    } else {
        Cow::Borrowed(name)
    }
}

/// All text inside an element. An unresolved entity stays the reference it is.
pub(super) fn full_text(node: Node<'_, '_>) -> String {
    let mut out = String::new();
    for child in node.descendants() {
        match child.node_type() {
            NodeType::Text => out.push_str(child.text().unwrap_or_default()),
            NodeType::PI => {
                if let Some(pi) = child.pi().filter(|pi| ENTITY[2..].trim_end() == pi.target) {
                    out.push('&');
                    out.push_str(pi.value.unwrap_or_default());
                    out.push(';');
                }
            }
            _ => {}
        }
    }
    out
}

pub(super) fn children<'a, 'i>(
    node: Node<'a, 'i>,
    name: &'static str,
) -> impl Iterator<Item = Node<'a, 'i>> {
    node.children()
        .filter(move |n| n.is_element() && n.tag_name().name() == name)
}

pub(super) fn child<'a, 'i>(node: Node<'a, 'i>, name: &'static str) -> Option<Node<'a, 'i>> {
    children(node, name).next()
}

fn check_characters(value: &str) -> Result<()> {
    let valid = |c: char| matches!(c, '\t' | '\n' | '\r' | '\u{20}'..='\u{d7ff}' | '\u{e000}'..='\u{fffd}' | '\u{10000}'..);
    ensure!(
        value.chars().all(valid),
        "All strings must be XML compatible: no NULL bytes or control characters"
    );
    Ok(())
}

pub(super) fn text_value(value: &str) -> Result<String> {
    check_characters(value)?;
    let mut out = String::with_capacity(value.len());
    escape(&mut out, value, false);
    Ok(if out.contains('\r') {
        out.replace('\r', "&#13;")
    } else {
        out
    })
}

/// Escape for either kind of quote, so that a replaced value keeps the one it had.
pub(super) fn attribute_value(value: &str) -> Result<String> {
    let mut out = text_value(value)?;
    for (from, to) in [
        ('"', "&quot;"),
        ('\'', "&#39;"),
        ('\n', "&#10;"),
        ('\t', "&#9;"),
    ] {
        if out.contains(from) {
            out = out.replace(from, to);
        }
    }
    Ok(out)
}

/// Replacements of disjoint ranges. Those at one position keep the order they were added in.
#[derive(Default)]
pub(super) struct Splices(Vec<(Range<usize>, String)>);

impl Splices {
    pub fn replace(&mut self, range: Range<usize>, text: impl Into<String>) {
        self.0.push((range, text.into()));
    }

    pub fn insert(&mut self, at: usize, text: impl Into<String>) {
        self.replace(at..at, text);
    }

    pub fn set(
        &mut self,
        tree: &Tree<'_>,
        node: Node<'_, '_>,
        name: &str,
        value: &str,
    ) -> Result<()> {
        self.set_raw(tree, node, name, attribute_value(value)?);
        Ok(())
    }

    /// Set an attribute to a value that is escaped already.
    pub fn set_raw(&mut self, tree: &Tree<'_>, node: Node<'_, '_>, name: &str, value: String) {
        if let Some(attribute) = attribute(node, None, name) {
            self.replace(attribute.range_value(), value);
        } else {
            self.add_attribute(tree, node, &format!("{name}=\"{value}\""));
        }
    }

    pub fn add_attribute(&mut self, tree: &Tree<'_>, node: Node<'_, '_>, attribute: &str) {
        let start = node.range().start;
        let raw = &tree.text[start..tree.content(node).0];
        let raw = raw.strip_suffix('>').unwrap_or(raw);
        let raw = raw.strip_suffix('/').unwrap_or(raw).trim_ascii_end();
        self.insert(start + raw.len(), format!(" {attribute}"));
    }

    /// Replace everything between the tags, opening an element that closed itself.
    pub fn fill(&mut self, tree: &Tree<'_>, node: Node<'_, '_>, content: &str) {
        match tree.content(node) {
            (start, Some(end)) => self.replace(start..end, content),
            (_, None) => self.append(tree, node, content),
        }
    }

    pub fn append(&mut self, tree: &Tree<'_>, node: Node<'_, '_>, content: &str) {
        match tree.content(node) {
            (_, Some(end)) => self.insert(end, content),
            (end, None) => {
                self.replace(end - 2..end, format!(">{content}</{}>", tree.tag(node)));
            }
        }
    }

    /// Render one part of the source. Every replacement must lie inside it.
    pub fn render(mut self, source: &str, window: Range<usize>) -> String {
        self.0.sort_by_key(|(range, _)| (range.start, range.end));
        let mut out = String::with_capacity(window.len());
        let mut at = window.start;
        for (range, text) in self.0 {
            debug_assert!(at <= range.start && range.end <= window.end);
            out.push_str(&source[at..range.start]);
            out.push_str(&text);
            at = range.end;
        }
        out.push_str(&source[at..window.end]);
        out
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const DTD: &str = r#"<!DOCTYPE html PUBLIC "-//X//" "x.dtd" [<!ENTITY own "o">]>"#;

    #[test]
    fn unresolved_entities_survive_a_round_trip() {
        let page = format!(
            r#"{DTD}<p a="&nbsp;&own;&amp;">&nbsp;x&own;&#160;<!-- &no; --><![CDATA[&no;]]></p>"#
        );
        let source = Source::read("a.xhtml", page.as_bytes()).unwrap();
        let tree = source.parse().unwrap();
        assert_eq!(attr(tree.root(), "a"), Some("&nbsp;o&"));
        assert_eq!(full_text(tree.root()), "&nbsp;x&own;\u{a0}&no;");
        assert_eq!(source.encode(&source.text), page.as_bytes());
    }

    #[test]
    fn names_without_a_usable_namespace_are_refused() {
        for page in ["<:p/>", "<p :a='1'/>", "<p xmlns:x=''/>", "<p>&nbsp;</p>"] {
            let result = Source::read("a.xhtml", page.as_bytes()).and_then(|s| s.parse().map(drop));
            assert!(result.is_err(), "{page}");
        }
    }

    #[test]
    fn splices_open_elements_that_close_themselves() {
        let source = Source::new("a.xhtml", "<x:ol a='>' /><!-- end -->".to_owned());
        let source = source.derived(source.text.replace("<x:ol", "<x:ol xmlns:x='u'"));
        let tree = source.parse().unwrap();
        let mut edits = Splices::default();
        edits.set(&tree, tree.root(), "a", "'1'").unwrap();
        edits.set(&tree, tree.root(), "b", "2").unwrap();
        edits.append(&tree, tree.root(), "<x:li/>");
        assert_eq!(
            edits.render(tree.text, 0..tree.text.len()),
            "<x:ol xmlns:x='u' a='&#39;1&#39;' b=\"2\" ><x:li/></x:ol><!-- end -->"
        );
    }
}
