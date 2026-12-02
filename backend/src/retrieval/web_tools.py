"""
Công cụ Function Calling & Slash Commands cho Trợ lý Pháp lý.

Hỗ trợ tra cứu trực tuyến tới các cổng văn bản pháp luật Việt Nam và Web Search:
- /vbpl       : Cơ sở dữ liệu Quốc gia về Văn bản pháp luật (vbpl.vn)
- /thuvien    : Thư viện Pháp luật (thuvienphapluat.vn)
- /luatvn     : LuatVietnam (luatvietnam.vn)
- /congbao    : Công báo Chính phủ (congbao.chinhphu.vn)
- /websearch  : Tìm kiếm Web tổng hợp (DuckDuckGo)
- /fetch      : Đọc nội dung trực tiếp từ một URL văn bản pháp luật
- /tools      : Cho phép LLM tự quyết định gọi hàm tra cứu phù hợp (Function Calling)
- /rag        : Chỉ dùng Hybrid RAG + Neo4j nội bộ
"""

from __future__ import annotations

import ipaddress
import json
import re
import socket
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, unquote, urlparse

import httpx
from bs4 import BeautifulSoup
from loguru import logger

_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
_HTTP_TIMEOUT = 10.0
_MAX_EXCERPT_CHARS = 1800

LEGAL_PORTAL_SITES: Dict[str, Tuple[str, str]] = {
    "/vbpl": ("vbpl.vn", "Cổng VBPL Quốc gia (vbpl.vn)"),
    "/thuvien": ("thuvienphapluat.vn", "Thư viện Pháp luật (thuvienphapluat.vn)"),
    "/luatvn": ("luatvietnam.vn", "LuatVietnam (luatvietnam.vn)"),
    "/congbao": ("congbao.chinhphu.vn", "Công báo Chính phủ (congbao.chinhphu.vn)"),
}

TOOL_DEFINITIONS: List[Dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "search_legal_portal",
            "description": (
                "Tìm kiếm văn bản quy phạm pháp luật trên cổng thông tin pháp luật Việt Nam "
                "(vbpl.vn, thuvienphapluat.vn, luatvietnam.vn, congbao.chinhphu.vn)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Từ khóa hoặc số hiệu văn bản cần tra cứu"},
                    "portal": {
                        "type": "string",
                        "enum": ["vbpl.vn", "thuvienphapluat.vn", "luatvietnam.vn", "congbao.chinhphu.vn"],
                        "description": "Tên miền cổng thông tin pháp luật",
                    },
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": "Tìm kiếm thông tin pháp luật, án lệ, văn bản mới hoặc hướng dẫn thi hành trên Internet.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Truy vấn tìm kiếm"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "fetch_legal_page",
            "description": "Đọc và trích xuất nội dung văn bản từ một URL công khai trên Internet.",
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "URL hợp lệ (http/https)"},
                },
                "required": ["url"],
            },
        },
    },
]


def parse_slash_command(raw_query: str, explicit_command: Optional[str] = None) -> Tuple[Optional[str], str]:
    """
    Tách slash command ở đầu câu hỏi (ví dụ '/vbpl Luật Đất đai 2024').
    Trả về (command, clean_query).
    """
    text = (raw_query or "").strip()
    if explicit_command:
        cmd = explicit_command.strip().lower()
        if not cmd.startswith("/"):
            cmd = f"/{cmd}"
        if text.lower().startswith(cmd):
            clean = text[len(cmd) :].strip()
            return cmd, clean or text
        return cmd, text

    match = re.match(r"^(/[a-zA-Z0-9_-]+)(?:\s+(.*))?$", text, re.DOTALL)
    if not match:
        return None, text
    cmd = match.group(1).lower()
    rest = (match.group(2) or "").strip()
    known = set(LEGAL_PORTAL_SITES) | {"/websearch", "/fetch", "/tools", "/rag"}
    if cmd not in known:
        return None, text
    return cmd, rest


def _is_safe_public_url(url: str) -> bool:
    """Chặn SSRF: chỉ cho phép http/https và từ chối địa chỉ nội bộ/loopback/link-local."""
    try:
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            return False
        host = parsed.hostname.lower()
        if host in {"localhost", "127.0.0.1", "::1"} or host.endswith(".local"):
            return False
        ip_str = socket.gethostbyname(host)
        ip_obj = ipaddress.ip_address(ip_str)
        return not (
            ip_obj.is_private
            or ip_obj.is_loopback
            or ip_obj.is_link_local
            or ip_obj.is_reserved
            or ip_obj.is_multicast
        )
    except Exception:
        return False


def _decode_ddg_href(href: str) -> str:
    if "duckduckgo.com/l/?" in href:
        qs = parse_qs(urlparse(href).query)
        uddg = qs.get("uddg")
        if uddg:
            return unquote(uddg[0])
    if href.startswith("//"):
        return f"https:{href}"
    return href


