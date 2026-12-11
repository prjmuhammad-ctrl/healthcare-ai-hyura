"""
Healthcare AI OS - OCR Pipeline
PaddleOCR (primary) + Tesseract (fallback) for medical document extraction
"""

import io
import os
import re
import tempfile
from pathlib import Path
from typing import Optional

from loguru import logger

from backend.core.config import settings


class OCRPipeline:
    """
    Multi-engine OCR pipeline for medical documents.
    PaddleOCR handles Indonesian text and complex layouts.
    Tesseract is the fallback for simpler documents.
    """

    def __init__(self):
        self._paddle_ocr = None
        self._ocr_engines_initialized = False
        self._tesseract_available = False
        self._pdf2image_available = False
        self._pdfplumber_available = False
        self._initialized = False

    def _lazy_init(self):
        """Lazy initialization - check lightweight PDF helpers first."""
        if self._initialized:
            return

        # Try pdf2image
        try:
            import pdf2image
            self._pdf2image_available = True
        except ImportError:
            logger.warning("pdf2image not available")

        # Try pdfplumber (for text-layer PDFs)
        try:
            import pdfplumber
            self._pdfplumber_available = True
        except ImportError:
            logger.warning("pdfplumber not available")

        self._initialized = True

    def _lazy_init_ocr_engines(self):
        """Lazy initialization of heavy OCR engines only when image OCR is needed."""
        if self._ocr_engines_initialized:
            return

        # Try PaddleOCR
        try:
            from paddleocr import PaddleOCR
            self._paddle_ocr = PaddleOCR(
                use_angle_cls=True,
                lang="id",
                use_gpu=settings.ocr_gpu,
                show_log=False,
            )
            logger.info("PaddleOCR initialized successfully")
        except ImportError:
            logger.warning("PaddleOCR not available, will use Tesseract fallback")
        except Exception as e:
            logger.warning(f"PaddleOCR init failed: {e}")

        # Try Tesseract
        try:
            import pytesseract
            pytesseract.get_tesseract_version()
            self._tesseract_available = True
            logger.info("Tesseract available")
        except Exception:
            logger.warning("Tesseract not available")

        self._ocr_engines_initialized = True

    def extract_text_from_file(self, file_path: str) -> str:
        """
        Main entry point. Auto-detects file type and extracts text.
        Returns clean text string.
        """
        self._lazy_init()
        path = Path(file_path)
        ext = path.suffix.lower()

        logger.info(f"Extracting text from: {path.name} ({ext})")

        try:
            if ext == ".pdf":
                return self._extract_from_pdf(file_path)
            elif ext in [".jpg", ".jpeg", ".png", ".bmp", ".tiff", ".tif"]:
                return self._extract_from_image(file_path)
            elif ext == ".docx":
                return self._extract_from_docx(file_path)
            elif ext == ".txt":
                return path.read_text(encoding="utf-8", errors="ignore")
            else:
                logger.warning(f"Unsupported file type: {ext}, attempting text read")
                return path.read_text(encoding="utf-8", errors="ignore")
        except Exception as e:
            logger.error(f"OCR extraction failed for {file_path}: {e}")
            return ""

    def _extract_from_pdf(self, file_path: str) -> str:
        """
        Smart PDF extraction:
        1. Try text layer first (pdfplumber) - fast, high quality
        2. If minimal text found, fall back to OCR (scan PDF)
        """
        text = ""

        # Step 1: Try text layer extraction
        if self._pdfplumber_available:
            text = self._extract_pdf_text_layer(file_path)
            if len(text.strip()) > 100:
                logger.info("PDF text layer extraction successful")
                return text

        # Step 2: Convert to images and run OCR (scan PDF)
        logger.info("Text layer insufficient, running OCR on PDF pages")
        return self._ocr_pdf_pages(file_path)

    def _extract_pdf_text_layer(self, file_path: str) -> str:
        """Extract text from PDF text layer using pdfplumber."""
        try:
            import pdfplumber
            texts = []
            with pdfplumber.open(file_path) as pdf:
                for i, page in enumerate(pdf.pages):
                    page_text = page.extract_text()
                    if page_text:
                        texts.append(f"[Halaman {i+1}]\n{page_text}")
            return "\n\n".join(texts)
        except Exception as e:
            logger.warning(f"pdfplumber extraction failed: {e}")
            return ""

    def _ocr_pdf_pages(self, file_path: str) -> str:
        """Convert PDF pages to images and run OCR."""
        if not self._pdf2image_available:
            logger.error("pdf2image not available for scan PDF processing")
            return ""

        try:
            from pdf2image import convert_from_path
            images = convert_from_path(file_path, dpi=200, fmt="png")
            texts = []
            for i, image in enumerate(images):
                logger.info(f"OCR processing page {i+1}/{len(images)}")
                with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
                    image.save(tmp.name, "PNG")
                    page_text = self._extract_from_image(tmp.name)
                    os.unlink(tmp.name)
                    if page_text:
                        texts.append(f"[Halaman {i+1}]\n{page_text}")
            return "\n\n".join(texts)
        except Exception as e:
            logger.error(f"PDF OCR failed: {e}")
            return ""

    def _extract_from_image(self, file_path: str) -> str:
        """Extract text from image using PaddleOCR or Tesseract."""
        self._lazy_init_ocr_engines()
        # Try PaddleOCR first
        if self._paddle_ocr is not None:
            try:
                result = self._paddle_ocr.ocr(file_path, cls=True)
                if result and result[0]:
                    lines = []
                    for line in result[0]:
                        if line and len(line) >= 2:
                            text = line[1][0]
                            confidence = line[1][1]
                            if confidence > 0.5:
                                lines.append(text)
                    return "\n".join(lines)
            except Exception as e:
                logger.warning(f"PaddleOCR failed: {e}, trying Tesseract")

        # Fallback to Tesseract
        if self._tesseract_available:
            try:
                import pytesseract
                from PIL import Image
                img = Image.open(file_path)
                text = pytesseract.image_to_string(
                    img,
                    lang="ind+eng",
                    config="--oem 3 --psm 6",
                )
                return text
            except Exception as e:
                logger.error(f"Tesseract failed: {e}")

        logger.error("All OCR engines failed")
        return ""

    def _extract_from_docx(self, file_path: str) -> str:
        """Extract text from DOCX files."""
        try:
            from docx import Document
            doc = Document(file_path)
            paragraphs = [p.text for p in doc.paragraphs if p.text.strip()]
            # Also extract tables
            for table in doc.tables:
                for row in table.rows:
                    cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
                    if cells:
                        paragraphs.append(" | ".join(cells))
            return "\n".join(paragraphs)
        except Exception as e:
            logger.error(f"DOCX extraction failed: {e}")
            return ""


