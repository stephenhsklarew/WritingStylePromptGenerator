#!/usr/bin/env python3
"""
Writing Style Analyzer
Analyzes writing samples from local or Google Drive paths to generate personalized writing style prompts.
"""

import os
import sys
import json
import argparse
from pathlib import Path
from typing import List, Dict, Optional
from datetime import datetime
from dotenv import load_dotenv

load_dotenv()


class WritingStyleAnalyzer:
    def __init__(self, output_dir: str = None):
        """Initialize the analyzer with output directory"""
        self.output_dir = Path(output_dir) if output_dir else Path.cwd() / "output"
        self.output_dir.mkdir(exist_ok=True)

        # Initialize AI client
        self.provider = os.getenv('AI_PROVIDER', 'openai').lower()
        self.model = self._get_model()
        self._init_ai_client()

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
        """Read documents from Google Drive"""
        try:
            # Import Google Drive client from Blog Idea Generator
            sys.path.insert(0, str(Path(__file__).parent.parent / "Blog idea generator"))
            from google_drive_client import GoogleDriveClient
            from google_docs_client import GoogleDocsClient

            # Initialize clients
            drive_client = GoogleDriveClient(folder_id=folder_id)
            docs_client = GoogleDocsClient()

            # Get all documents
            print("Scanning Google Drive folder...")
            drive_docs = drive_client.get_documents_recursive()

            documents = []
            for doc in drive_docs:
                print(f"  → Reading: {doc['name']}")
                content = docs_client.get_plain_document_content(doc['id'])
                if content:
                    documents.append({
                        'name': doc['name'],
                        'path': f"https://docs.google.com/document/d/{doc['id']}/edit",
                        'content': content,
                        'size': len(content.split())
                    })

            print(f"✓ Read {len(documents)} documents from Google Drive")
            return documents

        except Exception as e:
            raise RuntimeError(f"Failed to read Google Drive documents: {e}")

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

        prompt = f"""Based on this detailed writing style analysis, create a comprehensive writing style prompt that can be used to train AI models to write in this style.

## ANALYSIS DATA

{json.dumps(analysis, indent=2)}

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

        # Save raw analysis data
        analysis_file = self.output_dir / f"analysis_data_{timestamp}.json"
        with open(analysis_file, 'w') as f:
            json.dump(analysis, f, indent=2)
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
        print(f"✓ Saved analysis: {analysis_md.name}")

        # Save style prompt
        prompt_file = self.output_dir / f"AI_WRITING_STYLE_PROMPT_{timestamp}.md"
        with open(prompt_file, 'w') as f:
            f.write(f"# AI Writing Style Prompt\n\n")
            f.write(f"**Generated:** {analysis['metadata']['analyzed_at']}\n")
            f.write(f"**Based on:** {analysis['metadata']['document_count']} documents (~{analysis['metadata']['total_words']:,} words)\n\n")
            f.write("---\n\n")
            f.write(style_prompt)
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
        print(f"✓ Saved index: {index_file.name}")

        print(f"\n✅ All outputs saved to: {self.output_dir}")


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
        '--output',
        type=str,
        help='Output directory for generated files (default: ./output)'
    )

    parser.add_argument(
        '--brand',
        type=str,
        help='Path to JSON file with brand voice information (optional)'
    )

    args = parser.parse_args()

    # Validate inputs
    if not args.local and not args.drive:
        parser.error("Must specify either --local or --drive")

    if args.local and args.drive:
        parser.error("Specify only one of --local or --drive")

    try:
        # Initialize analyzer
        analyzer = WritingStyleAnalyzer(output_dir=args.output)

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
        analyzer.save_outputs(analysis, style_prompt)

        print("\n🎉 Success! Your writing style analysis is complete.")
        print(f"\nNext steps:")
        print(f"1. Open the output directory: {analyzer.output_dir}")
        print(f"2. Read README.md for an overview")
        print(f"3. Use the AI_WRITING_STYLE_PROMPT_*.md file with your AI tool")

        return 0

    except Exception as e:
        print(f"\n❌ Error: {e}")
        import traceback
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
