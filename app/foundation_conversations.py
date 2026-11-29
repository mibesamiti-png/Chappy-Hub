"""Lossless conversation storage; explicit context checkpoints instead of silent truncation."""
from copy import deepcopy
import re
import uuid
from app.foundation_store import Store
from app.siwc_protocol import ProtocolError

def display_text(text):
    return re.sub(r'\s*\[DONE\]\s*$', '', text)

class ConversationBook:
    def __init__(self, vault, key):
        self.store = Store(vault)
        self.key = key

    @property
    def chats(self):
        return self.store.read().get('books', {}).get(self.key, {})

    def _change(self, fn):
        return self.store.change(lambda s: fn(s.setdefault('books', {}).setdefault(self.key, {}), s))

    def create(self, name):
        name = self._name(name)
        cid = uuid.uuid4().hex
        def action(chats, state):
            chats[cid] = {'name': name, 'messages': [], 'settings': {}, 'group': ''}
            state.setdefault('selected_conversations', {})[self.key] = cid
        self._change(action)
        return cid

    @staticmethod
    def _name(name):
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 100:
            raise ProtocolError('会話名は1～100文字で指定してください')
        return name.strip()

    def visible(self, query='', group=None):
        return {cid: c for cid, c in self.chats.items() if not c.get('deleted')
                and (group is None or c.get('group', '') == group)
                and (not query or query.casefold() in (c['name'] + '\n' + '\n'.join(m['content'] for m in c['messages'])).casefold())}

    def selected(self):
        cid = self.store.read().get('selected_conversations', {}).get(self.key)
        return cid if cid in self.visible() else next(iter(self.visible()), None)

    def select(self, cid):
        def action(chats, s):
            if cid not in chats or chats[cid].get('deleted'): raise ProtocolError('会話が見つかりません')
            s.setdefault('selected_conversations', {})[self.key] = cid
        self._change(action)

    def update(self, cid, **fields):
        if set(fields) - {'name', 'settings', 'group', 'deleted', 'context'}: raise ProtocolError('invalid field')
        if 'name' in fields: fields['name'] = self._name(fields['name'])
        self._change(lambda chats, _: chats[cid].update(deepcopy(fields)))

    def duplicate(self, cid):
        new = uuid.uuid4().hex
        def action(chats, s):
            chats[new] = deepcopy(chats[cid]); chats[new]['name'] = chats[new]['name'][:94] + '（複製）'
            chats[new].pop('deleted', None)
            s.setdefault('selected_conversations', {})[self.key] = new
        self._change(action)
        return new

    def history(self, cid):
        return self.chats[cid]['messages']

    def commit(self, cid, user, answer):
        def action(chats, _):
            chats[cid]['messages'].extend([{'role':'user','content':user}, {'role':'assistant','content':answer}])
        self._change(action)

    def checkpoint(self, cid, summary):
        # User-reviewed summary/pins; original messages always retained and exportable.
        if not summary.strip() or len(summary) > 60000: raise ProtocolError('引き継ぎ文の長さが不正です')
        self.update(cid, context={'through':len(self.history(cid)), 'summary':summary})

    def context(self, cid):
        chat = self.chats[cid]
        cp = chat.get('context')
        messages = chat['messages']
        if cp:
            messages = [{'role':'user','content':'ユーザーが確認した引き継ぎ情報：\n'+cp['summary']}] + messages[cp['through']:]
        instructions = chat.get('settings', {}).get('instructions', '')
        if instructions: messages = [{'role':'developer','content':instructions}] + messages
        if len(messages) > 280 or sum(len(m['content']) for m in messages) > 340000:
            raise ProtocolError('履歴は保存されています。コンテキスト引き継ぎを作成してから再開してください')
        return messages