class DocumentCleaner:
    """
    Clean and normalize OCR output for medical text.
    Handles common OCR artifacts and Indonesian medical abbreviations.
    """

    MEDICAL_ABBREVIATIONS = {
        r"\bDM\b": "Diabetes Mellitus",
        r"\bHT\b": "Hipertensi",
        r"\bHD\b": "Hemodialisis",
        r"\bCHF\b": "Congestive Heart Failure",
        r"\bCAD\b": "Coronary Artery Disease",
        r"\bAKI\b": "Acute Kidney Injury",
        r"\bCKD\b": "Chronic Kidney Disease",
        r"\bCOPD\b": "Chronic Obstructive Pulmonary Disease",
        r"\bDPJP\b": "Dokter Penanggung Jawab Pasien",
        r"\bCPPT\b": "Catatan Perkembangan Pasien Terintegrasi",
        r"\bBPJS\b": "Badan Penyelenggara Jaminan Sosial",
        r"\bLOS\b": "Length of Stay",
        r"\bRME\b": "Rekam Medis Elektronik",
        r"\bEMR\b": "Electronic Medical Record",
        r"\bIGD\b": "Instalasi Gawat Darurat",
        r"\bICU\b": "Intensive Care Unit",
        r"\bHCU\b": "High Care Unit",
        r"\bSOFA\b": "Sequential Organ Failure Assessment",
        r"\bqSOFA\b": "Quick Sequential Organ Failure Assessment",
        r"\bTTV\b": "Tanda-tanda Vital",
        r"\bTD\b": "Tekanan Darah",
        r"\bNadi\b": "Nadi",
        r"\bSuhu\b": "Suhu",
        r"\bRR\b": "Respiratory Rate",
        r"\bSpO2\b": "Saturasi Oksigen",
        r"\bGCS\b": "Glasgow Coma Scale",
        r"\bWBC\b": "White Blood Cell",
        r"\bHGB\b": "Hemoglobin",
        r"\bPLT\b": "Platelet",
        r"\bNa\b": "Natrium",
        r"\bK\b": "Kalium",
        r"\bCl\b": "Klorida",
        r"\bUreum\b": "Ureum",
        r"\bKreatinin\b": "Kreatinin",
        r"\bSGOT\b": "AST",
        r"\bSGPT\b": "ALT",
        r"\bCRP\b": "C-Reactive Protein",
        r"\bPCT\b": "Procalcitonin",
        r"\bLDH\b": "Lactate Dehydrogenase",
    }

    def clean(self, text: str) -> str:
        """Full cleaning pipeline for OCR text."""
        if not text:
            return ""

        text = self._remove_garbage_chars(text)
        text = self._normalize_whitespace(text)
        text = self._fix_common_ocr_errors(text)
        text = self._normalize_medical_format(text)
        return text.strip()

    def _remove_garbage_chars(self, text: str) -> str:
        """Remove non-printable and garbage OCR characters."""
        # Keep Indonesian chars, numbers, punctuation, and medical symbols
        text = re.sub(r"[^\w\s\.\,\:\;\-\/\(\)\[\]\+\=\%\°\n]", " ", text)
        # Remove lines with too many garbage characters
        lines = text.split("\n")
        clean_lines = []
        for line in lines:
            alpha_ratio = sum(c.isalpha() for c in line) / (len(line) + 1)
            if alpha_ratio > 0.1 or len(line.strip()) < 5:
                clean_lines.append(line)
        return "\n".join(clean_lines)

    def _normalize_whitespace(self, text: str) -> str:
        """Normalize spaces and newlines."""
        # Collapse multiple spaces
        text = re.sub(r" {2,}", " ", text)
        # Collapse 3+ newlines to 2
        text = re.sub(r"\n{3,}", "\n\n", text)
        # Remove trailing whitespace per line
        lines = [line.rstrip() for line in text.split("\n")]
        return "\n".join(lines)

    def _fix_common_ocr_errors(self, text: str) -> str:
        """Fix common OCR misreads in Indonesian medical text."""
        fixes = {
            r"\b0\b(?=\s*mg|\s*cc|\s*ml)": "0",  # Keep zeros before units
            r"\bl(?=\d)": "1",   # l misread as 1 in numbers
            r"(?<=\d)O(?=\d)": "0",  # O misread as 0 in numbers
            r"\bdiaqnosis\b": "diagnosis",
            r"\bterapi\s+i\.v\b": "terapi IV",
            r"\bperoral\b": "per oral",
            r"\bintra\s+vena\b": "intravena",
        }
        for pattern, replacement in fixes.items():
            text = re.sub(pattern, replacement, text, flags=re.IGNORECASE)
        return text

    def _normalize_medical_format(self, text: str) -> str:
        """Normalize medical units and formats."""
        # Normalize common medical unit formats
        text = re.sub(r"(\d+)\s*mg/dl", r"\1 mg/dL", text, flags=re.IGNORECASE)
        text = re.sub(r"(\d+)\s*g/dl", r"\1 g/dL", text, flags=re.IGNORECASE)
        text = re.sub(r"(\d+)\s*u/l", r"\1 U/L", text, flags=re.IGNORECASE)
        text = re.sub(r"(\d+)\s*mmhg", r"\1 mmHg", text, flags=re.IGNORECASE)
        text = re.sub(r"(\d+)\s*bpm", r"\1 bpm", text, flags=re.IGNORECASE)
        text = re.sub(r"(\d+)\s*x/menit", r"\1 x/menit", text, flags=re.IGNORECASE)
        return text


# Module-level singletons
ocr_pipeline = OCRPipeline()
document_cleaner = DocumentCleaner()
