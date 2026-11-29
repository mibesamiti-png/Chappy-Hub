"""Persistent Lab conversations, independent of the original GPT vault."""
from datetime import datetime
from uuid import uuid4
from copy import deepcopy

class LabChats:
    def __init__(self,vault):self.vault=vault
    def _state(self):
        s=self.vault.load();s.setdefault("chats",{})
        if not isinstance(s["chats"],dict):raise ValueError("invalid chat store")
        return s
    def list(self):return self._state()["chats"]
    def selected(self):
        s=self._state()
        return s.get("selected") if s.get("selected") in s["chats"] else next(iter(s["chats"]),None)
    def create(self,name):
        name=name.strip()
        if not name or len(name)>100:raise ValueError("会話名は1～100文字")
        s=self._state()
        if len(s["chats"])>=500:raise ValueError("会話数の上限です")
        cid=uuid4().hex;s["chats"][cid]={"name":name,"messages":[],"draft":""};s["selected"]=cid
        self.vault.save(s);return cid
    def select(self,cid):
        s=self._state()
        if cid not in s["chats"]:raise ValueError("会話が見つかりません")
        s["selected"]=cid;self.vault.save(s)
    def rename(self,cid,name):
        name=name.strip()
        if not name or len(name)>100:raise ValueError("会話名は1～100文字")
        s=self._state();s["chats"][cid]["name"]=name;self.vault.save(s)
    def draft(self,cid,text):
        if len(text)>30000:raise ValueError("下書き上限")
        s=self._state();s["chats"][cid]["draft"]=text;self.vault.save(s)
    def append(self,cid,records):
        s=self._state();items=s["chats"][cid]["messages"]
        if len(items)+len(records)>600 or sum(len(x["content"]) for x in items+records)>800000:
            raise ValueError("会話保存上限。新しい会話を作成してください")
        for r in records:
            if r["role"] not in ("user","assistant") or not isinstance(r["content"],str):
                raise ValueError("invalid record")
        items.extend(deepcopy(records));self.vault.save(s)
    def history(self,cid,provider,model):
        # Only explicit single-provider exchanges are replayed. Never implicitly
        # share another provider's outputs or old imported transcripts.
        return [{"role":r["role"],"content":r["content"]} for r in self.list()[cid]["messages"]
                if r.get("provider")==provider and r.get("model")==model and r.get("kind")=="single"]
    def import_gpt(self,name,records):
        if not isinstance(records,list) or len(records)>600:raise ValueError("会話の形式・容量を確認してください")
        clean=[]
        for r in records:
            if r.get("role") in ("user","assistant") and isinstance(r.get("content"),str):
                clean.append({"role":r["role"],"content":r["content"],"provider":"GPT","kind":"imported","model":""})
        if sum(len(r["content"]) for r in clean)>800000:raise ValueError("会話保存上限")
        name=name.strip()[:100]
        if not name:raise ValueError("会話名が不正です")
        s=self._state()
        if len(s["chats"])>=500:raise ValueError("会話数の上限です")
        cid=uuid4().hex;s["chats"][cid]={"name":name,"messages":clean,"draft":""};s["selected"]=cid
        self.vault.save(s);return cid
