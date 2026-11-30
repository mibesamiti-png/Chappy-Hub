# AI通信品質改善 — 共同容量実験 CQ-01 Rev.1
2026-11-30 / EXPERIMENT_ONLY / 上限未決定

## 基準・決定
Hub QA-01 H05署名統合 232ccbe78a039574241abf5f39752689be4e3f00、Lab L04 PR93 a610b44b0643dd7e2a81d18cee47e01915528ee2 を保存。Lab CI46435624503両OS成功。旧H06 PR39 3f8a7453bef773b9c7dd763cb9705383104078fe はCI成功でもユーザー指摘により正式採用停止（120/180目標・数値glyph禁止を承認しない）。JI-01 FAIL_SAFE_STOPを維持。QA-01実機/Q4未完了。
Lab監査 c4d44f23b1112d845b73e72082123610e7be0e0e を採用。既存契約の文字数、UTF8/ASCII、wrapper、wireを別単位として扱う。300/600/1000は実験値であり採用値でない。自然文の短さ・数字文字有無を品質指標にしない。型付き事実/単位/権限/終了条件は厳密。旧HLT v1/legacy PR47の記録とhash/検証は維持。

## CQ1 実測 (製品変更なし)
Hub: 既存Labの人工kernel fixtureをexact pin、各stageの実payloadを使い、299/300/301/309/600/1000 codepoints、ASCII、日本語、補助面絵文字、単一fieldと全対象fieldを比較。既存Hub validator, Lab実kernel受理/拒否、実際の保存wrapper byte、署名済tick、次stage context、receipt再包絡（受理できた範囲）、ASCII/UTF8差を記録する。失敗fixtureは隔離、実験用のみ。現在のCIとの差分は監査のみ。
Lab: 同じfixtureを使い、旧契約境界と保存wrapper、次stage request/receiptの最大伝搬量を確認。候補B 600/1000 field上限と候補C aggregate canonical budgetで、各stageのworst-caseと実際の必要文量を比較。新validatorの製品導入はまだ禁止。検証済みfixture/サイズ/処理段階/拒否理由/未確認を報告。
Cの総量案を優先比較するが、上限は測定結果の最小余裕から決める。構造化事実と自由文の混在、次stageの重複contextを考慮。引用と参照は完全解決可能な場合のみ。自然文の意味品質は人工チェックリストで保持確認、実AI品質・tokenizer実測は未確認ならそのまま。独自言語は対象外。

## CQ2 合意・実装の開始条件
両監査の実測を照合し、stage別/aggregate上限、計測単位、version識別・mixed拒否、旧記録、前claim拒否、受理後不確定停止、token予約/不足停止を共同固定してから実装。既存65536 wire、40tick/10決定/1800秒・既承認token枠、私有データ隔離、研究/2026ロックを維持。旧v1を無断再解釈しない。文字数理由での自動切詰め/修復/再送なし。token予約精度が未証明なら安全側で記録。
CQ1の停止条件：固定比較表・実stage結果・未測定項目・次設計候補が揃ったら終了。無制限の最適化/実AI再試行なし。