def web_search(query: str, site: Optional[str] = None, max_results: int = 5) -> List[Dict[str, str]]:
    """Tìm kiếm qua DuckDuckGo HTML (không cần API key), có thể giới hạn theo domain pháp luật."""
    if not query.strip():
        return []
    full_query = f"site:{site} {query}".strip() if site else query.strip()
    try:
        with httpx.Client(
            timeout=_HTTP_TIMEOUT,
            follow_redirects=True,
            headers={"User-Agent": _USER_AGENT, "Accept-Language": "vi-VN,vi;q=0.9,en;q=0.8"},
        ) as client:
            resp = client.get("https://html.duckduckgo.com/html/", params={"q": full_query})
            resp.raise_for_status()
    except Exception as e:
        logger.warning(f"web_search lỗi ({full_query}): {e}")
        return []

    soup = BeautifulSoup(resp.text, "html.parser")
    results: List[Dict[str, str]] = []
    for block in soup.select(".result"):
        title_el = block.select_one(".result__a")
        snippet_el = block.select_one(".result__snippet")
        if not title_el:
            continue
        href = _decode_ddg_href(title_el.get("href", ""))
        title = " ".join(title_el.get_text(" ", strip=True).split())
        snippet = " ".join((snippet_el.get_text(" ", strip=True) if snippet_el else "").split())
        if not href.startswith(("http://", "https://")) or not title:
            continue
        results.append({"title": title, "url": href, "snippet": snippet, "source": site or "web"})
        if len(results) >= max_results:
            break
    return results


def fetch_legal_page(url: str, max_chars: int = _MAX_EXCERPT_CHARS) -> Dict[str, str]:
    """Tải và trích xuất phần nội dung chính của trang văn bản pháp luật."""
    clean_url = url.strip()
    if not _is_safe_public_url(clean_url):
        return {"url": clean_url, "title": "", "excerpt": "", "error": "URL không hợp lệ hoặc không được phép truy cập."}

    try:
        with httpx.Client(
            timeout=_HTTP_TIMEOUT,
            follow_redirects=True,
            headers={"User-Agent": _USER_AGENT, "Accept-Language": "vi-VN,vi;q=0.9"},
        ) as client:
            resp = client.get(clean_url)
            resp.raise_for_status()
    except Exception as e:
        logger.warning(f"fetch_legal_page lỗi ({clean_url}): {e}")
        return {"url": clean_url, "title": "", "excerpt": "", "error": f"Không tải được trang ({e.__class__.__name__})."}

    soup = BeautifulSoup(resp.text, "html.parser")
    for tag in soup(["script", "style", "nav", "header", "footer", "aside", "noscript"]):
        tag.decompose()
    title = soup.title.get_text(" ", strip=True) if soup.title else clean_url
    main = soup.select_one("article, main, .content1, .toanvancontent, #toanvancontent, .box-content") or soup.body
    text = " ".join((main.get_text(" ", strip=True) if main else soup.get_text(" ", strip=True)).split())
    excerpt = text[:max_chars] + ("..." if len(text) > max_chars else "")
    return {"url": clean_url, "title": title, "excerpt": excerpt, "error": ""}


