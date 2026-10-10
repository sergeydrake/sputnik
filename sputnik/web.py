"""Интернет для инструментов: поиск, загрузка страниц и текст из HTML — без сторонних библиотек."""

import base64
import html
import re
from html.parser import HTMLParser
from urllib.parse import parse_qs, unquote, urlparse

import httpx

_HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/126.0 Safari/537.36",
    "Accept-Language": "ru,en;q=0.8",
}
client = httpx.Client(headers=_HEADERS, timeout=httpx.Timeout(15, connect=5), follow_redirects=True)


class _TextExtractor(HTMLParser):
    """Видимый текст страницы без меню, скриптов и подвалов; абзацы — с новой строки."""

    _SKIP = {"script", "style", "noscript", "svg", "nav", "header", "footer", "aside", "form", "button",
             "iframe", "template", "select"}
    _BLOCK = {"p", "div", "li", "br", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "section", "article",
              "blockquote", "pre", "dd", "dt", "table", "ul", "ol"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.title = ""
        self._skip = 0
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        if tag in self._SKIP:
            self._skip += 1
        elif tag == "title" and not self.title:  # только заголовок страницы, не подписи иконок
            self._in_title = True
        elif tag in self._BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self._SKIP and self._skip:
            self._skip -= 1
        elif tag == "title":
            self._in_title = False
        elif tag in self._BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif not self._skip:
            self.parts.append(data)


def html_to_text(page: str) -> tuple[str, str]:
    """(заголовок, текст)."""
    parser = _TextExtractor()
    parser.feed(page)
    lines = (re.sub(r"[ \t\xa0]+", " ", line).strip() for line in "".join(parser.parts).splitlines())
    # Короткие обрывки (пункты меню, кнопки, счётчики) почти всегда мусор.
    text = "\n".join(line for line in lines if len(line) > 25 or line.endswith((".", ":", "?", "!")))
    return parser.title.strip(), text


def fetch_text(url: str) -> tuple[str, str]:
    """(заголовок, текст) страницы. Для репозиториев GitHub — их README."""
    gh = re.match(r"https?://(?:www\.)?github\.com/([\w.-]+)/([\w.-]+)/?$", url)
    if gh:
        owner, repo = gh.groups()
        resp = client.get(f"https://api.github.com/repos/{owner}/{repo}/readme",
                          headers={"Accept": "application/vnd.github.raw"})
        resp.raise_for_status()
        return f"{owner}/{repo} — README", resp.text
    resp = client.get(url)
    resp.raise_for_status()
    kind = resp.headers.get("content-type", "")
    if "html" not in kind and not kind.startswith("text/"):
        raise ValueError(f"это не веб-страница ({kind or 'неизвестный тип'})")
    if "html" not in kind:
        return url, resp.text
    return html_to_text(resp.text)


def _clean(fragment: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", fragment)).strip()


def _duckduckgo(query: str) -> list[dict]:
    resp = client.post("https://html.duckduckgo.com/html/", data={"q": query, "kl": "ru-ru"})
    resp.raise_for_status()
    results = []
    # Каждый результат — от заголовка до следующего заголовка.
    for block in re.split(r'<h2 class="result__title">', resp.text)[1:]:
        link = re.search(r'class="result__a" href="([^"]+)"[^>]*>(.*?)</a>', block, re.S)
        if not link:
            continue
        url = link.group(1)
        if "uddg=" in url:  # ссылка-переадресация DuckDuckGo
            url = unquote(parse_qs(urlparse(url).query)["uddg"][0])
        if "duckduckgo.com/y.js" in url:  # реклама
            continue
        snippet = re.search(r'class="result__snippet"[^>]*>(.*?)</a>', block, re.S)
        results.append({"title": _clean(link.group(2)), "url": url,
                        "snippet": _clean(snippet.group(1)) if snippet else ""})
    return results


def _unwrap_bing(url: str) -> str:
    """bing.com/ck/a?…&u=a1<base64 адреса> → настоящий адрес."""
    if "bing.com/ck/" not in url:
        return url
    encoded = parse_qs(urlparse(url).query).get("u", [""])[0]
    if not encoded.startswith("a1"):
        return url
    try:
        return base64.urlsafe_b64decode(encoded[2:] + "=" * (-len(encoded[2:]) % 4)).decode()
    except (ValueError, UnicodeDecodeError):
        return url


def _bing(query: str) -> list[dict]:
    resp = client.get("https://www.bing.com/search", params={"q": query, "setlang": "ru", "cc": "ru"})
    resp.raise_for_status()
    results = []
    for block in re.findall(r'<li class="b_algo".*?</li>', resp.text, re.S):
        link = re.search(r'<h2[^>]*><a[^>]*href="([^"]+)"[^>]*>(.*?)</a>', block, re.S)
        snippet = re.search(r"<p[^>]*>(.*?)</p>", block, re.S)
        if link:
            results.append({"title": _clean(link.group(2)), "url": _unwrap_bing(html.unescape(link.group(1))),
                            "snippet": _clean(snippet.group(1)) if snippet else ""})
    return results


def search(query: str, limit: int = 5) -> list[dict]:
    """Результаты поиска: [{"title", "url", "snippet"}]. DuckDuckGo, при сбое — Bing."""
    try:
        results = _duckduckgo(query)
    except httpx.HTTPError:
        results = []
    return (results or _bing(query))[:limit]
