[![Dify Cloud を試す](../../images/GitHub_README_if.png)](https://cloud.dify.ai)

<h1 align="center">Dify で AI アプリを作る</h1>

<p align="center">Dify は、AI アプリを開発・運用するためのオープンソースプラットフォームです。キャンバス上でモデル、手元のデータ、ツールをつなぎ、作成したアプリを Web で公開したり、コードから呼び出したりできます。</p>

<p align="center">
  <strong><a href="https://cloud.dify.ai">Dify Cloud を試す</a></strong> ·
  <strong><a href="#docker-compose-でセルフホスティング">セルフホスティング</a></strong> ·
  <a href="https://docs.dify.ai/ja/home">ドキュメント</a> ·
  <a href="https://marketplace.dify.ai">Marketplace</a> ·
  <a href="https://dify.ai">Dify.ai</a>
</p>

<p align="center">
  <a href="https://www.star-history.com/langgenius/dify">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/badge?repo=langgenius/dify&amp;type=rank&amp;theme=dark">
      <img src="https://api.star-history.com/badge?repo=langgenius/dify&amp;type=rank" alt="Star History Rank" width="162" align="middle">
    </picture>
  </a>
  <a href="https://discord.gg/FngNHpbcY7"><img src="https://img.shields.io/discord/1082486657678311454?logo=discord&amp;labelColor=%20%235462eb&amp;logoColor=%20%23f5f5f5&amp;color=%20%235462eb" alt="Discord" height="20" align="middle"></a>
  <a href="https://reddit.com/r/difyai"><img src="https://img.shields.io/reddit/subreddit-subscribers/difyai?style=plastic&amp;logo=reddit&amp;label=r%2Fdifyai&amp;labelColor=white" alt="Reddit" height="20" align="middle"></a>
  <a href="https://x.com/dify_ai"><img src="https://img.shields.io/twitter/follow/dify_ai?logo=X&amp;color=%20%23f5f5f5" alt="X" height="20" align="middle"></a>
  <a href="https://www.linkedin.com/company/langgenius/"><img src="https://custom-icon-badges.demolab.com/badge/LinkedIn-0A66C2?logo=linkedin-white&amp;logoColor=fff" alt="LinkedIn" height="20" align="middle"></a>
</p>

<p align="center">
  <sub>
    <a href="../../README.md">English</a> ·
    <a href="../zh-TW/README.md">繁體中文</a> ·
    <a href="../zh-CN/README.md">简体中文</a> ·
    <strong>日本語</strong> ·
    <a href="../es-ES/README.md">Español</a> ·
    <a href="../fr-FR/README.md">Français</a> ·
    <a href="../ko-KR/README.md">한국어</a> ·
    <a href="../ar-SA/README.md">العربية</a> ·
    <a href="../tr-TR/README.md">Türkçe</a> ·
    <a href="../vi-VN/README.md">Tiếng Việt</a> ·
    <a href="../de-DE/README.md">Deutsch</a> ·
    <a href="../it-IT/README.md">Italiano</a> ·
    <a href="../pt-BR/README.md">Português (Brasil)</a> ·
    <a href="../sl-SI/README.md">Slovenščina</a> ·
    <a href="../bn-BD/README.md">বাংলা</a> ·
    <a href="../hi-IN/README.md">हिन्दी</a> ·
    <a href="../id-ID/README.md">Bahasa Indonesia</a> ·
    <a href="../tlh/README.md">tlhIngan Hol</a>
  </sub>
</p>

## Dify で作れるもの

<table>
<tr>
<td width="50%" valign="middle">

### ビジュアルワークフロー

サポート窓口に届いた問い合わせを分類し、内容に応じて処理を分岐させ、返信の下書きを作成します。担当者が確認するまで処理を一時停止することもできます。ワークフローはスケジュールや Webhook で起動できます。

[ワークフローガイド](https://docs.dify.ai/ja/self-host/use-dify/build/workflow-chatflow)

</td>
<td width="50%">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Workflow@2x.png">
    <img src="../../web/public/screenshots/light/Workflow@2x.png" alt="ノードの選択画面とテスト実行の詳細を表示したワークフローエディター" width="100%">
  </picture>
</td>
</tr>
<tr>
<td width="50%" valign="middle">

### エージェントとツール

旅行プランを比較してレポートにまとめ、保存する作業をエージェントに任せてみましょう。スキルを追加したり、MCP サーバーや独自の API と連携させたりできます。エージェントはサンドボックス内でコマンドを実行し、ファイルを操作できます。チャットアプリとして公開できるほか、ワークフローの一部としても使えます。

[Dify Agent](https://docs.dify.ai/ja/self-host/use-dify/build/new-agent/overview) · [Dify Marketplace](https://marketplace.dify.ai/?category=tool)

</td>
<td width="50%">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Agent@2x.png">
    <img src="../../web/public/screenshots/light/Agent@2x.png" alt="ツール一覧とチャットのプレビューを表示したエージェントエディター" width="100%">
  </picture>
</td>
</tr>
<tr>
<td width="50%" valign="middle">

### ナレッジベースと検索拡張生成（RAG）

製品マニュアルに基づいて質問に答えるサポートアシスタントを作成できます。ファイルや Web ページを取り込み、テキストの分割方法とインデックスの作成方法を選びます。質問を入力すると、どの箇所が検索にヒットするかを確認できます。

[ナレッジベースガイド](https://docs.dify.ai/ja/self-host/use-dify/knowledge/knowledge-pipeline/readme)

</td>
<td width="50%">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Pipeline@2x.png">
    <img src="../../web/public/screenshots/light/Pipeline@2x.png" alt="ファイルや Web ページからテキストを抽出し、分割するナレッジパイプライン" width="100%">
  </picture>
</td>
</tr>
<tr>
<td width="50%" valign="middle">

### 対話型アプリ

チャットフローを使って、それまでのやり取りを覚えているアプリを作成できます。お客様が注文について問い合わせた後、注文番号をもう一度伝えなくても「いつ届きますか？」と続けて質問できます。

[チャットフローガイド](https://docs.dify.ai/ja/self-host/use-dify/build/workflow-chatflow)

</td>
<td width="50%">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Chatflow@2x.png">
    <img src="../../web/public/screenshots/light/Chatflow@2x.png" alt="会話をリアルタイムでプレビューできるチャットフローのキャンバス" width="100%">
  </picture>
</td>
</tr>
<tr>
<td width="50%" valign="middle">

### モデルとプロンプト

同じ翻訳プロンプトを複数のモデルで試してみましょう。原文と翻訳先の言語を変数にして、外部サービスや自分の環境で動かしているモデルの訳文を比較できます。

[モデルプロバイダー](https://docs.dify.ai/ja/self-host/use-dify/workspace/model-providers)

</td>
<td width="50%">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/TextGenerator@2x.png">
    <img src="../../web/public/screenshots/light/TextGenerator@2x.png" alt="変数と翻訳結果のプレビューを表示したプロンプトエディター" width="100%">
  </picture>
</td>
</tr>
</table>

### 公開とモニタリング

- Web アプリとして公開したり、サイトにチャットボットを埋め込んだり、[API](https://docs.dify.ai/ja/api-reference/guides/workflow) からワークフローを呼び出したりできます。
- 実行ログ、応答時間、トークン使用量を調べて、時間のかかるステップを特定できます。[Opik](https://docs.dify.ai/ja/self-host/use-dify/monitor/integrations/integrate-opik)、[Langfuse](https://docs.dify.ai/ja/self-host/use-dify/monitor/integrations/integrate-langfuse)、[Arize Phoenix](https://docs.dify.ai/ja/self-host/use-dify/monitor/integrations/integrate-phoenix) でリクエストを追跡できます。

## クイックスタート

[Dify Cloud](https://cloud.dify.ai) なら、サーバーを管理せずに Dify を試せます。[料金プランの比較](https://dify.ai/pricing)や[クラウドサポートへのお問い合わせ](mailto:cloud@dify.ai?subject=%5BGitHub%5DDify%20Cloud%20Support)もご利用ください。

Docker Compose を使えば、自分の環境で Dify Community Edition を実行できます。シングルサインオン（SSO）、ロールベースのアクセス制御、専任サポートが必要な場合は [Dify Enterprise](https://dify.ai/dify-enterprise) をご覧ください。

### Docker Compose でセルフホスティング

最低でも CPU 2 コアと 4 GiB のメモリが必要です。[Docker](https://docs.docker.com/get-docker/) デーモンが起動していることと、Docker Compose v2.35.0 以降および OpenSSL がインストールされていることを確認してください。

**新規インストール**の場合は、リポジトリのルートディレクトリで以下のコマンドを実行します。アップグレードする場合は、既存の `.env` を残し、[アップグレードガイド](../../docker/README.md#review-configuration-after-an-upgrade)に従ってください。

```bash
cd docker
cp .env.example .env
openssl rand -hex 32
```

`.env` の `DIFY_AGENT_LOCAL_SANDBOX_AUTH_TOKEN` に、先ほど生成した値を設定します。同梱のサービスを使う場合は、`COMPOSE_PROFILES` の既定値を変更しないでください。同じ `docker` ディレクトリでサービスを起動し、状態を確認します。

```bash
docker compose up -d
docker compose ps --all
```

サービスの準備が整ったら、[http://localhost/install](http://localhost/install) を開いて初期設定を完了します。`init_permissions` サービスは一度だけ実行され、終了コード `0` で正常に終了します。

[Docker の設定](../../docker/README.md#configure-dify) · [トラブルシューティング](../../docker/README.md#troubleshoot-setup-and-configuration) · [詳細設定](ADVANCED_SETUP.md) · [ソースコードからの実行](https://docs.dify.ai/ja/self-host/deploy/advanced-deployments/local-source-code)

## 開発への参加

[コントリビューションガイド](CONTRIBUTING.md)を読み、[初めての方におすすめの Issue](https://github.com/langgenius/dify/issues?q=is%3Aissue%20state%3Aopen%20label%3A%22good%20first%20issue%22) をご覧ください。翻訳の追加や更新については[国際化ガイド](../../web/i18n/README.md)を参照してください。

<a href="https://github.com/langgenius/dify/graphs/contributors">
  <img alt="Dify のコントリビューター" src="https://contrib.rocks/image?repo=langgenius/dify" />
</a>

## コミュニティとサポート

質問や作成したアプリの共有には [GitHub Discussions](https://github.com/langgenius/dify/discussions) や [Discord](https://discord.gg/FngNHpbcY7) をご利用ください。再現可能な不具合は [GitHub Issues](https://github.com/langgenius/dify/issues) で報告してください。

[リリースノート](https://github.com/langgenius/dify/releases) · [X](https://x.com/dify_ai) · [LinkedIn](https://www.linkedin.com/company/langgenius/) · [Reddit](https://reddit.com/r/difyai)

## セキュリティ

脆弱性は GitHub Security Advisories から非公開で報告してください。[セキュリティポリシー](../../SECURITY.md)に従い、公開の Issue、ディスカッション、プルリクエストには詳細を記載しないでください。

## ライセンス

[Dify オープンソースライセンス](../../LICENSE)は、Apache 2.0 に独自の条件を追加したものです。
