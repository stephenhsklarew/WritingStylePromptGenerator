#!/usr/bin/env python3
"""
Writing Style Analyzer
Analyzes writing samples from local or Google Drive paths to generate personalized writing style prompts.
"""

import os
import sys
import json
import argparse
import re
from pathlib import Path
from typing import List, Dict, Optional, Any
from datetime import datetime
from dotenv import load_dotenv

load_dotenv()


class WritingStyleAnalyzer:
    def __init__(self, output_dir: str = None, speaker_name: Optional[str] = None):
        """Initialize the analyzer with output directory"""
        self.output_dir = Path(output_dir) if output_dir else Path.cwd() / "output"
        self.output_dir.mkdir(parents=True, exist_ok=True)

        # Initialize AI client
        self.provider = os.getenv('AI_PROVIDER', 'openai').lower()
        self.model = self._get_model()
        self._init_ai_client()

        self.speaker_name = speaker_name.strip() if speaker_name else None

        print(f"✓ Initialized with {self.provider}/{self.model}")
        print(f"✓ Output directory: {self.output_dir}")

    def _get_model(self) -> str:
        """Get the AI model to use"""
        default_models = {
            'anthropic': 'claude-3-5-sonnet-20241022',
            'openai': 'gpt-4o',
            'google': 'gemini-1.5-pro'
        }
        return os.getenv('AI_MODEL', default_models.get(self.provider, 'gpt-4o'))

    def _init_ai_client(self):
        """Initialize the appropriate AI client"""
        if self.provider == 'anthropic':
            from anthropic import Anthropic
            api_key = os.getenv('ANTHROPIC_API_KEY')
            if not api_key:
                raise ValueError("ANTHROPIC_API_KEY not found in .env file")
            self.client = Anthropic(api_key=api_key)

        elif self.provider == 'openai':
            from openai import OpenAI
            api_key = os.getenv('OPENAI_API_KEY')
            if not api_key:
                raise ValueError("OPENAI_API_KEY not found in .env file")
            self.client = OpenAI(api_key=api_key)

        elif self.provider == 'google':
            import google.generativeai as genai
            api_key = os.getenv('GOOGLE_API_KEY')
            if not api_key:
                raise ValueError("GOOGLE_API_KEY not found in .env file")
            genai.configure(api_key=api_key)
            self.client = genai.GenerativeModel(self.model)

        else:
            raise ValueError(f"Unsupported AI provider: {self.provider}")

    def read_local_documents(self, path: str, extensions: List[str] = None) -> List[Dict]:
        """Read documents from local filesystem"""
        if extensions is None:
            extensions = ['.txt', '.md', '.doc', '.docx', '.pdf']

        path_obj = Path(path)
        documents = []

        if path_obj.is_file():
            # Single file
            content = self._read_local_file(path_obj)
            if content:
                documents.append({
                    'name': path_obj.name,
                    'path': str(path_obj),
                    'content': content,
                    'size': len(content.split())
                })
        elif path_obj.is_dir():
            # Directory - scan recursively
            for ext in extensions:
                for file_path in path_obj.rglob(f"*{ext}"):
                    content = self._read_local_file(file_path)
                    if content:
                        documents.append({
                            'name': file_path.name,
                            'path': str(file_path),
                            'content': content,
                            'size': len(content.split())
                        })
        else:
            raise ValueError(f"Path does not exist: {path}")

        print(f"✓ Read {len(documents)} documents from local path")
        return documents

    def read_url_documents(self, urls: List[str]) -> List[Dict]:
        """Fetch and extract article content from public URLs."""
        try:
            import requests
            import trafilatura
        except ImportError as exc:
            raise RuntimeError(
                "requests and trafilatura are not installed. Please run "
                "`pip install requests trafilatura` to enable --urls support."
            ) from exc

        documents = []
        for url in urls:
            print(f"  → Fetching: {url}")
            try:
                response = requests.get(url, timeout=30, headers={
                    "User-Agent": "Mozilla/5.0 (compatible; WritingStyleAnalyzer/1.0)"
                })
                response.raise_for_status()
            except Exception as e:
                print(f"    ⚠️ Failed to fetch {url}: {e}")
                continue

            html = response.text
            content = trafilatura.extract(html, include_comments=False, include_tables=False)
            if not content:
                print(f"    ⚠️ Could not extract article text from {url}")
                continue

            # Try to get a readable document name from trafilatura metadata
            metadata = trafilatura.extract_metadata(html)
            if metadata and metadata.title:
                name = metadata.title
            else:
                # Fall back to last meaningful URL segment
                name = url.rstrip("/").split("/")[-1] or url

            documents.append({
                "name": name,
                "path": url,
                "content": content,
                "size": len(content.split()),
            })
            print(f"    ✓ Extracted {len(content.split()):,} words: {name}")

        print(f"✓ Read {len(documents)} documents from URLs")
        return documents

    def _read_local_file(self, file_path: Path) -> Optional[str]:
        """Read content from a local file"""
        try:
            if file_path.suffix == '.pdf':
                # Handle PDF files
                try:
                    import PyPDF2
                    with open(file_path, 'rb') as f:
                        reader = PyPDF2.PdfReader(f)
                        text = []
                        for page in reader.pages:
                            text.append(page.extract_text())
                        return '\n'.join(text)
                except ImportError:
                    print(f"Warning: PyPDF2 not installed. Skipping {file_path.name}")
                    return None

            elif file_path.suffix in ['.doc', '.docx']:
                # Handle Word documents
                try:
                    import docx
                    doc = docx.Document(file_path)
                    return '\n'.join([para.text for para in doc.paragraphs])
                except ImportError:
                    print(f"Warning: python-docx not installed. Skipping {file_path.name}")
                    return None

            else:
                # Handle text files
                with open(file_path, 'r', encoding='utf-8') as f:
                    return f.read()

        except Exception as e:
            print(f"Warning: Could not read {file_path.name}: {e}")
            return None

    def read_google_drive_documents(self, folder_id: str) -> List[Dict]:
        """Read documents from Google Drive."""
        try:
            from googleapiclient.discovery import build
        except ImportError as exc:
            raise RuntimeError(
                "Google API client libraries are not installed. Please run "
                "`pip install -r requirements.txt` to enable --drive support."
            ) from exc

        try:
            creds = self._get_google_credentials()
        except Exception as exc:
            raise RuntimeError(f"Failed to authenticate with Google APIs: {exc}")

        drive_service = build("drive", "v3", credentials=creds, cache_discovery=False)
        docs_service = build("docs", "v1", credentials=creds, cache_discovery=False)

        print("Scanning Google Drive folder...")

        documents: List[Dict[str, Any]] = []
        visited_folders: set[str] = set()

        def walk_folder(current_folder_id: str) -> None:
            if current_folder_id in visited_folders:
                return
            visited_folders.add(current_folder_id)

            page_token = None
            query = f"'{current_folder_id}' in parents and trashed = false"

            while True:
                response = (
                    drive_service.files()
                    .list(
                        q=query,
                        fields="nextPageToken, files(id, name, mimeType)",
                        pageToken=page_token,
                    )
                    .execute()
                )

                for file in response.get("files", []):
                    file_id = file.get("id")
                    file_name = file.get("name", "Untitled")
                    mime_type = file.get("mimeType")

                    if mime_type == "application/vnd.google-apps.folder":
                        walk_folder(file_id)
                        continue

                    if mime_type != "application/vnd.google-apps.document":
                        continue  # Skip non-Google Doc files

                    print(f"  → Reading: {file_name}")
                    content = self._get_google_doc_content(docs_service, file_id)
                    if not content:
                        if self.speaker_name:
                            reason = f"Transcript lines for '{self.speaker_name}'"
                        else:
                            reason = "Transcript content"
                        print(f"    ⚠️ Skipping: no {reason} found")
                        continue

                    documents.append(
                        {
                            "name": file_name,
                            "path": f"https://docs.google.com/document/d/{file_id}/edit",
                            "content": content,
                            "size": len(content.split()),
                        }
                    )

                page_token = response.get("nextPageToken")
                if not page_token:
                    break

        walk_folder(folder_id)

        print(f"✓ Read {len(documents)} documents from Google Drive")
        return documents

    def _get_google_credentials(self):
        """Authenticate with Google APIs using OAuth credentials."""
        try:
            from google.auth.transport.requests import Request
            from google.oauth2.credentials import Credentials
            from google_auth_oauthlib.flow import InstalledAppFlow
        except ImportError as exc:
            raise RuntimeError(
                "Google auth libraries are not installed. Please run "
                "`pip install -r requirements.txt` to enable --drive support."
            ) from exc

        scopes = [
            "https://www.googleapis.com/auth/drive.readonly",
            "https://www.googleapis.com/auth/drive.file",
            "https://www.googleapis.com/auth/documents.readonly",
        ]

        creds = None
        token_path = Path("token.json")
        legacy_token_path = Path("token.pickle")

        if token_path.exists():
            creds = Credentials.from_authorized_user_file(token_path, scopes)
        elif legacy_token_path.exists():
            import pickle

            with open(legacy_token_path, "rb") as token_file:
                creds = pickle.load(token_file)

        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())

        if not creds or not creds.valid:
            credentials_path = Path("credentials.json")
            if not credentials_path.exists():
                raise FileNotFoundError(
                    "credentials.json not found. Follow the README Google Drive setup "
                    "steps to download your OAuth client credentials."
                )

            flow = InstalledAppFlow.from_client_secrets_file(str(credentials_path), scopes)
            creds = flow.run_local_server(port=0)

        # Persist refreshed credentials for future runs (prefer token.json format)
        try:
            token_path.write_text(creds.to_json())
        except Exception:
            pass

        return creds

    def _get_google_doc_content(self, docs_service, document_id: str) -> str:
        """Fetch plain text content from a Google Doc.

        Gemini meeting-notes documents use the Google Docs *tabs* feature:
        the summary lives in the first tab while the verbatim transcript is
        in a separate tab typically named "Transcript".  We request all tabs
        via ``includeTabsContent=true`` and look for the transcript tab first.
        If the document has no tabs (or no transcript tab), we fall back to
        the main body.
        """
        debug = os.getenv("DEBUG_TRANSCRIPT", "").lower() in ("1", "true", "yes")

        document = (
            docs_service.documents()
            .get(documentId=document_id, includeTabsContent=True)
            .execute()
        )

        # --- Try to find a "Transcript" tab ---
        tabs = document.get("tabs", [])
        transcript_body = None

        def _search_tabs(tab_list: List[Dict]) -> Optional[Dict]:
            """Recursively search tabs (and child tabs) for one named 'Transcript'."""
            for tab in tab_list:
                tab_props = tab.get("tabProperties", {})
                title = tab_props.get("title", "")
                if debug:
                    print(f"    [DEBUG] Found tab: {title!r}")
                if "transcript" in title.lower():
                    return tab.get("documentTab", {}).get("body", {})
                # Check nested child tabs
                child_result = _search_tabs(tab.get("childTabs", []))
                if child_result is not None:
                    return child_result
            return None

        if tabs:
            transcript_body = _search_tabs(tabs)

        if transcript_body:
            if debug:
                print("    [DEBUG] Using content from 'Transcript' tab")
            content = self._extract_transcript_text(transcript_body.get("content", []))
        else:
            # Fallback: use the main document body (first tab / legacy)
            if debug:
                print("    [DEBUG] No 'Transcript' tab found — using main body")
            body = document.get("body", {})
            content = self._extract_transcript_text(body.get("content", []))

        return content.strip()

    def _extract_structural_text(self, elements: List[Dict[str, Any]]) -> str:
        """Recursively extract text from Google Docs structural elements.

        Table cells are separated by a tab character within each row so that
        downstream transcript parsing can distinguish cell boundaries.
        """
        text_parts: List[str] = []

        for value in elements:
            if "paragraph" in value:
                for elem in value["paragraph"].get("elements", []):
                    text_run = elem.get("textRun")
                    if text_run and text_run.get("content"):
                        text_parts.append(text_run["content"])
            elif "table" in value:
                for row in value["table"].get("tableRows", []):
                    cells = row.get("tableCells", [])
                    cell_texts = [
                        self._extract_structural_text(cell.get("content", [])).strip()
                        for cell in cells
                    ]
                    text_parts.append("\t".join(cell_texts) + "\n")
            elif "sectionBreak" in value:
                text_parts.append("\n")

        return "".join(text_parts)

    def _extract_transcript_text(self, elements: List[Dict[str, Any]]) -> str:
        """Extract text from a Google Doc, optionally filtered by speaker.

        Supports two document formats:

        1. **Transcript-style** – contains a "Transcript" heading with
           speaker-labelled lines (table rows, ``Speaker: text``, etc.).
        2. **Summary-style** (Gemini meeting notes) – no transcript heading;
           the document contains AI-generated summaries that *mention* the
           speaker by name.  In this mode every paragraph that references
           the speaker is included.
        """

        full_text = self._extract_structural_text(elements)
        if not full_text:
            return ""

        debug = os.getenv("DEBUG_TRANSCRIPT", "").lower() in ("1", "true", "yes")

        lines = [ln.strip() for ln in full_text.splitlines()]
        speaker = self.speaker_name
        speaker_lower = speaker.lower() if speaker else None

        # --- Try to locate a "Transcript" section ---
        start_idx = None
        for idx, line in enumerate(lines):
            if "transcript" in line.lower():
                start_idx = idx + 1
                break

        if start_idx is not None:
            # ---- Transcript-style document ----
            end_markers = [
                "notes",
                "note",
                "action items",
                "action-item",
                "summary",
                "highlights",
                "resources",
            ]

            end_idx = len(lines)
            for idx in range(start_idx, len(lines)):
                lower = lines[idx].lower()
                if any(lower.startswith(marker) for marker in end_markers):
                    end_idx = idx
                    break

            working_lines = [ln for ln in lines[start_idx:end_idx] if ln]
            result = self._parse_transcript_lines(working_lines, speaker, speaker_lower, debug)
            if result:
                return result
            # Fall through to summary mode if transcript section yielded nothing

        # ---- Summary-style document (e.g. Gemini meeting notes) ----
        if debug:
            if start_idx is None:
                print("    [DEBUG] No 'Transcript' heading found — using summary mode")
            else:
                print("    [DEBUG] Transcript section empty — falling back to summary mode")

        # Skip boilerplate lines (Gemini UI chrome, short labels, icons)
        skip_patterns = [
            "visit the help center",
            "you should review gemini",
            "please provide feedback",
            "get tips and learn",
            "suggested next steps",
            "details weren't produced",
            "no suggested next steps",
        ]

        collected: List[str] = []
        for line in lines:
            if not line or len(line) < 20:
                continue
            lower = line.lower()
            if any(pat in lower for pat in skip_patterns):
                continue
            # Skip lines that are just unicode icons / labels
            if all(ord(c) > 0xE000 or c.isspace() for c in line):
                continue

            if speaker_lower:
                # Include paragraphs that mention the speaker
                if speaker_lower in lower:
                    collected.append(line)
                    if debug:
                        print(f"    [DEBUG] matched: {line[:80]}...")
            else:
                collected.append(line)

        if debug:
            print(f"    [DEBUG] Collected {len(collected)} paragraphs (summary mode) for speaker '{speaker}'")

        if speaker_lower and not collected:
            return ""

        return "\n".join(collected)

    def _parse_transcript_lines(
        self,
        working_lines: List[str],
        speaker: Optional[str],
        speaker_lower: Optional[str],
        debug: bool,
    ) -> str:
        """Parse speaker-labelled transcript lines.

        Returns the joined text for the target speaker, or all text if no
        speaker filter is set.  Returns an empty string when nothing matches.
        """
        if not working_lines:
            return ""

        collected: List[str] = []
        pending_speaker = False
        bullet_chars = "•*-–—\u2022\u25CF"
        bullet_class = re.escape(bullet_chars)

        for raw_line in working_lines:
            if debug:
                print(f"    [DEBUG] raw: {raw_line!r}")

            # --- Handle tab-separated table rows (e.g. "Speaker\tText") ---
            if "\t" in raw_line:
                parts = [p.strip() for p in raw_line.split("\t") if p.strip()]
                if speaker_lower and parts:
                    for i, part in enumerate(parts):
                        cell_clean = re.sub(
                            rf"^[\s{bullet_class}]+", "", part
                        ).strip("\u200b\ufeff \t")
                        if cell_clean.lower() == speaker_lower:
                            content_cells = [
                                p.strip() for p in parts[i + 1:] if p.strip()
                            ]
                            if content_cells:
                                collected.append(" ".join(content_cells))
                            else:
                                pending_speaker = True
                            break
                elif not speaker_lower:
                    collected.append(" ".join(parts))
                continue

            cleaned = re.sub(rf"^[\s{bullet_class}]+", "", raw_line).strip("\u200b\ufeff \t")
            if not cleaned:
                continue

            if speaker_lower:
                match = re.match(
                    rf"^(?P<name>{re.escape(speaker)})\s*[:\-–—]\s*(?P<content>.+)$",
                    cleaned,
                    re.IGNORECASE,
                )
                if match:
                    content = match.group("content").strip()
                    if content:
                        collected.append(content)
                    pending_speaker = False
                    continue

                if cleaned.lower() == speaker_lower:
                    pending_speaker = True
                    continue

                if pending_speaker:
                    collected.append(cleaned)
                    pending_speaker = False
            else:
                collected.append(cleaned)

        if debug:
            print(f"    [DEBUG] Collected {len(collected)} lines (transcript mode) for speaker '{speaker}'")

        if speaker_lower and not collected:
            return ""

        return "\n".join(collected)

    def upload_outputs_to_drive(self, file_paths: List[Path], folder_id: str) -> None:
        """Upload generated files to a Google Drive folder."""
        if not file_paths:
            print("No files to upload to Google Drive.")
            return

        try:
            from googleapiclient.discovery import build
            from googleapiclient.http import MediaFileUpload
        except ImportError as exc:
            raise RuntimeError(
                "Google API client libraries are not installed. Please run "
                "`pip install -r requirements.txt` to enable Google Drive upload support."
            ) from exc

        creds = self._get_google_credentials()
        drive_service = build("drive", "v3", credentials=creds, cache_discovery=False)

        import mimetypes

        def _guess_mime_type(path: Path) -> str:
            mime, _ = mimetypes.guess_type(path.name)
            if mime:
                return mime
            if path.suffix.lower() in {'.md', '.markdown'}:
                return "text/markdown"
            if path.suffix.lower() == '.json':
                return "application/json"
            return "application/octet-stream"

        print(f"\nUploading outputs to Google Drive folder {folder_id}...")

        for path in file_paths:
            if not path.exists():
                print(f"  ⚠️ Skipping missing file: {path}")
                continue

            mime_type = _guess_mime_type(path)
            media = MediaFileUpload(str(path), mimetype=mime_type, resumable=False)
            metadata = {"name": path.name, "parents": [folder_id]}

            try:
                drive_service.files().create(body=metadata, media_body=media, fields="id").execute()
                print(f"  ✓ Uploaded: {path.name}")
            except Exception as exc:
                print(f"  ❌ Failed to upload {path.name}: {exc}")

        print("Done uploading to Google Drive.")

    def analyze_writing_style(self, documents: List[Dict], brand_info: Dict = None) -> Dict:
        """Analyze writing style from documents using AI"""
        print(f"\nAnalyzing {len(documents)} documents...")

        # Prepare documents for analysis
        total_words = sum(doc['size'] for doc in documents)
        print(f"Total content: ~{total_words:,} words")

        # Create analysis prompt
        prompt = self._create_analysis_prompt(documents, brand_info)

        # Call AI to analyze
        print(f"Calling {self.provider}/{self.model} for analysis...")
        analysis = self._call_ai(prompt)

        # Parse and structure the analysis
        result = {
            'metadata': {
                'analyzed_at': datetime.now().isoformat(),
                'document_count': len(documents),
                'total_words': total_words,
                'ai_provider': self.provider,
                'ai_model': self.model
            },
            'documents': documents,
            'analysis': analysis
        }

        print("✓ Analysis complete")
        return result

    def _create_analysis_prompt(self, documents: List[Dict], brand_info: Dict = None) -> str:
        """Create the prompt for AI analysis"""
        # Prepare document summaries
        doc_summaries = []
        for i, doc in enumerate(documents, 1):
            # Truncate content if too long
            content = doc['content']
            if len(content) > 10000:
                content = content[:10000] + f"\n\n[... truncated, total {doc['size']} words]"

            doc_summaries.append(f"""
## Document {i}: {doc['name']}
**Word Count:** {doc['size']:,}

{content}

---
""")

        brand_section = ""
        if brand_info:
            brand_section = f"""
## BRAND INFORMATION PROVIDED

{json.dumps(brand_info, indent=2)}

Please integrate this brand information into your analysis where relevant.

---
"""

        prompt = f"""You are a writing style analyst. Analyze the following documents to understand the author's unique writing style, voice, tone, and patterns.

{brand_section}

## DOCUMENTS TO ANALYZE

{''.join(doc_summaries)}

---

## YOUR TASK

Provide a comprehensive analysis with these sections:

### 1. OPENING HOOK STRATEGIES
Analyze how articles begin. What techniques grab attention? Provide specific examples.

### 2. STRUCTURAL PATTERNS
How are pieces organized? Common structures? (intro, body, conclusion patterns)

### 3. PARAGRAPH & SENTENCE RHYTHM
- Average paragraph length
- Average sentence length
- Variation patterns
- Strategic use of short vs long

### 4. VOCABULARY & TONE
- Technical vs accessible balance
- Industry jargon usage
- Tone indicators (authority, empathy, urgency)
- Signature words and phrases

### 5. RHETORICAL DEVICES
- Analogies and metaphors
- Questions and answers
- Lists and frameworks
- Contrasts and comparisons

### 6. EXAMPLES & EVIDENCE
How are examples integrated? Case studies? Data? Stories?

### 7. TRANSITIONS
How does the writing flow between ideas and sections?

### 8. CLOSING STRATEGIES
How do pieces conclude? Calls to action? Summary? Invitations?

### 9. UNIQUE STYLISTIC ELEMENTS
What makes this voice distinctive? Signature moves? Recurring patterns?

### 10. WRITING DNA
Synthesize the core essence of this writing style in 2-3 paragraphs.

For each section, provide:
- Clear patterns identified
- Specific examples (actual quotes)
- Statistical measures where relevant (word counts, frequencies)
- Actionable guidelines for replication

Be thorough and specific. This analysis will be used to create a writing style guide."""

        return prompt

    def _call_ai(self, prompt: str) -> str:
        """Call the AI provider with the prompt"""
        try:
            if self.provider == 'anthropic':
                message = self.client.messages.create(
                    model=self.model,
                    max_tokens=8000,
                    messages=[{"role": "user", "content": prompt}]
                )
                return message.content[0].text

            elif self.provider == 'openai':
                response = self.client.chat.completions.create(
                    model=self.model,
                    messages=[{"role": "user", "content": prompt}],
                    max_tokens=8000,
                    temperature=0.7
                )
                return response.choices[0].message.content

            elif self.provider == 'google':
                response = self.client.generate_content(prompt)
                return response.text

            else:
                raise ValueError(f"Unsupported provider: {self.provider}")

        except Exception as e:
            raise RuntimeError(f"AI analysis failed: {e}")

    def generate_style_prompt(self, analysis: Dict) -> str:
        """Generate a writing style prompt from the analysis"""
        print("\nGenerating writing style prompt...")

        analysis_snapshot = {
            "metadata": analysis.get("metadata", {}),
            "documents": [
                {
                    "name": doc.get("name"),
                    "path": doc.get("path"),
                    "word_count": doc.get("size"),
                }
                for doc in analysis.get("documents", [])
            ],
            "analysis_summary": analysis.get("analysis", ""),
        }

        prompt = f"""Based on this detailed writing style analysis, create a comprehensive writing style prompt that can be used to train AI models to write in this style.

## ANALYSIS DATA

{json.dumps(analysis_snapshot, indent=2)}

---

## YOUR TASK

Create a robust, comprehensive writing style guide that includes:

1. **VOICE & TONE PROFILE**
   - Core personality characteristics
   - Tonal balance and distribution
   - Audience and purpose

2. **STRUCTURAL TEMPLATES**
   - Article organization patterns
   - Opening hook strategies with examples
   - Body structure options
   - Closing strategies

3. **WRITING MECHANICS**
   - Paragraph rhythm guidelines
   - Sentence structure patterns
   - Vocabulary level and balance
   - Technical vs accessible language

4. **SIGNATURE TECHNIQUES**
   - Unique stylistic elements
   - Rhetorical devices
   - Transition methods
   - Example integration

5. **DO'S AND DON'TS**
   - What to always do
   - What to never do
   - Common pitfalls to avoid

6. **QUALITY CHECKLIST**
   - Content quality checks
   - Stylistic quality checks
   - Consistency verification

7. **PRACTICAL TEMPLATES**
   - 3-5 article structure templates
   - Opening hook templates
   - Transition phrases
   - Closing formulas

Format this as a comprehensive markdown document that someone can copy-paste into an AI tool like ChatGPT or Claude to replicate this writing style.

Make it actionable, specific, and filled with examples from the analysis."""

        style_prompt = self._call_ai(prompt)
        print("✓ Style prompt generated")
        return style_prompt

    def save_outputs(self, analysis: Dict, style_prompt: str):
        """Save all outputs to files"""
        print("\nSaving outputs...")
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

        generated_files: List[Path] = []

        # Save raw analysis data
        analysis_file = self.output_dir / f"analysis_data_{timestamp}.json"
        with open(analysis_file, 'w') as f:
            json.dump(analysis, f, indent=2)
        generated_files.append(analysis_file)
        print(f"✓ Saved analysis data: {analysis_file.name}")

        # Save analysis markdown
        analysis_md = self.output_dir / f"WRITING_STYLE_ANALYSIS_{timestamp}.md"
        with open(analysis_md, 'w') as f:
            f.write(f"# Writing Style Analysis\n\n")
            f.write(f"**Generated:** {analysis['metadata']['analyzed_at']}\n")
            f.write(f"**Documents Analyzed:** {analysis['metadata']['document_count']}\n")
            f.write(f"**Total Words:** {analysis['metadata']['total_words']:,}\n\n")
            f.write("---\n\n")
            f.write(analysis['analysis'])
        generated_files.append(analysis_md)
        print(f"✓ Saved analysis: {analysis_md.name}")

        # Save style prompt
        prompt_file = self.output_dir / f"AI_WRITING_STYLE_PROMPT_{timestamp}.md"
        with open(prompt_file, 'w') as f:
            f.write(f"# AI Writing Style Prompt\n\n")
            f.write(f"**Generated:** {analysis['metadata']['analyzed_at']}\n")
            f.write(f"**Based on:** {analysis['metadata']['document_count']} documents (~{analysis['metadata']['total_words']:,} words)\n\n")
            f.write("---\n\n")
            f.write(style_prompt)
        generated_files.append(prompt_file)
        print(f"✓ Saved style prompt: {prompt_file.name}")

        # Create index file
        index_file = self.output_dir / "README.md"
        with open(index_file, 'w') as f:
            f.write(f"# Writing Style Analysis Output\n\n")
            f.write(f"**Generated:** {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n")
            f.write(f"## Analysis Summary\n\n")
            f.write(f"- **Documents Analyzed:** {analysis['metadata']['document_count']}\n")
            f.write(f"- **Total Words:** {analysis['metadata']['total_words']:,}\n")
            f.write(f"- **AI Provider:** {analysis['metadata']['ai_provider']}/{analysis['metadata']['ai_model']}\n\n")
            f.write(f"## Files Generated\n\n")
            f.write(f"1. **{prompt_file.name}** - Main writing style prompt for AI tools (START HERE)\n")
            f.write(f"2. **{analysis_md.name}** - Detailed writing style analysis\n")
            f.write(f"3. **{analysis_file.name}** - Raw analysis data (JSON)\n\n")
            f.write(f"## Documents Analyzed\n\n")
            for doc in analysis['documents']:
                f.write(f"- **{doc['name']}** ({doc['size']:,} words)\n")
            f.write(f"\n## How to Use\n\n")
            f.write(f"Copy the contents of `{prompt_file.name}` and paste it into your AI tool (ChatGPT, Claude, etc.) before asking it to write content.\n")
        generated_files.append(index_file)
        print(f"✓ Saved index: {index_file.name}")

        print(f"\n✅ All outputs saved to: {self.output_dir}")

        return generated_files


