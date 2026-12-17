"""Bounded local parsing; never silently report a truncated workbook as complete."""
from dataclasses import dataclass
from pathlib import Path
import shutil,subprocess,tempfile,zipfile,json,os,signal,sys
from .evidence import clean

@dataclass(frozen=True)
class Budget:
    rows_per_sheet:int=10000
    sheets:int=128
    columns:int=256
    chars:int=2_000_000
    bytes:int=64*1024*1024
    expanded_bytes:int=256*1024*1024
    seconds:int=30
    def __post_init__(self):
        if any(type(v) is not int or v<=0 for v in self.__dict__.values()):raise ValueError("invalid parsing budget")

@dataclass(frozen=True)
class Parsed:
    body:str
    status:str
    reasons:tuple[str,...]=()
    units:int=0

class Collector:
    def __init__(self,budget):
        self.budget=budget;self.lines=[];self.n=0;self.reasons=set()
    def add(self,value):
        value=clean(value)
        if not value.strip():return
        remaining=self.budget.chars-self.n
        if remaining<=0:self.reasons.add("character_budget");return
        if len(value)+1>remaining:
            value=value[:max(0,remaining-1)];self.reasons.add("character_budget")
        if value:self.lines.append(value);self.n+=len(value)+1
    def finish(self,units):
        body="\n".join(self.lines)
        return Parsed(body,"partial" if self.reasons else "complete" if body.strip() else "metadata_only",tuple(sorted(self.reasons)),units)

def check_zip(path,budget):
    with zipfile.ZipFile(path) as z:
        entries=z.infolist()
        if len(entries)>10000 or sum(e.file_size for e in entries)>budget.expanded_bytes:
            raise ValueError("expanded_archive_budget")
        if any(e.flag_bits&1 for e in entries):raise ValueError("encrypted_archive")

def xlsx(path,budget):
    from openpyxl import load_workbook
    check_zip(path,budget)
    book=load_workbook(path,read_only=True,data_only=False,keep_links=False)
    c=Collector(budget);units=0;has_cells=False
    try:
        if len(book.worksheets)>budget.sheets:c.reasons.add("sheet_budget")
        for sheet in book.worksheets[:budget.sheets]:
            units+=1;c.add("[工作表] "+sheet.title)
            # Dimensions supplied by the producer are not authoritative.
            sheet.reset_dimensions()
            for i,cells in enumerate(sheet.iter_rows(values_only=False),1):
                row=tuple(cell.value for cell in cells)
                if i<=budget.rows_per_sheet and any(v is not None and str(v).strip() for v in row[:budget.columns]):has_cells=True
                if any(cell.data_type=="f" for cell in cells if hasattr(cell,"data_type")):c.reasons.add("formula_not_evaluated")
                if i>budget.rows_per_sheet:c.reasons.add("row_budget");break
                if len(row)>budget.columns and any(v is not None for v in row[budget.columns:]):c.reasons.add("column_budget")
                c.add("\t".join("" if v is None else str(v) for v in row[:budget.columns]))
                if "character_budget" in c.reasons:break
            if "character_budget" in c.reasons:break
    finally:book.close()
    if not has_cells and not c.reasons:return Parsed("","metadata_only",("empty_workbook",),units)
    return c.finish(units)

