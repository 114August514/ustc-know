"""Private local parser worker; no user code or remote fetch."""
import json,sys,os
from dataclasses import asdict
from .parsing import Budget,_parse_file

def main():
    path,fmt,budget,trust=sys.argv[1:]
    if os.name=="posix":
        import resource
        # Default parser workers have a 1.5 GiB address-space ceiling and
        # 128 MiB generated-file ceiling. Isolated LibreOffice conversion
        # temporarily raises the address-space soft limit; the untrusted path
        # additionally applies a 1 GiB data limit inside bubblewrap. The
        # trusted-local opt-in omits that data cap. Wall-clock cleanup applies.
        resource.setrlimit(resource.RLIMIT_AS,(1536*1024**2,resource.RLIM_INFINITY))
        resource.setrlimit(resource.RLIMIT_FSIZE,(128*1024**2,128*1024**2))
    result=_parse_file(path,fmt,Budget(**json.loads(budget)),trust=="1")
    print(json.dumps(asdict(result),ensure_ascii=False))

if __name__=="__main__":main()
