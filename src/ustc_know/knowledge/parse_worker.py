"""Private local parser worker; no user code or remote fetch."""
import json,sys,os
from dataclasses import asdict
from .parsing import Budget,_parse_file

def main():
    path,fmt,budget,trust=sys.argv[1:]
    if os.name=="posix":
        import resource
        # Bound Python/Java/Office process memory and generated intermediate
        # files. Native subprocesses inherit limits, but this is not a sandbox.
        resource.setrlimit(resource.RLIMIT_AS,(1536*1024**2,1536*1024**2))
        resource.setrlimit(resource.RLIMIT_FSIZE,(128*1024**2,128*1024**2))
    result=_parse_file(path,fmt,Budget(**json.loads(budget)),trust=="1")
    print(json.dumps(asdict(result),ensure_ascii=False))

if __name__=="__main__":main()