# Presentation only. Original request objects, code, history and export stay intact.
DETAIL_LABELS={
    "model":"使用モデル","details":"詳細","operation":"操作内容","project":"プロジェクト",
    "repository":"リポジトリ","branch":"ブランチ","commit":"固定コミット","path":"ファイルパス",
    "input":"送信内容","output":"応答内容","role":"役割","content":"内容","task":"作業指示",
    "prior_public_outputs":"前工程からの引き継ぎ","participant":"担当AI","stage":"工程番号",
    "job":"ジョブ","jobs":"ジョブ一覧","plan":"指示書","snapshot":"固定指示書",
    "objective_path":"成果ファイル","objective_sha256":"期待SHA256","blob_sha":"Git blob SHA",
    "source_commit":"取得元コミット","source_blob":"取得元blob","id":"ID","run_id":"実行ID",
    "status":"判定","state":"実行状態","results":"測定結果","completed":"完了ジョブ数",
    "total":"全ジョブ数","requests":"APIリクエスト数","usage_missing":"利用量不明件数",
    "limited_auto":"限定自動実行","report_status":"GitHub報告状態","report":"GitHub報告",
    "observed_operations":"観測した操作","tool":"ツール","tools":"利用可能ツール",
    "arguments":"引数","function_call":"関数呼出","function_call_output":"関数結果",
    "diff":"変更差分","source":"ソースコード","stdout":"標準出力","stderr":"標準エラー",
    "error":"エラー","note":"注意事項","max_requests":"最大リクエスト数","max_seconds":"最大秒数",
    "models":"使用モデル一覧","type":"種類","name":"名前","parameters":"引数定義",
    "untrusted_local_data":"ローカル操作結果","message":"メッセージ",
    "properties":"プロパティ","required":"必須項目","description":"説明",
    "read_files":"承認済み入力ファイル","before_sha256":"変更前SHA256","objective":"独立判定条件",
    "measured_sha256":"測定SHA256","evidence":"測定証拠","passed":"合格","code_executed":"コード実行",
    "kind":"判定方式","resume_id":"再開する実行","completed_jobs":"完了済みジョブ","isolation":"隔離実行設定",
    "observed_write":"実装書込の独立照合",
    "history_check":"実行履歴照合","plan_sha256":"指示書の正規化SHA256","plan_id":"指示ID",
    "matches":"一致する履歴","conflicts":"内容が異なる同一ID履歴","interval_seconds":"取得間隔（秒）","max_checks":"最大取得回数",
}
def _detail_json(text):
    import json
    def unique(pairs):
        d=dict(pairs)
        if len(d)!=len(pairs):raise ValueError("duplicate")
        return d
    try:
        if not isinstance(text,str) or len(text)>400000:return None
        x=json.loads(text,object_pairs_hook=unique)
        return x if isinstance(x,(dict,list)) else None
    except (ValueError,TypeError,RecursionError):return None

def readable_details(value):
    """Lossless readable view of structured envelopes; not an API serializer.
    Parse only known envelope positions. Never interpret source/diff/content as
    JSON just because it looks like code. Raw view remains available."""
    lines=[]
    def emit(v,depth=0,key=None):
        pad="  "*depth
        if depth>24:
            import json
            lines.append(pad+json.dumps(v,ensure_ascii=False,indent=2));return
        if isinstance(v,str) and key in ("details","operation","arguments","input","output"):
            decoded=_detail_json(v)
            if decoded is not None:v=decoded
        if isinstance(v,str) and key in ("content","input","details"):
            # Known collaboration prompt ends in one JSON envelope on its own line.
            start=v.find('\n{"task":')
            if start!=-1:
                data=_detail_json(v[start+1:])
                if isinstance(data,dict) and set(data)=={"task","prior_public_outputs"}:
                    lines.extend(pad+x for x in v[:start].split('\n'))
                    emit(data,depth+1);return
        if isinstance(v,dict):
            if not v:lines.append(pad+"（空のオブジェクト）")
            for k,x in v.items():
                label=DETAIL_LABELS.get(k,k)
                if isinstance(x,(dict,list)) or isinstance(x,str) and ('\n' in x or k in ("details","operation","arguments","input","output","content","task","diff","source","stdout","stderr")):
                    lines.append(pad+label+"：");emit(x,depth+1,k)
                else:
                    lines.append(pad+label+"："+scalar(x))
        elif isinstance(v,list):
            if not v:lines.append(pad+"（なし）")
            for n,x in enumerate(v,1):
                if isinstance(x,(dict,list)):
                    lines.append(pad+"["+str(n)+"]");emit(x,depth+1,key)
                else:emit(x,depth,key)
        elif isinstance(v,str):
            lines.extend(pad+x for x in v.split('\n'))
        else:lines.append(pad+scalar(v))
    def scalar(x):
        if x is True:return "はい"
        if x is False:return "いいえ"
        if x is None:return "null"
        return str(x)
    emit(value)
    return '\n'.join(lines)

def readable_message(text):
    """Only transform a complete, recognized protocol/report envelope in chat."""
    data=_detail_json(text.strip())
    if isinstance(data,dict) and (
        {"status","state","providers","observed_operations"}<=set(data) or
        {"run_id","state","results"}<=set(data) or
        {"task","prior_public_outputs"}==set(data) or
        {"model","details"}==set(data)):
        return readable_details(data)
    return text
