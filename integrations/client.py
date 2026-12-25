import json
import os
import uuid
from datetime import date
from urllib.request import Request, build_opener, HTTPRedirectHandler

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None

def request(resource,data=None):
    url=os.environ["REDUX_INTERNAL_URL"].rstrip("/")+"/api/v1/"+resource+"/"
    req=Request(url,data=json.dumps(data).encode() if data is not None else None,headers={"Authorization":"Bearer "+os.environ["REDUX_API_TOKEN"],"Content-Type":"application/json","Host":os.environ["CLUB_DOMAIN"]})
    with build_opener(NoRedirect()).open(req,timeout=15) as result:
        return json.load(result)

def proposal(kind,amount,account,text,demand="",request_id=None):
    data={"kind":kind,"amount":amount,"account":account,"text":text,"date":date.today().isoformat(),"method":"transfer","demands":[demand] if demand else [],"request_id":str(request_id or uuid.uuid4())}
    result=request("proposals",data)
    result["confirmation_url"]="https://"+os.environ["CLUB_DOMAIN"]+result["confirmation_path"]
    return result
