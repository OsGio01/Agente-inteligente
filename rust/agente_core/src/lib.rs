use pyo3::prelude::*;

#[pyfunction]
fn parse_numstat(token: &str) -> PyResult<(i64, i64, bool)> {
    let mut parts = token.splitn(3, '\t');
    let a = parts.next();
    let b = parts.next();
    match (a, b) {
        (Some("-"), Some("-")) => Ok((0, 0, true)),
        (Some(x), Some(y)) => {
            let add = x.parse::<i64>().unwrap_or(0);
            let del = y.parse::<i64>().unwrap_or(0);
            Ok((add, del, false))
        }
        _ => Ok((0, 0, false)),
    }
}

#[pyfunction]
fn categorize_path(path: &str) -> PyResult<&'static str> {
    let name = path.rsplit('/').next().unwrap_or(path);
    let lower = path.to_ascii_lowercase();
    let lower_name = name.to_ascii_lowercase();

    if lower_name == ".gitignore" || lower_name == ".gitattributes" || lower_name == ".dockerignore" {
        return Ok("ignore");
    }
    if lower.starts_with(".github/") || lower.starts_with(".gitlab/") || lower_name == ".gitlab-ci.yml" {
        return Ok("ci");
    }
    if lower.starts_with("tests/") || lower.starts_with("test/") || lower.contains("/tests/") || lower_name.starts_with("test_") || lower_name.ends_with("_test.py") {
        return Ok("tests");
    }
    if lower.starts_with("docs/") || lower_name.ends_with(".md") || lower_name.ends_with(".rst") || lower_name.ends_with(".txt") || lower_name.ends_with(".adoc") {
        return Ok("docs");
    }
    if lower_name == "pyproject.toml"
        || lower_name == "setup.cfg"
        || lower_name == "setup.py"
        || lower_name == "package.json"
        || lower_name == "package-lock.json"
        || lower_name == "pnpm-lock.yaml"
        || lower_name == "yarn.lock"
        || lower_name.ends_with(".toml")
        || lower_name.ends_with(".yaml")
        || lower_name.ends_with(".yml")
        || lower_name.ends_with(".ini")
        || lower_name.ends_with(".cfg")
        || lower_name.starts_with("requirements")
    {
        return Ok("config");
    }
    if lower_name.ends_with(".py") {
        return Ok("python");
    }

    let code_exts = [
        ".js", ".ts", ".tsx", ".jsx", ".java", ".go", ".rs", ".cs", ".cpp", ".c", ".h",
        ".hpp", ".rb", ".php", ".swift", ".kt", ".m", ".mm", ".scala", ".sh", ".ps1", ".sql",
    ];
    if code_exts.iter().any(|ext| lower_name.ends_with(ext)) {
        return Ok("other_code");
    }

    Ok("other")
}

#[pymodule]
fn _agente_core(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(parse_numstat, m)?)?;
    m.add_function(wrap_pyfunction!(categorize_path, m)?)?;
    Ok(())
}
