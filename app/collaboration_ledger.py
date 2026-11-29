"""Local encrypted-vault ledger. Store usage facts, never credentials or prompts."""
from datetime import datetime
from decimal import Decimal
from uuid import uuid4
from app.deepseek_provider import usage_summary,estimate_usd

class Ledger:
    def __init__(self,vault):
        self.vault=vault
    def _rows(self):
        s=self.vault.load()
        rows=s.setdefault("requests",{})
        if not isinstance(rows,dict):raise ValueError("invalid ledger")
        return s,rows
    def begin(self,provider,model):
        s,rows=self._rows()
        if len(rows)>=50000:raise ValueError("ledger capacity reached; export/archive required")
        rid=uuid4().hex
        rows[rid]={"provider":provider,"model":model,"date":datetime.now().astimezone().date().isoformat(),
                   "state":"pending","usage":None,"cost_usd":None}
        self.vault.save(s)
        return rid
    def record(self,rid,response):
        s,rows=self._rows();row=rows[rid]
        if row["state"]!="pending":raise ValueError("duplicate accounting")
        usage=usage_summary(response)
        cost=estimate_usd(row["model"],usage) if row["provider"]=="DeepSeek" else None
        row.update(state="reported" if usage is not None else "unknown",usage=usage,
                   cost_usd=[str(x) for x in cost] if cost is not None else None)
        self.vault.save(s)
    def finish_unknown(self,rid):
        s,rows=self._rows()
        if rows[rid]["state"]=="pending":
            rows[rid]["state"]="unknown";self.vault.save(s)
    def totals(self):
        _,rows=self._rows()
        totals={}
        for row in rows.values():
            key=(row["date"],row["provider"],row["model"])
            t=totals.setdefault(key,{"requests":0,"unknown":0,"input_tokens":0,"output_tokens":0,
                                     "cached_tokens":0,"reasoning_tokens":0,"details_unknown":0,"cost_low":Decimal(0),"cost_high":Decimal(0)})
            t["requests"]+=1
            u=row["usage"]
            if u is None:t["unknown"]+=1
            else:
                for name in ("input_tokens","output_tokens","cached_tokens","reasoning_tokens"):
                    t[name]+=u[name] or 0
                if u["cached_tokens"] is None or u["reasoning_tokens"] is None:t["details_unknown"]+=1
            if row["cost_usd"] is not None:
                lo,hi=map(Decimal,row["cost_usd"]);t["cost_low"]+=lo;t["cost_high"]+=hi
        return totals

class AccountedParticipant:
    """One attempt per complete; unknown outcomes never retried."""
    def __init__(self,name,model,provider,ledger):
        self.name=name;self.model=model;self.provider=provider;self.ledger=ledger;self.current=None
        old=provider.on_response
        def record(r):
            self.ledger.record(self.current,r)
            old(r)
        provider.on_response=record
    async def complete(self,history,prompt,model,*,stopped,on_delta):
        if stopped():raise ValueError("stopped")
        self.current=self.ledger.begin(self.name,self.model)
        try:
            return await self.provider.complete(history,prompt,model,stopped=stopped,on_delta=on_delta)
        finally:
            self.ledger.finish_unknown(self.current)
            self.current=None

class ReviewArchive:
    """Separate encrypted vault. Save only explicitly enabled review records."""
    def __init__(self,vault):self.vault=vault
    def begin(self,task,mode,limit):
        s=self.vault.load();runs=s.setdefault("reviews",{})
        if len(runs)>=200:raise ValueError("review archive capacity reached")
        rid=uuid4().hex
        runs[rid]={"task":task,"mode":mode,"limit":limit,"records":[],"state":"running",
                   "date":datetime.now().astimezone().isoformat(timespec="seconds")}
        self.vault.save(s);return rid
    def append(self,rid,record):
        s=self.vault.load();s["reviews"][rid]["records"].append(dict(record));self.vault.save(s)
    def finish(self,rid,state):
        s=self.vault.load();s["reviews"][rid]["state"]=state;self.vault.save(s)
    def list(self):return list(self.vault.load().get("reviews",{}).values())