def dispatch_tool_call(name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
    """Thực thi một function tool call do slash command hoặc LLM yêu cầu."""
    if name == "search_legal_portal":
        portal = str(arguments.get("portal") or "vbpl.vn").strip()
        query = str(arguments.get("query") or "").strip()
        items = web_search(query=query, site=portal, max_results=5)
        if items and not items[0].get("error"):
            top_page = fetch_legal_page(items[0]["url"], max_chars=1200)
            if top_page.get("excerpt"):
                items[0]["excerpt"] = top_page["excerpt"]
        return {"tool": name, "portal": portal, "query": query, "results": items}

    if name == "web_search":
        query = str(arguments.get("query") or "").strip()
        items = web_search(query=query, max_results=5)
        return {"tool": name, "query": query, "results": items}

    if name == "fetch_legal_page":
        url = str(arguments.get("url") or "").strip()
        page = fetch_legal_page(url=url)
        return {"tool": name, "url": url, "results": [page]}

    return {"tool": name, "error": f"Tool '{name}' không tồn tại.", "results": []}


def format_tool_context(tool_outputs: List[Dict[str, Any]]) -> str:
    """Chuyển kết quả từ các tool calls thành context cho LLM."""
    sections: List[str] = []
    for out in tool_outputs:
        tool_name = out.get("tool", "tool")
        results = out.get("results") or []
        if not results:
            sections.append(f"[{tool_name}] Không tìm thấy kết quả trực tuyến cho '{out.get('query', '')}'.")
            continue
        lines = [f"[KẾT QUẢ TỪ CÔNG CỤ {tool_name.upper()} — query: {out.get('query') or out.get('url', '')}]"]
        for idx, item in enumerate(results, start=1):
            title = item.get("title") or item.get("url") or "Không rõ tiêu đề"
            url = item.get("url", "")
            body = item.get("excerpt") or item.get("snippet") or item.get("error") or ""
            lines.append(f"{idx}. {title}\n   URL: {url}\n   Nội dung: {body}")
        sections.append("\n".join(lines))
    return "\n\n".join(sections)


def execute_slash_command(command: Optional[str], clean_query: str) -> Tuple[Optional[str], List[Dict[str, Any]]]:
    """
    Thực thi slash command tường minh và trả về (extra_context_for_llm, tool_calls_metadata).
    """
    if not command or command == "/rag":
        return None, []

    outputs: List[Dict[str, Any]] = []
    if command in LEGAL_PORTAL_SITES:
        domain, label = LEGAL_PORTAL_SITES[command]
        res = dispatch_tool_call("search_legal_portal", {"query": clean_query, "portal": domain})
        res["label"] = label
        res["command"] = command
        outputs.append(res)
    elif command == "/websearch":
        res = dispatch_tool_call("web_search", {"query": clean_query})
        res["label"] = "Tìm kiếm Web Pháp lý"
        res["command"] = command
        outputs.append(res)
    elif command == "/fetch":
        url_match = re.search(r"https?://\S+", clean_query)
        target_url = url_match.group(0) if url_match else clean_query.strip()
        res = dispatch_tool_call("fetch_legal_page", {"url": target_url})
        res["label"] = "Đọc trang văn bản"
        res["command"] = command
        outputs.append(res)
    else:
        return None, []

    return format_tool_context(outputs), outputs


def serialize_tool_calls_for_response(tool_outputs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Chuẩn hóa metadata tool calls trả về frontend (gọn nhẹ, an toàn)."""
    serialized: List[Dict[str, Any]] = []
    for out in tool_outputs:
        items = [
            {
                "title": r.get("title", ""),
                "url": r.get("url", ""),
                "snippet": (r.get("snippet") or r.get("excerpt") or "")[:240],
                "error": r.get("error", ""),
            }
            for r in (out.get("results") or [])[:5]
        ]
        serialized.append(
            {
                "command": out.get("command", ""),
                "tool": out.get("tool", ""),
                "label": out.get("label") or out.get("tool", ""),
                "query": out.get("query") or out.get("url", ""),
                "portal": out.get("portal", ""),
                "results": items,
            }
        )
    return serialized


def run_llm_tool_calling_round(
    query: str,
    provider: str,
    model: str,
    ollama_host: str,
    lmstudio_client: Any = None,
) -> Tuple[Optional[str], List[Dict[str, Any]]]:
    """
    Cho phép LLM tự chọn và gọi tool (hỗ trợ /tools qua Ollama hoặc OpenAI tool calling).
    Trả về (extra_context, tool_outputs).
    """
    system_msg = (
        "Bạn là trợ lý pháp lý Việt Nam có quyền gọi hàm tra cứu web/cổng VBPL. "
        "Hãy chọn 1-2 hàm phù hợp nhất nếu cần thông tin mới hoặc văn bản cụ thể từ Internet."
    )
    messages = [{"role": "system", "content": system_msg}, {"role": "user", "content": query}]
    tool_outputs: List[Dict[str, Any]] = []

    try:
        if provider == "ollama":
            import ollama  # type: ignore[import-untyped]

            client = ollama.Client(host=ollama_host)
            resp = client.chat(model=model, messages=messages, tools=TOOL_DEFINITIONS, think=False)
            raw_calls = getattr(resp.message, "tool_calls", None) or []
            for tc in raw_calls[:2]:
                fn = getattr(tc, "function", None)
                if not fn:
                    continue
                args = fn.arguments if isinstance(fn.arguments, dict) else json.loads(fn.arguments or "{}")
                out = dispatch_tool_call(fn.name, args)
                out["command"] = "/tools"
                out["label"] = f"AI Calling: {fn.name}"
                tool_outputs.append(out)
        elif lmstudio_client is not None:
            resp = lmstudio_client.chat.completions.create(
                model=model,
                messages=messages,
                tools=TOOL_DEFINITIONS,
                tool_choice="auto",
                temperature=0.0,
            )
            msg = resp.choices[0].message if resp.choices else None
            for tc in (getattr(msg, "tool_calls", None) or [])[:2]:
                fn = tc.function
                args = json.loads(fn.arguments or "{}")
                out = dispatch_tool_call(fn.name, args)
                out["command"] = "/tools"
                out["label"] = f"AI Calling: {fn.name}"
                tool_outputs.append(out)
    except Exception as e:
        logger.warning(f"Tool calling /tools không khả dụng hoặc lỗi ({provider}/{model}): {e}")

    if not tool_outputs:
        # Fallback an toàn sang web_search nếu model nhỏ không phát tool_calls
        fallback = dispatch_tool_call("web_search", {"query": query})
        fallback["command"] = "/tools"
        fallback["label"] = "AI Calling: web_search (fallback)"
        tool_outputs.append(fallback)

    return format_tool_context(tool_outputs), tool_outputs
