[![體驗 Dify Cloud](../../images/GitHub_README_if.png)](https://cloud.dify.ai)

<h1 align="center">用 Dify 打造 AI 應用程式</h1>

<p align="center">Dify 是用來開發與執行 AI 應用程式的開源平台。你可以在視覺化畫布上串接模型、自己的資料和工具，再將成果發布為網頁應用程式，或透過程式碼呼叫。</p>

<p align="center">
  <strong><a href="https://cloud.dify.ai">體驗 Dify Cloud</a></strong> ·
  <strong><a href="#使用-docker-compose-自行部署">自行部署</a></strong> ·
  <a href="https://docs.dify.ai/zh/home">使用文件</a> ·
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
    <strong>繁體中文</strong> ·
    <a href="../zh-CN/README.md">简体中文</a> ·
    <a href="../ja-JP/README.md">日本語</a> ·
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

## 用 Dify 可以做什麼

<table>
<tr>
<td width="50%" valign="middle">

### 視覺化工作流程

根據客服工單撰寫回覆草稿。工作流程會先將客戶的問題分類，再依類別走不同的分支，產生草稿後暫停，等待客服人員審核。你可以排程執行工作流程，或透過 Webhook 觸發。

[工作流程指南](https://docs.dify.ai/zh/self-host/use-dify/build/workflow-chatflow)

</td>
<td width="50%">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Workflow@2x.png">
    <img src="../../web/public/screenshots/light/Workflow@2x.png" alt="工作流程編輯器中的節點選擇器與測試執行結果" width="100%">
  </picture>
</td>
</tr>
<tr>
<td width="50%" valign="middle">

### Agent 與工具

把比較旅遊方案、撰寫並儲存報告等任務交給 Agent。你可以為它新增技能，串接 MCP 伺服器或自己的 API。Agent 能在沙箱中執行指令、處理檔案。你可以將 Agent 發布為對話應用程式，或設為工作流程中的一個節點。

[Dify Agent](https://docs.dify.ai/zh/self-host/use-dify/build/new-agent/overview) · [Dify Marketplace](https://marketplace.dify.ai/?category=tool)

</td>
<td width="50%">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Agent@2x.png">
    <img src="../../web/public/screenshots/light/Agent@2x.png" alt="Agent 編輯器中的工具清單與對話預覽" width="100%">
  </picture>
</td>
</tr>
<tr>
<td width="50%" valign="middle">

### 知識庫與檢索增強生成（RAG）

建立一個能根據產品手冊回答問題的客服助理。匯入檔案或網頁，選擇分段和建立索引的方式，再輸入問題，測試能檢索到哪些段落。

[知識庫指南](https://docs.dify.ai/zh/self-host/use-dify/knowledge/knowledge-pipeline/readme)

</td>
<td width="50%">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Pipeline@2x.png">
    <img src="../../web/public/screenshots/light/Pipeline@2x.png" alt="知識庫處理流程從檔案與網頁擷取文字，再將文字分段" width="100%">
  </picture>
</td>
</tr>
<tr>
<td width="50%" valign="middle">

### 對話式應用程式

用 Chatflow 建立能記住對話內容的應用程式。顧客查詢訂單後，可以接著問「什麼時候會到？」，無須再次提供訂單編號。

[Chatflow 指南](https://docs.dify.ai/zh/self-host/use-dify/build/workflow-chatflow)

</td>
<td width="50%">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Chatflow@2x.png">
    <img src="../../web/public/screenshots/light/Chatflow@2x.png" alt="可即時預覽對話的 Chatflow 畫布" width="100%">
  </picture>
</td>
</tr>
<tr>
<td width="50%" valign="middle">

### 模型與提示詞

用同一組翻譯提示詞測試不同的模型。將原文和目標語言設為變數，比較由服務商代管或自行部署的模型所產生的譯文。

[模型供應商](https://docs.dify.ai/zh/self-host/use-dify/workspace/model-providers)

</td>
<td width="50%">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/TextGenerator@2x.png">
    <img src="../../web/public/screenshots/light/TextGenerator@2x.png" alt="提示詞編輯器中的變數與翻譯預覽" width="100%">
  </picture>
</td>
</tr>
</table>

### 發布與監控

- 將應用程式發布到網路上，在網站嵌入聊天機器人，或透過 [API](https://docs.dify.ai/zh/api-reference/guides/workflow) 呼叫工作流程。
- 查看執行記錄、延遲時間和 Token 用量，找出耗時的步驟。使用 [Opik](https://docs.dify.ai/zh/self-host/use-dify/monitor/integrations/integrate-opik)、[Langfuse](https://docs.dify.ai/zh/self-host/use-dify/monitor/integrations/integrate-langfuse) 或 [Arize Phoenix](https://docs.dify.ai/zh/self-host/use-dify/monitor/integrations/integrate-phoenix) 追蹤請求。

## 快速開始

透過 [Dify Cloud](https://cloud.dify.ai) 體驗 Dify，無須管理伺服器。你可以[比較方案](https://dify.ai/pricing)或[聯絡雲端服務支援團隊](mailto:cloud@dify.ai?subject=%5BGitHub%5DDify%20Cloud%20Support)。

使用 Docker Compose 在自己的基礎設施上部署 Dify 社群版。如需單一登入（SSO）、角色型存取控制或專屬支援，請參閱 [Dify Enterprise](https://dify.ai/dify-enterprise)。

### 使用 Docker Compose 自行部署

至少需要 2 個 CPU 核心和 4 GiB 記憶體。請確認 [Docker](https://docs.docker.com/get-docker/) 常駐程式正在執行，並安裝 Docker Compose v2.35.0 或更新版本以及 OpenSSL。

**全新安裝**時，請在儲存庫根目錄執行以下指令。如果要升級現有部署，請保留原本的 `.env` 檔案，並按照[升級指南](../../docker/README.md#review-configuration-after-an-upgrade)操作。

```bash
cd docker
cp .env.example .env
openssl rand -hex 32
```

在 `.env` 中，將 `DIFY_AGENT_LOCAL_SANDBOX_AUTH_TOKEN` 設為剛才產生的值。使用隨附的服務時，請保留 `COMPOSE_PROFILES` 的預設值。接著在同一個 `docker` 目錄中啟動服務並檢查狀態。

```bash
docker compose up -d
docker compose ps --all
```

服務就緒後，開啟 [http://localhost/install](http://localhost/install) 完成初始設定。`init_permissions` 服務只會執行一次，結束代碼為 `0` 表示正常。

[Docker 設定](../../docker/README.md#configure-dify) · [疑難排解](../../docker/README.md#troubleshoot-setup-and-configuration) · [進階設定](ADVANCED_SETUP.md) · [從原始碼執行](https://docs.dify.ai/zh/self-host/deploy/advanced-deployments/local-source-code)

## 參與貢獻

閱讀[貢獻指南](CONTRIBUTING.md)，瀏覽[適合新手的議題](https://github.com/langgenius/dify/issues?q=is%3Aissue%20state%3Aopen%20label%3A%22good%20first%20issue%22)。若要新增或更新翻譯，請參閱[國際化指南](../../web/i18n/README.md)。

<a href="https://github.com/langgenius/dify/graphs/contributors">
  <img alt="Dify 貢獻者" src="https://contrib.rocks/image?repo=langgenius/dify" />
</a>

## 社群與支援

歡迎在 [GitHub Discussions](https://github.com/langgenius/dify/discussions) 或 [Discord](https://discord.gg/FngNHpbcY7) 提問、分享你的應用程式。請在 [GitHub Issues](https://github.com/langgenius/dify/issues) 回報可重現的錯誤。

[版本資訊](https://github.com/langgenius/dify/releases) · [X](https://x.com/dify_ai) · [LinkedIn](https://www.linkedin.com/company/langgenius/) · [Reddit](https://reddit.com/r/difyai)

## 資訊安全

請透過 GitHub Security Advisories 私下回報漏洞。請遵循我們的[安全政策](../../SECURITY.md)，避免在公開的議題、討論或拉取請求中揭露漏洞細節。

## 授權條款

[Dify 開源授權條款](../../LICENSE) 以 Apache 2.0 為基礎，另訂有附加條件。
