import io
import re
import logging
from typing import List, Dict, Any, Optional
import requests
from bs4 import BeautifulSoup
from pypdf import PdfReader
from langchain_core.documents import Document as LCDocument

logger = logging.getLogger(__name__)

# Try importing LangChain text splitter
try:
    from langchain_text_splitters import RecursiveCharacterTextSplitter
except ImportError:
    from langchain.text_splitter import RecursiveCharacterTextSplitter

class DocumentParserService:
    """
    LangChain-based multi-source document parser for:
    - PDF documents (with page-level chunk mapping)
    - Web pages (with clean HTML text extraction)
    - YouTube & media transcripts (with timestamps)
    - Raw text / Markdown
    """

    @classmethod
    def get_splitter(cls, chunk_size: int = 900, chunk_overlap: int = 150) -> RecursiveCharacterTextSplitter:
        """Returns standard LangChain RecursiveCharacterTextSplitter."""
        return RecursiveCharacterTextSplitter(
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
            separators=["\n\n", "\n", "```", ". ", "; ", " ", ""]
        )

    @classmethod
    def parse_pdf(cls, file_bytes: bytes, original_name: str) -> List[Dict[str, Any]]:
        """Parses PDF into LangChain Documents with page metadata, then chunks."""
        reader = PdfReader(io.BytesIO(file_bytes))
        total_pages = len(reader.pages)
        lc_docs: List[LCDocument] = []

        for page_idx, page in enumerate(reader.pages, start=1):
            text = (page.extract_text() or "").strip()
            if not text:
                continue
            lc_docs.append(LCDocument(
                page_content=text,
                metadata={
                    "page_number": page_idx,
                    "total_pages": total_pages,
                    "file_name": original_name,
                    "file_path": original_name
                }
            ))

        splitter = cls.get_splitter()
        split_docs = splitter.split_documents(lc_docs)

        chunks_output: List[Dict[str, Any]] = []
        for idx, doc in enumerate(split_docs):
            chunks_output.append({
                "chunk_index": idx,
                "content": doc.page_content,
                "metadata": doc.metadata
            })

        return chunks_output

    @classmethod
    def parse_website(cls, url: str, custom_title: Optional[str] = None) -> List[Dict[str, Any]]:
        """Extracts webpage HTML into LangChain Documents with SSRF-safe redirects and clean typography."""
        from urllib.parse import urljoin
        from app.services.url_validator import validate_external_url

        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36 DocSupport/1.0"
        }

        current_url = url
        res = None
        for _ in range(5):
            res = requests.get(current_url, headers=headers, timeout=20, stream=True, allow_redirects=False)
            if res.is_redirect or res.is_permanent_redirect or res.status_code in (301, 302, 303, 307, 308):
                location = res.headers.get("Location")
                res.close()
                if not location:
                    break
                next_url = urljoin(current_url, location)
                validate_external_url(next_url, label="Redirect URL")
                current_url = next_url
                continue
            break

        if res is None:
            raise ValueError("Failed to fetch webpage.")
        if res.status_code in (301, 302, 303, 307, 308):
            res.close()
            raise ValueError("Too many redirects while fetching webpage.")

        res.raise_for_status()

        max_bytes = 5 * 1024 * 1024  # 5 MB cap
        content_chunks = []
        total = 0
        try:
            for chunk in res.iter_content(chunk_size=65536):
                if not chunk:
                    continue
                total += len(chunk)
                if total > max_bytes:
                    raise ValueError("Webpage content exceeds 5 MB limit.")
                content_chunks.append(chunk)
        finally:
            res.close()

        raw_bytes = b"".join(content_chunks)
        # Pass raw bytes to BeautifulSoup so <meta charset="utf-8"> is honored
        soup = BeautifulSoup(raw_bytes, "html.parser")
        page_title = custom_title or (soup.title.string.strip() if soup.title and soup.title.string else current_url)

        for tag in soup(["head", "script", "style", "noscript", "svg", "iframe", "nav", "footer", "header", "aside"]):
            tag.decompose()

        for el in soup.select('[role="banner"], [role="dialog"], [role="complementary"], .cookie-banner, #cookie-banner, .advertisement, .ad-banner'):
            el.decompose()

        # Prefer main/article content if present and non-empty
        root_node = soup.find("main") or soup.find("article") or soup.body or soup

        # Insert newlines only around block-level tags so inline <code>/<a>/<span> stay intact
        for block in root_node.find_all(["p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "pre", "blockquote", "tr", "div", "section"]):
            block.insert_before("\n")
            block.insert_after("\n")

        raw_text = root_node.get_text(separator="")
        clean_text = re.sub(r"[ \t]+", " ", raw_text)
        clean_text = re.sub(r"\n\s*\n+", "\n\n", clean_text).strip()
        if not clean_text:
            return []

        lc_doc = LCDocument(
            page_content=clean_text,
            metadata={
                "url": current_url,
                "page_title": page_title,
                "file_path": current_url
            }
        )

        splitter = cls.get_splitter()
        split_docs = splitter.split_documents([lc_doc])

        chunks_output: List[Dict[str, Any]] = []
        for idx, doc in enumerate(split_docs):
            header = f"# Source: {page_title} ({current_url})\n"
            meta = dict(doc.metadata)
            meta["line_start"] = idx * 15 + 1
            chunks_output.append({
                "chunk_index": idx,
                "content": f"{header}{doc.page_content}",
                "metadata": meta
            })

        return chunks_output

    @staticmethod
    def extract_youtube_video_id(url: str) -> str:
        """Validates YouTube URL scheme/domain and extracts the 11-char video ID."""
        from urllib.parse import urlparse, parse_qs

        parsed_yt = urlparse((url or "").strip())
        if parsed_yt.scheme.lower() not in ("http", "https"):
            raise ValueError(f"Invalid YouTube URL scheme: {parsed_yt.scheme or 'none'}")

        host = (parsed_yt.hostname or "").lower()
        if not any(host == d or host.endswith(f".{d}") for d in ("youtube.com", "youtu.be")):
            raise ValueError(f"Invalid YouTube domain: {host}")

        video_id = None
        if host == "youtu.be" or host.endswith(".youtu.be"):
            seg = parsed_yt.path.strip("/").split("/")[0]
            if re.fullmatch(r"[0-9A-Za-z_-]{11}", seg):
                video_id = seg
        else:
            qs_v = parse_qs(parsed_yt.query).get("v", [])
            if qs_v and re.fullmatch(r"[0-9A-Za-z_-]{11}", qs_v[0]):
                video_id = qs_v[0]
            else:
                path_match = re.match(r"^/(?:shorts|embed|live|v)/([0-9A-Za-z_-]{11})(?:[/?#]|$)", parsed_yt.path)
                if path_match:
                    video_id = path_match.group(1)

        if not video_id:
            raise ValueError(f"Could not extract YouTube video ID from URL: {url}")
        return video_id

    @classmethod
    def parse_youtube(cls, url: str, custom_title: Optional[str] = None) -> List[Dict[str, Any]]:
        """Extracts transcript from YouTube URL into timestamped LangChain Documents."""
        from youtube_transcript_api import YouTubeTranscriptApi

        video_id = cls.extract_youtube_video_id(url)

        # Support both youtube-transcript-api v0.6.x and v1.x
        preferred_langs = ['en', 'en-US', 'en-GB', 'es', 'fr', 'de']
        if hasattr(YouTubeTranscriptApi, "get_transcript"):
            try:
                transcript_list = YouTubeTranscriptApi.get_transcript(video_id)
            except Exception:
                transcripts = YouTubeTranscriptApi.list_transcripts(video_id)
                try:
                    transcript = transcripts.find_transcript(preferred_langs)
                except Exception:
                    transcript = next(iter(transcripts))
                transcript_list = transcript.fetch()
        else:
            from youtube_transcript_api._errors import NoTranscriptFound
            api = YouTubeTranscriptApi()
            try:
                fetched = api.fetch(video_id, languages=preferred_langs)
            except NoTranscriptFound:
                available = api.list(video_id)
                fetched = next(iter(available)).fetch()
            transcript_list = [{"start": s.start, "text": s.text} for s in fetched]

        title = custom_title or f"YouTube Video: {video_id}"
        
        full_text_parts = []
        for entry in transcript_list:
            start_sec = int(entry.get("start", 0))
            minutes = start_sec // 60
            seconds = start_sec % 60
            timestamp = f"[{minutes:02d}:{seconds:02d}]"
            full_text_parts.append(f"{timestamp} {entry.get('text', '')}")

        aggregated_text = "\n".join(full_text_parts)
        lc_doc = LCDocument(
            page_content=aggregated_text,
            metadata={
                "url": url,
                "video_id": video_id,
                "title": title,
                "file_path": url
            }
        )

        splitter = cls.get_splitter()
        split_docs = splitter.split_documents([lc_doc])

        chunks_output: List[Dict[str, Any]] = []
        for idx, doc in enumerate(split_docs):
            header = f"# Video Transcript: {title} ({url})\n"
            chunks_output.append({
                "chunk_index": idx,
                "content": f"{header}{doc.page_content}",
                "metadata": doc.metadata
            })

        return chunks_output

    @classmethod
    def parse_text(cls, text: str, title: str) -> List[Dict[str, Any]]:
        """Parses raw text/markdown into LangChain Documents with line mapping."""
        clean_text = text.strip()
        lines = clean_text.splitlines()

        lc_doc = LCDocument(
            page_content=clean_text,
            metadata={
                "title": title,
                "file_path": title,
                "total_lines": len(lines)
            }
        )

        splitter = cls.get_splitter()
        split_docs = splitter.split_documents([lc_doc])

        chunks_output: List[Dict[str, Any]] = []
        curr_pos = 0
        for idx, doc in enumerate(split_docs):
            found_idx = clean_text.find(doc.page_content[:50], curr_pos)
            if found_idx == -1:
                found_idx = curr_pos
            end_idx = found_idx + len(doc.page_content)
            curr_pos = max(0, found_idx)

            line_start = clean_text.count("\n", 0, found_idx) + 1
            line_end = clean_text.count("\n", 0, end_idx) + 1

            meta = dict(doc.metadata)
            meta["line_start"] = line_start
            meta["line_end"] = line_end

            chunks_output.append({
                "chunk_index": idx,
                "content": doc.page_content,
                "metadata": meta
            })

        return chunks_output
