"""Build only the static edition. Never include repo files or server secrets."""

from pathlib import Path

html = Path("app/index.html").read_text()
html = html.replace('<section id="gate">', '<section id="gate" hidden>')
html = html.replace(
    '<b id="account">',
    """<label style="display:block;margin-bottom:14px"><input type="checkbox" style="width:auto;display:inline" id="ai"> Qwen AI (~500 MB)</label><b id="account">""",
)
html = html.replace(
    '<button id="sample"', '<small data-t="privacy"></small><button id="sample"'
)
html = (
    html[: html.index("    async function api(")]
    + Path("pages/browser.js").read_text()
    + html[html.index("    let timer;") :]
)
html = html.replace(
    'await api("/session", "DELETE");',
    'if(!confirm(t("remove"))) return; localStorage.removeItem(storageKey);',
)
html = html.replace("profile.login;", 't("browser");')
target = Path("dist")
target.mkdir(exist_ok=True)
(target / "index.html").write_text(html)
