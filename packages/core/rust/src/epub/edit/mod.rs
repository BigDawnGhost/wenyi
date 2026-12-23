//! Edit members of an EPUB in place of rewriting it: inspect, patch, render and compare.
//!
//! Plans name an element by its position in document order. Python owns the revision history
//! and decides whether a result may be kept.

mod compare;
mod inspect;
mod navigation;
mod patch;
mod source;

use std::{collections::HashMap, path::PathBuf};

use pyo3::{prelude::*, types::PyBytes};

use super::workers::admit;
use crate::{guard, value_error};

fn json<'py>(
    py: Python<'py>,
    f: impl FnOnce() -> anyhow::Result<Vec<u8>> + Send,
) -> PyResult<Bound<'py, PyBytes>> {
    let data = guard(py, || {
        let _admission = admit();
        f()
    })
    .and_then(|result| result.map_err(value_error))?;
    Ok(PyBytes::new(py, &data))
}

#[pyfunction]
fn epub_inspect(py: Python<'_>, path: PathBuf, content: bool) -> PyResult<Bound<'_, PyBytes>> {
    json(py, || inspect::report(&path, content))
}

#[pyfunction]
fn epub_nodes<'py>(
    py: Python<'py>,
    path: PathBuf,
    resource: &str,
) -> PyResult<Bound<'py, PyBytes>> {
    json(py, || inspect::nodes(&path, resource))
}

#[pyfunction]
fn epub_compare(
    py: Python<'_>,
    before: PathBuf,
    after: PathBuf,
    resources: Vec<String>,
) -> PyResult<Bound<'_, PyBytes>> {
    json(py, || compare::compare(&before, &after, resources))
}

#[pyfunction]
fn epub_patch<'py>(
    py: Python<'py>,
    path: PathBuf,
    operations: &[u8],
) -> PyResult<HashMap<String, Bound<'py, PyBytes>>> {
    let members = guard(py, || {
        let _admission = admit();
        patch::patch(&path, serde_json::from_slice(operations)?)
    })
    .and_then(|result| result.map_err(value_error))?;
    Ok(members
        .into_iter()
        .map(|(name, data)| (name, PyBytes::new(py, &data)))
        .collect())
}

#[pyfunction]
fn epub_render(
    py: Python<'_>,
    source: PathBuf,
    members: HashMap<String, Vec<u8>>,
    destination: PathBuf,
) -> PyResult<()> {
    guard(py, || patch::render(&source, members, &destination))
        .and_then(|result| result.map_err(value_error))
}

pub(crate) fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(epub_inspect, m)?)?;
    m.add_function(wrap_pyfunction!(epub_nodes, m)?)?;
    m.add_function(wrap_pyfunction!(epub_compare, m)?)?;
    m.add_function(wrap_pyfunction!(epub_patch, m)?)?;
    m.add_function(wrap_pyfunction!(epub_render, m)?)?;
    Ok(())
}
