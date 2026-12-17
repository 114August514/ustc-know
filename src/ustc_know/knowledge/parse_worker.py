"""Private local parser worker; no user code or remote fetch."""
import json,sys,os
from dataclasses import asdict
from .parsing import Budget,_parse_file

def main():
    path,fmt,budget,trust=sys.argv[1:]
    if os.name=="posix":
        import resource
        # Default parser workers have a 1.5 GiB address-space ceiling and
        # 128 MiB generated-file ceiling. Explicit trusted-local LibreOffice
        # conversion may temporarily raise the soft address-space limit;
        # wall-clock timeout and process-group cleanup still apply.
        resource.setrlimit(resource.RLIMIT_AS,(1536*1024**2,resource.RLIM_INFINITY))
        resource.setrlimit(resource.RLIMIT_FSIZE,(128*1024**2,128*1024**2))
    result=_parse_file(path,fmt,Budget(**json.loads(budget)),trust=="1")
    print(json.dumps(asdict(result),ensure_ascii=False))

if __name__=="__main__":main()
