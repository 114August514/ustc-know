import hashlib
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from ustc_know.knowledge.preview import convert_preview, valid_pdf, single_flight

TOOLS=("/usr/bin/soffice","/usr/bin/bwrap","/usr/bin/prlimit","test-version")

@unittest.skipUnless(os.name=="posix","preview isolation is POSIX-only")
class PreviewTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.source=self.root/"source.docx"
        self.source.write_bytes(b"synthetic document")
        self.sha=self.hash(self.source)
        self.cache=self.root/"cache"
    @staticmethod
    def hash(path):return hashlib.sha256(path.read_bytes()).hexdigest()
    def convert(self,run):
        return convert_preview(self.source,"docx",self.cache,self.sha,TOOLS,2,run,self.hash)
    def output(self,args):return Path(args[args.index("--bind")+1])/"input.pdf"
    def test_converter_failure_and_timeout_do_not_publish(self):
        for error in (OSError("missing"),subprocess.CalledProcessError(1,[]),subprocess.TimeoutExpired([],2)):
            def fail(args,timeout):
                self.output(args).write_bytes(b"%PDF-1.4\nincomplete")
                raise error
            self.assertIsNone(self.convert(fail))
            self.assertFalse((self.cache/"preview.pdf").exists())
            self.assertFalse(list(self.cache.glob(".preview-*")))
    def test_invalid_or_symlink_output_never_published(self):
        outside=self.root/"outside.pdf";outside.write_bytes(b"%PDF-1.4\nprivate")
        for symlink in (False,True):
            def fake(args,timeout):
                p=self.output(args)
                if symlink:p.symlink_to(outside)
                else:p.write_bytes(b"invalid")
            self.assertIsNone(self.convert(fake))
            self.assertFalse((self.cache/"preview.pdf").exists())
        self.assertFalse(valid_pdf(self.root/"missing"))
    def test_lock_timeout(self):
        self.cache.mkdir()
        with single_flight(self.cache/".lock",1) as acquired:
            self.assertTrue(acquired)
            with single_flight(self.cache/".lock",0) as second:
                self.assertFalse(second)
    def test_changed_copy_does_not_execute(self):
        self.source.write_bytes(b"changed after inventory")
        with self.assertRaises(ValueError):
            self.convert(lambda *args:self.fail("converter called"))