def main():
    parser = argparse.ArgumentParser(
        description="Analyze writing style and generate AI prompts",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Analyze local documents
  python writing_style_analyzer.py --local ~/Documents/Articles

  # Analyze Google Drive folder
  python writing_style_analyzer.py --drive 1A9zj-FOfDEg3nKhpjoTHeOjVf2x6I_Hv

  # Specify output directory
  python writing_style_analyzer.py --local ~/Documents/Articles --output ~/Desktop/analysis

  # Analyze public URLs
  python writing_style_analyzer.py --urls https://example.com/article1 https://example.com/article2

  # Include brand information
  python writing_style_analyzer.py --local ~/Documents/Articles --brand brand_info.json
"""
    )

    parser.add_argument(
        '--local',
        type=str,
        help='Path to local directory or file containing writing samples'
    )

    parser.add_argument(
        '--drive',
        type=str,
        help='Google Drive folder ID containing writing samples'
    )

    parser.add_argument(
        '--urls',
        nargs='+',
        help='One or more public URLs to fetch as writing samples'
    )

    parser.add_argument(
        '--drive-output',
        type=str,
        default=os.getenv('DRIVE_OUTPUT_FOLDER'),
        help='Google Drive folder ID to upload generated outputs (default: DRIVE_OUTPUT_FOLDER env var)'
    )

    parser.add_argument(
        '--output',
        type=str,
        help='Output directory for generated files (default: ./output)'
    )

    parser.add_argument(
        '--speaker',
        type=str,
        help='Name of the speaker to focus on within the transcript section (optional)'
    )

    parser.add_argument(
        '--brand',
        type=str,
        help='Path to JSON file with brand voice information (optional)'
    )

    args = parser.parse_args()

    # Validate inputs
    source_count = sum(1 for src in [args.local, args.drive, args.urls] if src)
    if source_count == 0:
        parser.error("Must specify one of --local, --drive, or --urls")
    if source_count > 1:
        parser.error("Specify only one of --local, --drive, or --urls")

    try:
        # Initialize analyzer
        analyzer = WritingStyleAnalyzer(output_dir=args.output, speaker_name=args.speaker)

        # Read brand information if provided
        brand_info = None
        if args.brand:
            with open(args.brand, 'r') as f:
                brand_info = json.load(f)
            print(f"✓ Loaded brand information from {args.brand}")

        # Read documents
        if args.local:
            print(f"\nReading documents from local path: {args.local}")
            documents = analyzer.read_local_documents(args.local)
        elif args.urls:
            print(f"\nFetching documents from {len(args.urls)} URLs...")
            documents = analyzer.read_url_documents(args.urls)
        else:
            print(f"\nReading documents from Google Drive folder: {args.drive}")
            documents = analyzer.read_google_drive_documents(args.drive)

        if not documents:
            print("❌ No documents found to analyze")
            return 1

        # Analyze writing style
        analysis = analyzer.analyze_writing_style(documents, brand_info)

        # Generate style prompt
        style_prompt = analyzer.generate_style_prompt(analysis)

        # Save outputs
        generated_files = analyzer.save_outputs(analysis, style_prompt)

        if args.drive_output:
            analyzer.upload_outputs_to_drive(generated_files, args.drive_output)

        print("\n🎉 Success! Your writing style analysis is complete.")
        print(f"\nNext steps:")
        print(f"1. Open the output directory: {analyzer.output_dir}")
        print(f"2. Read README.md for an overview")
        print(f"3. Use the AI_WRITING_STYLE_PROMPT_*.md file with your AI tool")

        if args.drive_output:
            print(f"4. Uploaded outputs are also available in Drive folder: {args.drive_output}")

        return 0

    except Exception as e:
        print(f"\n❌ Error: {e}")
        import traceback
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
