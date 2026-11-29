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
