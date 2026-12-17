"""Bounded, network-isolated LibreOffice previews of inventoried local files."""
from __future__ import annotations

import os
import shutil
import stat
import subprocess
import tempfile
import time
from pathlib import Path
from contextlib import contextmanager
from .sandbox import office_sandbox

OFFICE_FORMATS=frozenset({"doc","docx","xls","xlsx","ppt","pptx"})
PREVIEW_VERSION="office-preview-2"
MAX_INPUT=64*1024**2
MAX_OUTPUT=128*1024**2

def converter():
    """Return tools and actual converter version, never fall back unsandboxed."""
    if os.name!="posix":return None
    binary=shutil.which("libreoffice") or shutil.which("soffice")
    sandbox=shutil.which("bwrap")
    limit=shutil.which("prlimit")
    if not (binary and sandbox and limit):return None
    # No document or credentials passed to the version command.
    try:
        version=subprocess.run([binary,"--version"],check=True,capture_output=True,
                               timeout=5,text=True).stdout.strip()
    except (OSError,subprocess.SubprocessError):return None
    if not version or len(version)>512:return None
    return binary,sandbox,limit,version

def valid_pdf(path):
    try:
        fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        with os.fdopen(fd,"rb") as f:
            st=os.fstat(f.fileno())
            return stat.S_ISREG(st.st_mode) and 5<st.st_size<=MAX_OUTPUT and f.read(5)==b"%PDF-"
    except OSError:return False

@contextmanager
def single_flight(path,timeout):
    import fcntl
    fd=os.open(path,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW|os.O_NONBLOCK,0o600)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):raise ValueError("invalid preview lock")
        deadline=time.monotonic()+timeout
        while True:
            try:
                fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
                break
            except BlockingIOError:
                remaining=deadline-time.monotonic()
                if remaining<=0:
                    yield False
                    return
                time.sleep(min(0.05,remaining))
        yield True
    finally:
        os.close(fd)

def convert_preview(source,fmt,base,sha,tools,timeout,run,file_hash):
    """Only publish regular verified PDF output; failed previews remain absent."""
    binary,sandbox,limit,_=tools
    if source.stat().st_size>MAX_INPUT:return None
    base.mkdir(parents=True,exist_ok=True,mode=0o700)
    target=base/"preview.pdf"
    with single_flight(base/".lock",timeout) as acquired:
        if not acquired:return None
        if target.exists() or target.is_symlink():
            if not valid_pdf(target):raise ValueError("invalid cached preview")
            return target
        with tempfile.TemporaryDirectory(prefix=".preview-",dir=base) as tmp:
            tmp=Path(tmp);work=tmp/"work";work.mkdir();(work/"home").mkdir()
            inputs=tmp/"input";inputs.mkdir()
            copy=inputs/("input."+fmt);shutil.copyfile(source,copy)
            if file_hash(copy)!=sha:raise ValueError("file changed during copy")
            args=[binary,"-env:UserInstallation=file:///work/profile","--headless",
                  "--convert-to","pdf","--outdir","/work","/input/"+copy.name]
            command=[limit,"--data=1073741824","--fsize=134217728",
                     "--nofile=256","--cpu="+str(timeout),"--",
                     *office_sandbox(sandbox,work,args,read_only_input=inputs)]
            try:run(command,timeout)
            except (OSError,subprocess.SubprocessError):return None
            out=work/"input.pdf"
            if not valid_pdf(out):return None
            fd=os.open(out,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
            with os.fdopen(fd,"rb") as f:os.fsync(f.fileno())
            try:os.link(out,target,follow_symlinks=False)
            except FileExistsError:
                if not valid_pdf(target):raise ValueError("invalid concurrent preview")
        return target
