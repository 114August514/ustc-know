"""Offline batch pre-rendering and cached PDF preview lookup for Office documents."""

from __future__ import annotations

import argparse
import os
import shutil
import signal
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from ustc_search.enrichment import (
    DEFAULT_FILES_ROOT,
    PROJECT_ROOT,
    _VALID_DOC_ID_RE,
    _VALID_SITE_RE,
)

PREVIEWABLE_OFFICE_TYPES = frozenset({"doc", "docx", "xls", "xlsx", "ppt", "pptx"})
DEFAULT_PREVIEWS_ROOT = PROJECT_ROOT / "data" / "previews"


def get_previews_root(
    files_root: Path | None = None,
    previews_root: Path | None = None,
) -> Path:
    """Resolve the preview cache directory sibling to files_root unless explicitly specified."""
    if previews_root is not None:
        return previews_root
    if files_root is not None:
        return files_root.parent / "previews"
    return DEFAULT_PREVIEWS_ROOT


def soffice_binary() -> str | None:
    """Return the available headless LibreOffice binary path, if installed."""
    return shutil.which("soffice") or shutil.which("libreoffice")


def resolve_preview_pdf(
    site_id: str,
    doc_id: str,
    *,
    files_root: Path | None = None,
    previews_root: Path | None = None,
) -> Path | None:
    """Safely resolve a pre-rendered PDF under previews/<site_id>/<doc_id>.pdf."""
    if not site_id or not doc_id:
        return None
    if not (_VALID_SITE_RE.match(site_id) and _VALID_DOC_ID_RE.match(doc_id)):
        return None

    root = get_previews_root(files_root=files_root, previews_root=previews_root).resolve()
    candidate = (root / site_id / f"{doc_id}.pdf").resolve()
    if not candidate.is_relative_to(root):
        return None
    if candidate.is_file() and candidate.stat().st_size > 0:
        return candidate
    return None


def render_office_to_pdf(
    src_path: Path,
    dst_pdf: Path,
    *,
    timeout_sec: int = 45,
) -> bool:
    """Convert an Office file into dst_pdf atomically using headless LibreOffice."""
    bin_path = soffice_binary()
    if not bin_path or not src_path.is_file():
        return False

    dst_pdf.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="ustc_pdf_preview_") as tmpdir:
        tmp_path = Path(tmpdir)
        profile_dir = tmp_path / "profile"
        proc = subprocess.Popen(
            [
                bin_path,
                "--headless",
                "--norestore",
                f"-env:UserInstallation=file://{profile_dir}",
                "--convert-to",
                "pdf",
                "--outdir",
                str(tmp_path),
                str(src_path),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
        try:
            proc.communicate(timeout=timeout_sec)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except OSError:
                proc.kill()
            proc.wait()
            return False

        if proc.returncode != 0:
            return False

        expected = tmp_path / f"{src_path.stem}.pdf"
        if not expected.is_file():
            pdfs = list(tmp_path.glob("*.pdf"))
            if not pdfs:
                return False
            expected = pdfs[0]

        if expected.stat().st_size < 5:
            return False
        with expected.open("rb") as fh:
            if not fh.read(5).startswith(b"%PDF"):
                return False

        tmp_dst = dst_pdf.with_suffix(".pdf.tmp")
        shutil.copyfile(expected, tmp_dst)
        os.replace(tmp_dst, dst_pdf)
        return True


def ensure_preview_pdf(
    local_path: Path,
    site_id: str,
    doc_id: str,
    doc_type: str,
    *,
    files_root: Path | None = None,
    previews_root: Path | None = None,
    force: bool = False,
) -> Path | None:
    """Return a PDF path for instant preview, reading pre-rendered cache first."""
    if doc_type == "pdf":
        return local_path if local_path.is_file() else None
    if doc_type not in PREVIEWABLE_OFFICE_TYPES:
        return None
    if not (_VALID_SITE_RE.match(site_id) and _VALID_DOC_ID_RE.match(doc_id)):
        return None

    if not force:
        cached = resolve_preview_pdf(
            site_id,
            doc_id,
            files_root=files_root,
            previews_root=previews_root,
        )
        if cached is not None and local_path.is_file() and cached.stat().st_mtime >= local_path.stat().st_mtime:
            return cached

    dst = get_previews_root(files_root=files_root, previews_root=previews_root) / site_id / f"{doc_id}.pdf"
    if render_office_to_pdf(local_path, dst):
        return dst
    return None


def main() -> None:
    parser = argparse.ArgumentParser(description="Batch pre-render local Office attachments to cached PDF previews.")
    parser.add_argument("--files-root", type=Path, default=DEFAULT_FILES_ROOT)
    parser.add_argument("--previews-root", type=Path, default=None)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--types", default=",".join(sorted(PREVIEWABLE_OFFICE_TYPES)))
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    allowed_exts = {f".{ext.strip().lower().lstrip('.')}" for ext in args.types.split(",") if ext.strip()}
    files_root = args.files_root.resolve()
    previews_root = get_previews_root(files_root=files_root, previews_root=args.previews_root).resolve()

    candidates: list[tuple[Path, str, str, str]] = []
    if files_root.is_dir():
        for site_dir in sorted(files_root.iterdir()):
            if not site_dir.is_dir() or not _VALID_SITE_RE.match(site_dir.name):
                continue
            for item in sorted(site_dir.iterdir()):
                if not item.is_file() or item.suffix.lower() not in allowed_exts:
                    continue
                doc_id = item.stem
                if not _VALID_DOC_ID_RE.match(doc_id):
                    continue
                candidates.append((item, site_dir.name, doc_id, item.suffix.lower().lstrip(".")))

    if args.limit > 0:
        candidates = candidates[: args.limit]

    to_convert: list[tuple[Path, Path]] = []
    skipped = 0
    for src_path, site_id, doc_id, _doc_type in candidates:
        dst = previews_root / site_id / f"{doc_id}.pdf"
        if not args.force and dst.is_file() and dst.stat().st_size > 0 and dst.stat().st_mtime >= src_path.stat().st_mtime:
            skipped += 1
        else:
            to_convert.append((src_path, dst))

    t0 = time.perf_counter()
    converted = 0
    failed = 0
    if to_convert:
        if not soffice_binary():
            raise SystemExit("Error: LibreOffice (soffice) binary not found on PATH.")
        with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
            futs = [pool.submit(render_office_to_pdf, src, dst) for src, dst in to_convert]
            for fut in as_completed(futs):
                if fut.result():
                    converted += 1
                else:
                    failed += 1

    elapsed = time.perf_counter() - t0
    print(
        f"Previews complete: total={len(candidates)}, skipped={skipped}, "
        f"converted={converted}, failed={failed}, elapsed_s={elapsed:.2f}"
    )


if __name__ == "__main__":
    main()
