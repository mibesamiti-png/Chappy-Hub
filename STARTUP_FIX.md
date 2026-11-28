# Chappy Hub v0.06.1 起動修正

## 修正内容

v0.06では `run.bat` が直接 `py main.py` を実行していたため、
PySide6をまだインストールしていないPCでは

`ModuleNotFoundError: No module named 'PySide6'`

で終了していました。

v0.06.1では `run.bat` をダブルクリックするだけで:

1. `.venv` が無ければ自動作成
2. PySide6など必要ライブラリを自動インストール
3. 同じ仮想環境のPythonでChappy Hubを起動

するように変更しました。

## 初回だけ

PySide6のダウンロードがあるため少し時間がかかります。
2回目以降は通常起動だけになります。

## まだ動かない場合

run.batの黒い画面に出たエラーをスクリーンショットで送ってください。
