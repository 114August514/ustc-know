"""Bounded local parsing; never silently report a truncated workbook as complete."""
from dataclasses import dataclass
from pathlib import Path
import shutil,subprocess,tempfile,zipfile,json,os,signal,sys,re
try:
    import resource
except ImportError:
    resource=None
from .evidence import clean

@dataclass(frozen=True)
class Budget:
    rows_per_sheet:int=10000
    sheets:int=128
    columns:int=256
    chars:int=2_000_000
    bytes:int=64*1024*1024
    expanded_bytes:int=256*1024*1024
    archive_members:int=50
    ocr_pages:int=20
    ocr_dpi:int=100
    seconds:int=60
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
            # Treat oversized declared dimensions conservatively, but cap
            # materialized cells per row so a malicious XFD dimension cannot
            # allocate an entire 16,384-cell row before we enforce the budget.
            declared_columns=sheet.max_column
            if declared_columns and declared_columns>budget.columns:c.reasons.add("column_budget")
            sheet.reset_dimensions()
            for i,cells in enumerate(sheet.iter_rows(max_col=budget.columns+1,values_only=False),1):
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


def _ocr_pdf(path,budget):
    pdfinfo=shutil.which("pdfinfo");renderer=shutil.which("pdftoppm");tesseract=shutil.which("tesseract")
    if not pdfinfo or not renderer or not tesseract:
        return Parsed("","unreadable_scan",("ocr_tools_unavailable",))
    info=subprocess.run([pdfinfo,str(path)],check=True,capture_output=True,text=True,
                        encoding="utf-8",errors="replace",timeout=budget.seconds)
    match=re.search(r"^Pages:\s*(\d+)",info.stdout,re.M)
    if not match:return Parsed("","unreadable_scan",("pdf_page_count_unavailable",))
    pages=int(match.group(1))
    if pages<1:return Parsed("","unreadable_scan",("empty_pdf",))
    count=min(pages,budget.ocr_pages);collector=Collector(budget);empty_pages=0
    with tempfile.TemporaryDirectory(prefix="ustc-ocr-") as directory:
        prefix=Path(directory)/"page"
        subprocess.run([renderer,"-f","1","-l",str(count),"-r",str(budget.ocr_dpi),
                        "-scale-to","1800","-gray","-png",str(path),str(prefix)],
                       check=True,timeout=budget.seconds,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        images=sorted(Path(directory).glob("page-*.png"),key=lambda x:int(x.stem.rsplit("-",1)[1]))
        if len(images)!=count:collector.reasons.add("ocr_page_missing")
        for i,image in enumerate(images,1):
            result=subprocess.run([tesseract,str(image),"stdout","-l","chi_sim+eng","--psm","6"],
                check=True,capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=budget.seconds)
            if not result.stdout.strip():
                empty_pages+=1
                continue
            collector.add(f"[PDF 第{i}页 OCR]")
            collector.add(result.stdout)
            if "character_budget" in collector.reasons:break
    parsed=collector.finish(len(images))
    if not parsed.body.strip():return Parsed("","unreadable_scan",("ocr_empty",),len(images))
    reasons=set(parsed.reasons);reasons.add("ocr_applied")
    if pages>count:reasons.add("ocr_page_budget")
    if empty_pages:reasons.add("ocr_empty_pages")
    status="partial" if pages>count or len(images)!=count or empty_pages or "character_budget" in reasons else "complete"
    return Parsed(parsed.body,status,tuple(sorted(reasons)),len(images))



def _parse_external_archive(path,budget):
    binary=shutil.which("bsdtar")
    if not binary:return Parsed("","metadata_only",("external_archive_tool_unavailable",))
    listing=subprocess.run([binary,"-tf",str(path)],check=True,capture_output=True,text=True,
        encoding="utf-8",errors="replace",timeout=budget.seconds)
    if len(listing.stdout)>4_000_000:return Parsed("","metadata_only",("archive_listing_budget",))
    names=[name for name in listing.stdout.splitlines() if name and not name.endswith("/")]
    if len(names)>10000:return Parsed("","metadata_only",("archive_listing_budget",))
    supported={"pdf","doc","docx","xls","xlsx","ppt","pptx"}
    collector=Collector(budget);units=0;unsupported=0;expanded=0
    if len(names)>budget.archive_members:collector.reasons.add("archive_member_budget")
    with tempfile.TemporaryDirectory(prefix="ustc-external-archive-") as directory:
        for i,name in enumerate(names[:budget.archive_members],1):
            suffix=Path(name.replace("\\","/")).suffix.lower().lstrip(".")
            if suffix not in supported:
                unsupported+=1;continue
            target=Path(directory)/f"member-{i}.{suffix}"
            process=subprocess.Popen([binary,"-xOf",str(path),"--",name],
                stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
            member_size=0;exceeded=False
            with target.open("wb") as output:
                while True:
                    chunk=process.stdout.read(65536)
                    if not chunk:break
                    member_size+=len(chunk);expanded+=len(chunk)
                    if member_size>budget.bytes or expanded>budget.expanded_bytes:
                        process.kill();exceeded=True
                        collector.reasons.add("archive_member_file_budget" if member_size>budget.bytes else "expanded_archive_budget")
                        break
                    output.write(chunk)
            try:status=process.wait(timeout=budget.seconds)
            except subprocess.TimeoutExpired:
                process.kill();process.wait();collector.reasons.add("archive_member_timeout");continue
            if exceeded:break
            if status!=0:
                collector.reasons.add("archive_member_extract_failed");continue
            parsed=_parse_file(target,suffix,budget,False)
            units+=parsed.units or 1
            if parsed.body:
                collector.add(f"[压缩包成员] {Path(name.replace('\\','/')).name}")
                collector.add(parsed.body)
            if parsed.status in {"failed","partial","unreadable_scan"} or parsed.reasons:
                collector.reasons.add("archive_member_partial")
            if parsed.status=="metadata_only":collector.reasons.add("archive_member_metadata_only")
            if "character_budget" in collector.reasons:break
    if unsupported:collector.reasons.add("archive_unsupported_members")
    if not units or not collector.lines:
        return Parsed("","metadata_only",tuple(sorted(collector.reasons|{"no_supported_archive_members"})),units)
    return collector.finish(units)

def _parse_archive(path,budget):
    try:check_zip(path,budget)
    except zipfile.BadZipFile:return _parse_external_archive(path,budget)
    supported={"pdf","doc","docx","xls","xlsx","ppt","pptx"}
    c=Collector(budget);units=0;unsupported=0
    with zipfile.ZipFile(path) as archive,tempfile.TemporaryDirectory(prefix="ustc-archive-") as directory:
        files=[info for info in archive.infolist() if not info.is_dir()]
        if len(files)>budget.archive_members:
            c.reasons.add("archive_member_budget")
        for i,info in enumerate(files[:budget.archive_members],1):
            suffix=Path(info.filename).suffix.lower().lstrip(".")
            if suffix not in supported:
                unsupported+=1;continue
            if info.file_size>budget.bytes:
                c.reasons.add("archive_member_file_budget");continue
            target=Path(directory)/f"member-{i}.{suffix}"
            written=0
            with archive.open(info) as source,target.open("wb") as output:
                for chunk in iter(lambda:source.read(1024*1024),b""):
                    written+=len(chunk)
                    if written>budget.bytes:raise ValueError("archive_member_file_budget")
                    output.write(chunk)
            if written!=info.file_size:
                c.reasons.add("archive_member_size_mismatch");continue
            parsed=_parse_file(target,suffix,budget,False)
            units+=parsed.units or 1
            if parsed.body:
                c.add(f"[压缩包成员] {Path(info.filename).name}")
                c.add(parsed.body)
            if parsed.status in {"failed","partial","unreadable_scan"} or parsed.reasons:
                c.reasons.add("archive_member_partial")
            if parsed.status=="metadata_only":
                c.reasons.add("archive_member_metadata_only")
            if "character_budget" in c.reasons:break
    if unsupported:c.reasons.add("archive_unsupported_members")
    if not units or not c.lines:
        return Parsed("","metadata_only",tuple(sorted(c.reasons|{"no_supported_archive_members"})),units)
    parsed=c.finish(units)
    # A fully read archive may still contain unsupported sidecar assets. Keep
    # it partial so consumers never mistake an incomplete archive for complete.
    return parsed


def _legacy_text(path,fmt,budget):
    binary=shutil.which("antiword") if fmt=="doc" else shutil.which("catppt")
    sandbox=shutil.which("bwrap")
    if not binary:return Parsed("","metadata_only",("legacy_text_extractor_unavailable",))
    if not sandbox:return Parsed("","metadata_only",("sandbox_unavailable",))
    with tempfile.TemporaryDirectory(prefix="ustc-legacy-text-") as directory:
        work=Path(directory)/"work";work.mkdir();(work/"home").mkdir()
        copy=work/("input."+fmt);shutil.copyfile(path,copy)
        args=[binary,"-m","UTF-8.txt", "/work/"+copy.name]
        command=[sandbox,"--unshare-all","--die-with-parent","--new-session",
                 "--ro-bind","/usr","/usr","--ro-bind","/etc","/etc"]
        for mount in ("/lib","/lib64","/bin"):
            if os.path.islink(mount):command.extend(["--symlink",os.readlink(mount),mount])
            elif Path(mount).exists():command.extend(["--ro-bind",mount,mount])
        command.extend(["--dev","/dev","--proc","/proc","--tmpfs","/tmp",
            "--bind",str(work),"/work","--chdir","/work","--clearenv",
            "--setenv","HOME","/work/home","--setenv","TMPDIR","/tmp",
            "--setenv","PATH","/usr/bin:/bin","--setenv","DISPLAY","",
            "--setenv","WAYLAND_DISPLAY","","--",*args])
        result=subprocess.run(command,check=True,capture_output=True,text=True,
            encoding="utf-8",errors="replace",timeout=budget.seconds)
        collector=Collector(budget);collector.add(result.stdout)
        parsed=collector.finish(1)
        if not parsed.body:return Parsed("","metadata_only",("legacy_extractor_empty",),1)
        return Parsed(parsed.body,"partial",tuple(sorted(set(parsed.reasons)|{"legacy_text_extractor"})),1)


def _legacy_office(path,fmt,budget,trusted_local=False):
    if not trusted_local:
        try:
            extracted=_legacy_text(path,fmt,budget)
            if extracted.status!="metadata_only" or "legacy_text_extractor_unavailable" not in extracted.reasons:
                return extracted
        except Exception:
            pass
    binary=shutil.which("libreoffice") or shutil.which("soffice")
    if not binary:return Parsed("","metadata_only",("libreoffice_unavailable",))
    sandbox=shutil.which("bwrap")
    if not trusted_local and not sandbox:return Parsed("","metadata_only",("sandbox_unavailable",))
    with tempfile.TemporaryDirectory(prefix="ustc-legacy-") as directory:
        work=Path(directory)/"work";work.mkdir();(work/"home").mkdir()
        copy=work/("input."+fmt);shutil.copyfile(path,copy)
        base=[binary,"-env:UserInstallation=file:///work/profile" if sandbox else "-env:UserInstallation="+(work/"profile").as_uri(),
              "--headless","--convert-to","pdf","--outdir","/work" if sandbox else str(work),str(copy) if not sandbox else "/work/"+copy.name]
        if sandbox:
            command=[sandbox,"--unshare-all","--die-with-parent","--new-session",
                     "--ro-bind","/usr","/usr","--ro-bind","/etc","/etc"]
            for mount in ("/lib","/lib64","/bin"):
                if os.path.islink(mount):command.extend(["--symlink",os.readlink(mount),mount])
                elif Path(mount).exists():command.extend(["--ro-bind",mount,mount])
            command.extend(["--dev","/dev","--proc","/proc","--tmpfs","/tmp",
                "--bind",str(work),"/work","--chdir","/work","--clearenv",
                "--setenv","HOME","/work/home","--setenv","TMPDIR","/tmp",
                "--setenv","PATH","/usr/bin:/bin","--setenv","DISPLAY","",
                "--setenv","WAYLAND_DISPLAY","","--",*base])
        else:
            command=base
        previous_limit=None;previous_data=None
        if resource is not None and os.name=="posix":
            previous_limit=resource.getrlimit(resource.RLIMIT_AS)
            resource.setrlimit(resource.RLIMIT_AS,(previous_limit[1],previous_limit[1]))
            if not trusted_local:
                previous_data=resource.getrlimit(resource.RLIMIT_DATA)
                hard=previous_data[1]
                cap=min(1024*1024**2,hard) if hard!=-1 else 1024*1024**2
                resource.setrlimit(resource.RLIMIT_DATA,(cap,hard))
        try:
            subprocess.run(command,check=True,timeout=budget.seconds,
                           stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        finally:
            if previous_data is not None:resource.setrlimit(resource.RLIMIT_DATA,previous_data)
            if previous_limit is not None:resource.setrlimit(resource.RLIMIT_AS,previous_limit)
        output=work/"input.pdf"
        with output.open("rb") as f:
            if f.read(5)!=b"%PDF-":raise ValueError("invalid legacy conversion")
        parsed=_parse_file(output,"pdf",budget)
        if not parsed.body:return parsed
        reason="legacy_sandbox_conversion" if sandbox else "legacy_trusted_conversion"
        return Parsed(parsed.body,"partial",tuple(sorted(set(parsed.reasons)|{reason})),parsed.units)

def _parse_file(path,fmt,budget=Budget(),trusted_local=False):
    path=Path(path)
    if not path.is_file():return Parsed("","failed",("missing_file",))
    if path.stat().st_size>budget.bytes:return Parsed("","metadata_only",("file_budget",))
    with path.open("rb") as source:signature=source.read(8)
    # Some legacy Word files are mislabeled with a .docx extension. Detect
    # their OLE container before attempting OOXML ZIP parsing.
    legacy={"docx":"doc","pptx":"ppt"}
    if signature.startswith(bytes.fromhex("d0cf11e0a1b11ae1")) and fmt in legacy:
        try:parsed=_legacy_office(path,legacy[fmt],budget,trusted_local)
        except subprocess.TimeoutExpired:return Parsed("","failed",("parser_timeout",))
        except Exception:return Parsed("","failed",("legacy_conversion_error",))
        return Parsed(parsed.body,parsed.status,tuple(sorted(set(parsed.reasons)|{"format_signature_mismatch"})),parsed.units)
    if signature.startswith(bytes.fromhex("d0cf11e0a1b11ae1")) and fmt=="xlsx":
        parsed=_parse_file(path,"xls",budget,trusted_local)
        return Parsed(parsed.body,"partial" if parsed.body else parsed.status,tuple(sorted(set(parsed.reasons)|{"format_signature_mismatch"})),parsed.units)
    try:
        if fmt=="xlsx":return xlsx(path,budget)
        if fmt=="zip":return _parse_archive(path,budget)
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
            if binary:
                with tempfile.TemporaryDirectory() as tmp:
                    out=Path(tmp)/"body.txt"
                    subprocess.run([binary,"-layout","-enc","UTF-8",str(path.resolve()),str(out)],check=True,timeout=budget.seconds,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                    with out.open(encoding="utf-8",errors="replace") as f:text=f.read(budget.chars+1)
                    if len(text)>budget.chars:c.reasons.add("character_budget")
                    c.add(text[:budget.chars])
                    parsed=c.finish(1)
                    if parsed.body.strip() or parsed.reasons:return parsed
            return _ocr_pdf(path,budget)
        if fmt in {"doc","ppt"}:
            return _legacy_office(path,fmt,budget,trusted_local)
        return Parsed("","metadata_only",("unsupported_format",))
    except ImportError:return Parsed("","metadata_only",("optional_parser_unavailable",))
    except subprocess.TimeoutExpired:return Parsed("","failed",("parser_timeout",))
    except Exception as exc:return Parsed("","failed",(type(exc).__name__,str(exc) if str(exc) in {"expanded_archive_budget","encrypted_archive","archive_member_file_budget"} else "parse_error"))

def parse_file(path,fmt,budget=Budget(),*,trusted_local=False,_fallback=False):
    """Isolate parsers; a timed-out PDF gets one smaller OCR retry."""
    path=Path(path).resolve()
    if not path.is_file():return Parsed("","failed",("missing_file",))
    if path.stat().st_size>budget.bytes:return Parsed("","metadata_only",("file_budget",))
    args=[sys.executable,"-m","ustc_know.knowledge.parse_worker",str(path),fmt,
          json.dumps(budget.__dict__),str(int(trusted_local))]
    p=subprocess.Popen(args,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,start_new_session=os.name=="posix")
    try:
        raw,_=p.communicate(timeout=budget.seconds)
        if p.returncode!=0 or len(raw)>budget.chars*12+65536:
            result=Parsed("","failed",("worker_failed_or_budget",))
        else:
            try:
                value=json.loads(raw)
                result=Parsed(value["body"],value["status"],tuple(value["reasons"]),value["units"])
            except (ValueError,KeyError,TypeError):
                result=Parsed("","failed",("invalid_worker_result",))
    except subprocess.TimeoutExpired:
        if os.name=="posix":
            try:os.killpg(p.pid,signal.SIGKILL)
            except ProcessLookupError:pass
        else:p.kill()
        p.communicate()
        result=Parsed("","failed",("parser_timeout",))
    if fmt in {"pdf","doc","ppt","docx","pptx"} and not _fallback and result.status=="failed" and "parser_timeout" in result.reasons:
        fallback=Budget(**{**budget.__dict__,"seconds":90,"ocr_pages":5,"ocr_dpi":80})
        return parse_file(path,fmt,fallback,trusted_local=trusted_local,_fallback=True)
    return result
