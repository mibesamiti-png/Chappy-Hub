# DeepSeek・共同開発 初期候補

基盤PR #9 (92ff41432707108315724752dfe9bc39144d38fe) から分岐。PR #9、main、公開版、開発版更新マニフェストは変更しない。

- DeepSeek Responses 接続、UTF-8、SSE、モデル・推論強度、出力上限、API報告利用量、残高取得。既存Provider型契約と構造互換。推論前後の利用量フック。
- 独立日本語接続GUI。APIキーはマスク付き入力欄と貼り付けボタン。今回は保存しない。送信前に有料推論1回を承認。最大出力512。失敗時の自動再送なし。通信中停止は次の受信境界まで遅れる場合がある。
- 共同開発の初期関数: 2参加者で案→レビュー→改訂の最大3回。毎回送信先・送信本文を明示承認。会話履歴やツール権限・資格情報を自動共有しない。実AI同士の通信は未検証、現段階は人工コールバック。共同作業のツール呼出し・履歴保存・並列GUI統合はまだ未実装。

次: DPAPI別保存、料金算定/共有予算、ツール形式変換（DeepSeekのfunction schemaとreasoning再送規則を確認）、画像入力、基盤GUIのプロバイダ選択、実AIによる有限レビューの検証。AI生成コード実行の隔離未導入を維持する。

公式仕様: https://api-docs.deepseek.com/api/create-response/ と https://api-docs.deepseek.com/guides/responses_api/ 。

実機試験: リポジトリのルートで python dev_deepseek_probe.py。APIキーを貼り付け、残高確認、Flash/noneで1回送信。ユーザーのキーや残高はCIに渡さない。
