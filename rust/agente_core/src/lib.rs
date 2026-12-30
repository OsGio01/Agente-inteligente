use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList};

fn parse_numstat_parts(token: &str) -> (i64, i64, bool) {
    let mut parts = token.splitn(3, '\t');
    let a = parts.next();
    let b = parts.next();
    match (a, b) {
        (Some("-"), Some("-")) => (0, 0, true),
        (Some(x), Some(y)) => {
            let add = x.parse::<i64>().unwrap_or(0);
            let del = y.parse::<i64>().unwrap_or(0);
            (add, del, false)
        }
        _ => (0, 0, false),
    }
}

#[pyfunction]
fn parse_numstat(token: &str) -> PyResult<(i64, i64, bool)> {
    Ok(parse_numstat_parts(token))
}

#[pyfunction]
fn categorize_path(path: &str) -> PyResult<&'static str> {
    Ok(categorize_path_impl(path))
}

fn categorize_path_impl(path: &str) -> &'static str {
    let name = path.rsplit('/').next().unwrap_or(path);
    let lower = path.to_ascii_lowercase();
    let lower_name = name.to_ascii_lowercase();
    let suffix = match lower_name.rfind('.') {
        Some(i) => &lower_name[i..],
        None => "",
    };

    // ignore
    if matches!(lower_name.as_str(), ".gitignore" | ".gitattributes" | ".dockerignore") {
        return "ignore";
    }
    // ci
    let ci_files = [
        ".gitlab-ci.yml", ".travis.yml", "azure-pipelines.yml", "Jenkinsfile",
        "noxfile.py", "tox.ini",
    ];
    if ci_files.contains(&name)
        || lower.starts_with(".github/")
        || lower.starts_with(".gitlab/")
        || lower.starts_with(".circleci/")
        || lower.starts_with(".azure-pipelines/")
    {
        return "ci";
    }
    // config
    let config_files = [
        "Dockerfile", "Pipfile", "Pipfile.lock", "environment.yml", "poetry.lock",
        "py.typed", "pyproject.toml", "requirements.txt", "setup.cfg", "setup.py", "uv.lock",
    ];
    let config_suffixes = [".cfg", ".ini", ".toml"];
    if config_files.contains(&name)
        || config_suffixes.contains(&suffix)
        || (lower_name.starts_with("requirements") && suffix == ".txt")
    {
        return "config";
    }
    // tests
    if lower.starts_with("tests/")
        || lower.starts_with("test/")
        || lower_name.starts_with("test_")
        || lower_name.ends_with("_test.py")
        || lower_name == "conftest.py"
    {
        return "tests";
    }
    // docs
    let docs_suffixes = [".adoc", ".docx", ".md", ".odt", ".pdf", ".rdoc", ".rst", ".txt"];
    if lower.starts_with("docs/") || lower.starts_with("doc/") || docs_suffixes.contains(&suffix) {
        return "docs";
    }
    // python
    if suffix == ".py" {
        return "python";
    }
    // other code
    let other_code_suffixes = [
        ".c", ".cc", ".cpp", ".cs", ".go", ".h", ".hpp", ".java", ".js", ".jsx", ".kt",
        ".php", ".ps1", ".rb", ".rs", ".sh", ".sql", ".swift", ".ts", ".tsx",
    ];
    if other_code_suffixes.contains(&suffix) {
        return "other_code";
    }
    "other"
}

#[pyfunction]
fn classify_paths(paths: Vec<String>) -> PyResult<Vec<&'static str>> {
    Ok(paths.iter().map(|p| categorize_path_impl(p)).collect())
}

#[pyfunction]
fn parse_show(py: Python<'_>, output: &str) -> PyResult<PyObject> {
    let (metadata, separator, rest) = match output.split_once('\u{001e}') {
        Some((m, r)) => (m, true, r),
        None => (output, false, ""),
    };
    if !separator {
        return Err(PyValueError::new_err(
            "La salida de 'git show' no contiene metadatos del commit",
        ));
    }

    let fields: Vec<&str> = metadata.split('\0').collect();
    if fields.len() < 6 {
        return Err(PyValueError::new_err("La salida de 'git show' está incompleta"));
    }
    let sha = fields[0].to_string();
    let parents_raw = fields[1].to_string();
    let author = fields[2].to_string();
    let email = fields[3].to_string();
    let committed_at = fields[4].to_string();
    let message = fields[5].trim().to_string();

    let mut files: Vec<PyObject> = Vec::new();
    let trimmed = rest.trim_start_matches(&['\0', '\n'][..]);
    let tokens: Vec<&str> = if trimmed.is_empty() { Vec::new() } else { trimmed.split('\0').collect() };

    let mut index: usize = 0;
    while index < tokens.len() {
        let token = tokens[index];
        if token.is_empty() {
            index += 1;
            continue;
        }
        if !token.starts_with(':') {
            index += 1;
            continue;
        }

        let status = token.rsplit(' ').next().unwrap_or("");
        index += 1;

        let old_path: Option<String>;
        let path: String;
        if status.starts_with('R') || status.starts_with('C') {
            if index + 1 >= tokens.len() {
                break;
            }
            old_path = Some(tokens[index].to_string());
            path = tokens[index + 1].to_string();
            index += 2;
        } else {
            if index >= tokens.len() {
                break;
            }
            old_path = None;
            path = tokens[index].to_string();
            index += 1;
        }

        if index >= tokens.len() {
            break;
        }
        let (additions, deletions, is_binary) = parse_numstat_parts(tokens[index]);
        let numstat = tokens[index].to_string();
        index += 1;

        // In renames/copies, numstat may end with an empty path field and the
        // old/new paths follow as separate tokens.
        let numstat_parts: Vec<&str> = numstat.splitn(3, '\t').collect();
        if numstat_parts.len() == 3 && numstat_parts[2].is_empty() {
            index += 2;
        }

        let file_dict = PyDict::new_bound(py);
        file_dict.set_item("path", path)?;
        file_dict.set_item("status", status.chars().next().unwrap_or('M').to_string())?;
        file_dict.set_item("old_path", old_path)?;
        file_dict.set_item("additions", additions)?;
        file_dict.set_item("deletions", deletions)?;
        file_dict.set_item("is_binary", is_binary)?;
        files.push(file_dict.into_py(py));
    }

    let out = PyDict::new_bound(py);
    out.set_item("sha", sha)?;
    out.set_item("parents_raw", parents_raw)?;
    out.set_item("author", author)?;
    out.set_item("email", email)?;
    out.set_item("committed_at", committed_at)?;
    out.set_item("message", message)?;
    out.set_item("files", PyList::new_bound(py, files))?;
    Ok(out.into_py(py))
}

#[pymodule]
fn _agente_core(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(parse_numstat, m)?)?;
    m.add_function(wrap_pyfunction!(categorize_path, m)?)?;
    m.add_function(wrap_pyfunction!(classify_paths, m)?)?;
    m.add_function(wrap_pyfunction!(parse_show, m)?)?;
    Ok(())
}
