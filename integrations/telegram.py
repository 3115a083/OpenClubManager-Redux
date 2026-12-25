"""Private-chat-only Telegram client. Never books directly."""
import json
import os
import time
import uuid
from urllib.request import Request,build_opener
from .client import NoRedirect,request,proposal

def telegram(method,data):
    endpoint="https://api.telegram.org/bot"+os.environ["TELEGRAM_BOT_TOKEN"]+"/"+method
    with build_opener(NoRedirect()).open(Request(endpoint,data=json.dumps(data).encode(),headers={"Content-Type":"application/json"}),timeout=45) as response:
        result=json.load(response)
    if not result.get("ok"):raise ValueError("Telegram API failed")
    return result["result"]

def main():
    allowed=int(os.environ["TELEGRAM_CHAT_ID"])
    if allowed<=0:raise ValueError("Only positive private chat IDs are accepted.")
    offset=0
    while True:
        try:
            for u in telegram("getUpdates",{"offset":offset,"timeout":25,"allowed_updates":["message"]}):
                offset=u["update_id"]+1
                msg=u.get("message",{});chat=msg.get("chat",{})
                if chat.get("type")!="private" or chat.get("id")!=allowed or msg.get("from",{}).get("id")!=allowed:continue
                command=msg.get("text","").split(maxsplit=1)
                if not command:continue
                op=command[0].split("@")[0]
                try:
                    if op in ("/start","/help"):answer="/balance · /accounts · /dues\n/expense BETRAG KONTO-ID TEXT\n/payment BETRAG KONTO-ID FORDERUNGS-ID TEXT\nBuchung erst nach Bestätigung im Web."
                    elif op=="/balance":
                        s=request("summary");answer=f"Kontostand: {s['balance']} EUR\nOffen: {s['open']} EUR"
                    elif op=="/accounts":answer="\n".join(f"{a['name']}: {a['id']}" for a in request("accounts")["accounts"][:20]) or "Keine Konten"
                    elif op=="/dues":answer="\n".join(f"{d['due']}: {d['open']} EUR · {d['id']}" for d in request("dues")["dues"] if float(d["open"])>0)[:3500] or "Keine offenen Beiträge"
                    elif op in ("/expense","/payment"):
                        parts=command[1].split(maxsplit=3 if op=="/payment" else 2)
                        amount,account=parts[:2];demand=parts[2] if op=="/payment" else "";description=parts[-1]
                        result=proposal(op[1:],amount,account,description,demand,uuid.uuid5(uuid.NAMESPACE_URL,"telegram:"+str(allowed)+":"+str(u["update_id"])))
                        answer="Vorschlag: "+result["confirmation_url"]
                    else:continue
                except (ValueError,KeyError,IndexError,OSError):answer="Anfrage fehlgeschlagen. Eingaben und Berechtigung prüfen."
                telegram("sendMessage",{"chat_id":allowed,"text":answer[:4000],"link_preview_options":{"is_disabled":True}})
        except (OSError,ValueError,KeyError):
            time.sleep(10)

if __name__=="__main__":main()
