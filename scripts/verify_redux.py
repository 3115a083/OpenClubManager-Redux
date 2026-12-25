"""Ephemeral Compose smoke test: no actual server data or credentials."""
import os
import secrets
import subprocess
import tempfile
import uuid
from pathlib import Path

def main():
    name="redux-qa-"+uuid.uuid4().hex[:8]
    root=Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as temp:
        env=Path(temp)/"test.env"
        env.write_text("\n".join(["CLUB_DOMAIN=redux.test","DB_BOOTSTRAP_PASSWORD="+secrets.token_urlsafe(32),"REDUX_DB_PASSWORD="+secrets.token_urlsafe(32),"DJANGO_SECRET_KEY="+secrets.token_urlsafe(64),"REDUX_IMAGE=redux:qa","REDUX_MCP_IMAGE=redux-mcp:qa","REDUX_API_ENABLED=1"]))
        env.chmod(0o600)
        # A unique test network avoids altering a user's existing newt network.
        override=Path(temp)/"override.yaml"
        override.write_text("networks:\n  newt:\n    name: "+name+"-newt\n")
        cmd=["docker","compose","-p",name,"--env-file",str(env),"-f",str(root/"compose.yaml"),"-f",str(override)]
        def run(*args,check=True):
            return subprocess.run(cmd+list(args),cwd=root,check=check,capture_output=True)
        subprocess.run(["docker","network","create",name+"-newt"],check=True,capture_output=True)
        try:
            run("config","--quiet")
            run("up","-d","--wait","--wait-timeout","180","db","app","worker","proxy")
            run("exec","-T","app","python","manage.py","check_production","--configuration-only")
            run("exec","-T","proxy","wget","-q","-O","/dev/null","--header=Host: redux.test","http://127.0.0.1:8080/healthz/")
            run("exec","-T","app","python","-c","from pathlib import Path; p=Path('/data/receipts/.probe'); p.write_text('ok'); p.unlink()")
            denied=run("exec","-T","db","psql","-v","ON_ERROR_STOP=1","-U","openclubmanager","-d","openclubmanager","-c","CREATE ROLE forbidden_qa",check=False)
            assert denied.returncode!=0
            print("Redux stack, PostgreSQL runtime role, proxy and receipt volume verified.")
        except subprocess.CalledProcessError as exc:
            # The entire stack and all credentials are disposable, synthetic test inputs.
            log=run("logs","--no-color","--tail","75","db","app","worker","proxy",check=False)
            diag=(exc.stdout or b"")+(exc.stderr or b"")+log.stdout+log.stderr
            text=diag.decode(errors="replace")
            for line in env.read_text().splitlines():
                key,value=line.split("=",1)
                if key.endswith("PASSWORD") or key.endswith("KEY"):text=text.replace(value,"[redacted]")
            print(text[-20000:])
            raise
        finally:
            run("down","-v","--remove-orphans",check=False)
            subprocess.run(["docker","network","rm",name+"-newt"],check=False,capture_output=True)

if __name__=="__main__":main()
