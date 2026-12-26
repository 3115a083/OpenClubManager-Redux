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
        def run(*args,check=True,input=None):
            return subprocess.run(cmd+list(args),cwd=root,check=check,capture_output=True,input=input)
        subprocess.run(["docker","network","create",name+"-newt"],check=True,capture_output=True)
        try:
            run("config","--quiet")
            run("up","-d","--wait","--wait-timeout","180","db","app","worker","proxy")
            run("exec","-T","app","python","manage.py","check_production","--configuration-only")
            run("exec","-T","app","python","manage.py","shell","-c",
                "from django.contrib.auth import get_user_model; from club.models import FirstLoginRequired, Access; u=get_user_model().objects.get(username='admin'); assert u.check_password('admin') and FirstLoginRequired.objects.filter(user=u,completed_at__isnull=True).exists() and not Access.objects.filter(user=u).exists()")
            run("exec","-T","proxy","wget","-q","-O","/dev/null","--header=Host: redux.test","http://127.0.0.1:8080/healthz/")
            run("exec","-T","app","python","-c","from pathlib import Path; p=Path('/data/receipts/.probe'); p.write_text('ok'); p.unlink()")
            denied=run("exec","-T","db","psql","-v","ON_ERROR_STOP=1","-U","openclubmanager","-d","openclubmanager","-c","CREATE ROLE forbidden_qa",check=False)
            assert denied.returncode!=0
            print("Redux stack, PostgreSQL runtime role, proxy and receipt volume verified.",flush=True)
            # Provision disposable databases through local bootstrap administration;
            # run the app suite and restore as the restricted production runtime role.
            for database in ("test_openclubmanager","redux_restore_qa"):
                run("exec","-T","db","psql","-v","ON_ERROR_STOP=1","-U","openclubmanager_bootstrap","-d","openclubmanager","-c","CREATE DATABASE "+database+" OWNER openclubmanager")
            run("exec","-T","-e","DJANGO_DEBUG=1","-e","REQUIRE_PRIVILEGED_MFA=0","app","python","manage.py","test","ledger","club.test_redux_auth","--keepdb","--noinput")
            print("Redux regression suite passed using PostgreSQL.",flush=True)
            fixture="""import os
os.environ.setdefault('DJANGO_SETTINGS_MODULE','config.settings')
import django
django.setup()
from decimal import Decimal
from django.utils import timezone
from django.core.files.uploadedfile import SimpleUploadedFile
from club.models import Club
from django.contrib.auth import get_user_model
from ledger.models import Account
from ledger.services import store_document,book
import uuid
c=Club.objects.create(name='Synthetic backup verification')
actor=get_user_model().objects.create_user(username='synthetic-treasurer',email='synthetic@example.test')
a=Account.objects.create(club=c,name='Test cash')
d=store_document(c,SimpleUploadedFile('fixture.pdf',b'%PDF-1.7\\n'), 'Synthetic receipt')
book(c,actor,request_id=uuid.uuid4(),kind='income',account=a,amount=Decimal('12.50'),date=timezone.localdate(),text='Synthetic income',document=d)
"""
            run("exec","-T","app","python",input=fixture.encode())
            dump=run("exec","-T","db","pg_dump","-U","openclubmanager","-d","openclubmanager","-Fc").stdout
            archive=run("exec","-T","app","tar","-C","/data","-czf","-","receipts").stdout
            run("exec","-T","db","pg_restore","-U","openclubmanager","-d","redux_restore_qa","--no-owner","--exit-on-error",input=dump)
            run("exec","-T","app","mkdir","-p","/tmp/restore-test")
            run("exec","-T","app","tar","-C","/tmp/restore-test","-xzf","-",input=archive)
            check_fixture="""import hashlib,os
os.environ.setdefault('DJANGO_SETTINGS_MODULE','config.settings')
import django
django.setup()
from decimal import Decimal
from django.utils import timezone
from club.models import Club
from ledger.models import Document
from ledger.services import document_path,summary
c=Club.objects.get(name='Synthetic backup verification')
d=Document.objects.get(club=c)
assert hashlib.sha256(document_path(d).read_bytes()).hexdigest()==d.sha256
assert summary(c,timezone.localdate().year)['balance']==Decimal('12.50')
"""
            run("exec","-T","-e","POSTGRES_DB=redux_restore_qa","-e","REDUX_RECEIPT_ROOT=/tmp/restore-test/receipts","app","python",input=check_fixture.encode())
            print("Isolated Redux restore: matching receipt hash and financial balance verified.",flush=True)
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