def _parse_file(path,fmt,budget=Budget(),trusted_local=False):
    path=Path(path)
    if not path.is_file():return Parsed("","failed",("missing_file",))
    if path.stat().st_size>budget.bytes:return Parsed("","metadata_only",("file_budget",))
    try:
        if fmt=="xlsx":return xlsx(path,budget)
        c=Collector(budget)
        if fmt=="docx":
            check_zip(path,budget)
            from docx import Document
            from docx.oxml.ns import qn
            from docx.table import Table
            from docx.text.paragraph import Paragraph
            doc=Document(path)
            for child in doc.element.body:
                if child.tag==qn("w:p"):c.add(Paragraph(child,doc).text)
                elif child.tag==qn("w:tbl"):
                    for row in Table(child,doc).rows:c.add("\t".join(cell.text for cell in row.cells))
            return c.finish(1)
        if fmt=="pptx":
            check_zip(path,budget)
            from pptx import Presentation
            slides=Presentation(path).slides
            if len(slides)>budget.sheets:c.reasons.add("slide_budget")
            for i,slide in enumerate(slides):
                if i>=budget.sheets:break
                c.add(f"[幻灯片 {i+1}]")
                for shape in slide.shapes:
                    if shape.has_text_frame:c.add(shape.text)
                    if shape.has_table:
                        for row in shape.table.rows:c.add("\t".join(cell.text for cell in row.cells))
            return c.finish(min(len(slides),budget.sheets))
        if fmt=="xls":
            import xlrd
            book=xlrd.open_workbook(str(path),on_demand=True)
            try:
                if book.nsheets>budget.sheets:c.reasons.add("sheet_budget")
                for i in range(min(book.nsheets,budget.sheets)):
                    sheet=book.sheet_by_index(i);c.add("[工作表] "+sheet.name)
                    if sheet.nrows>budget.rows_per_sheet:c.reasons.add("row_budget")
                    if sheet.ncols>budget.columns:c.reasons.add("column_budget")
                    for j in range(min(sheet.nrows,budget.rows_per_sheet)):
                        c.add("\t".join(str(v) for v in sheet.row_values(j,end_colx=min(sheet.ncols,budget.columns))))
            finally:book.release_resources()
            return c.finish(min(book.nsheets,budget.sheets))
        if fmt=="pdf":
            binary=shutil.which("pdftotext")
            if not binary:return Parsed("","metadata_only",("pdftotext_unavailable",))
            with tempfile.TemporaryDirectory() as tmp:
                out=Path(tmp)/"body.txt"
                subprocess.run([binary,"-layout","-enc","UTF-8",str(path.resolve()),str(out)],check=True,timeout=budget.seconds,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                with out.open(encoding="utf-8",errors="replace") as f:text=f.read(budget.chars+1)
                if len(text)>budget.chars:c.reasons.add("character_budget")
                c.add(text[:budget.chars])
                parsed=c.finish(1)
                return Parsed("","unreadable_scan",("no_extracted_text",)) if not parsed.body and not parsed.reasons else parsed
        if fmt in {"doc","ppt"}:
            if not trusted_local:return Parsed("","metadata_only",("legacy_conversion_requires_trusted_local",))
            binary=shutil.which("libreoffice") or shutil.which("soffice")
            if not binary:return Parsed("","metadata_only",("libreoffice_unavailable",))
            with tempfile.TemporaryDirectory() as tmp:
                tmp=Path(tmp);copy=tmp/("input."+fmt);shutil.copyfile(path,copy)
                subprocess.run([binary,"-env:UserInstallation="+(tmp/"profile").as_uri(),"--headless","--convert-to","pdf","--outdir",str(tmp),str(copy)],check=True,timeout=budget.seconds,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                parsed=_parse_file(tmp/"input.pdf","pdf",budget)
                if parsed.status in {"complete","partial"}:
                    return Parsed(parsed.body,"partial",tuple(sorted(set(parsed.reasons)|{"legacy_pdf_conversion"})),parsed.units)
                return parsed
        # Archives are intentionally not extracted.
        return Parsed("","metadata_only",("unsupported_format",))
    except ImportError:return Parsed("","metadata_only",("optional_parser_unavailable",))
    except subprocess.TimeoutExpired:return Parsed("","failed",("parser_timeout",))
    except Exception as exc:return Parsed("","failed",(type(exc).__name__,str(exc) if str(exc) in {"expanded_archive_budget","encrypted_archive"} else "parse_error"))

def parse_file(path,fmt,budget=Budget(),*,trusted_local=False):
    """Isolate parsers in a bounded child process; no network sandbox implied."""
    path=Path(path).resolve()
    if not path.is_file():return Parsed("","failed",("missing_file",))
    if path.stat().st_size>budget.bytes:return Parsed("","metadata_only",("file_budget",))
    args=[sys.executable,"-m","ustc_know.knowledge.parse_worker",str(path),fmt,
          json.dumps(budget.__dict__),str(int(trusted_local))]
    p=subprocess.Popen(args,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,start_new_session=os.name=="posix")
    try:
        raw,_=p.communicate(timeout=budget.seconds)
    except subprocess.TimeoutExpired:
        if os.name=="posix":
            try:os.killpg(p.pid,signal.SIGKILL)
            except ProcessLookupError:pass
        else:p.kill()
        p.communicate()
        return Parsed("","failed",("parser_timeout",))
    if p.returncode!=0 or len(raw)>budget.chars*12+65536:
        return Parsed("","failed",("worker_failed_or_budget",))
    try:
        result=json.loads(raw)
        return Parsed(result["body"],result["status"],tuple(result["reasons"]),result["units"])
    except (ValueError,KeyError,TypeError):
        return Parsed("","failed",("invalid_worker_result",))
