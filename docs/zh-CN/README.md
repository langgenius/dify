<h1 align="center">用 Dify 构建 AI 智能体和工作流</h1>

<p align="center">Dify 是开源的 AI 应用开发平台。用画布连接模型、工具和数据，发布 Web 应用或 API。</p>

<p align="center">
  <strong><a href="https://cloud.dify.ai">体验 Dify Cloud</a></strong> ·
  <strong><a href="#使用-docker-compose-自托管">用 Docker 自托管</a></strong> ·
  <a href="https://docs.dify.ai/zh/home">文档</a>
</p>

<p align="center">
  <a href="https://cloud.dify.ai"><img src="../../images/GitHub_README_if.png" alt="体验 Dify Cloud" width="500"></a>
</p>

<p align="center">
  <sub>
    <a href="../../README.md">English</a> ·
    <a href="../zh-TW/README.md">繁體中文</a> ·
    <strong>简体中文</strong> ·
    <a href="../ja-JP/README.md">日本語</a> ·
    <a href="../es-ES/README.md">Español</a> ·
    <a href="../fr-FR/README.md">Français</a> ·
    <a href="../ko-KR/README.md">한국어</a> ·
    <a href="../ar-SA/README.md">العربية</a> ·
    <a href="../tr-TR/README.md">Türkçe</a> ·
    <a href="../vi-VN/README.md">Tiếng&nbsp;Việt</a><br>
    <a href="../de-DE/README.md">Deutsch</a> ·
    <a href="../it-IT/README.md">Italiano</a> ·
    <a href="../pt-BR/README.md">Português&nbsp;(Brasil)</a> ·
    <a href="../sl-SI/README.md">Slovenščina</a> ·
    <a href="../bn-BD/README.md">বাংলা</a> ·
    <a href="../hi-IN/README.md">हिन्दी</a> ·
    <a href="../id-ID/README.md">Bahasa&nbsp;Indonesia</a> ·
    <a href="../tlh/README.md">tlhIngan&nbsp;Hol</a>
  </sub>
</p>

## 快速开始

在 [Dify Cloud](https://cloud.dify.ai) 或[自己的服务器](#使用-docker-compose-自托管)上[搭建第一个工作流](https://docs.dify.ai/zh/quick-start)，把一份文档改写成适合不同社交平台的帖子。

## 用 Dify 能做什么

[工作流](#用工作流自动处理任务) · [智能体](#为智能体接入工具) · [知识库与 RAG](#用知识库回答问题rag) · [对话应用](#在多轮对话中保留上下文) · [模型与提示词](#比较模型和提示词) · [发布与监控](#发布和监控应用)

### 用工作流自动处理任务

根据客服工单起草回复。工作流先对客户请求进行分类，再转到相应分支生成草稿，随后暂停，等待人工审核。你可以定时运行工作流，也可以通过 Webhook 触发。 [工作流指南](https://docs.dify.ai/zh/self-host/use-dify/build/workflow-chatflow)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Workflow@2x.png">
    <img src="../../web/public/screenshots/light/Workflow@2x.png" alt="工作流编辑器中的节点选择器和试运行详情" width="520">
  </picture>
</p>

### 为智能体接入工具

让智能体比较出行方案并保存报告。你可以为它添加技能，接入 MCP 服务器或自己的 API。智能体能在沙箱中运行命令、处理文件，既能独立提供对话服务，也能作为工作流节点运行。 [Dify Agent](https://docs.dify.ai/zh/self-host/use-dify/build/new-agent/overview) · [Dify Marketplace](https://marketplace.dify.ai/?category=tool)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Agent@2x.png">
    <img src="../../web/public/screenshots/light/Agent@2x.png" alt="Agent 编辑器中的工具列表和对话预览" width="520">
  </picture>
</p>

### 用知识库回答问题（RAG）

搭建一个根据产品手册回答问题的客服助手。导入文件或网页，选择分段方式和索引方法，再输入问题，测试能检索到哪些段落。 [知识库指南](https://docs.dify.ai/zh/self-host/use-dify/knowledge/knowledge-pipeline/readme)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Pipeline@2x.png">
    <img src="../../web/public/screenshots/light/Pipeline@2x.png" alt="知识流水线从文件和网页中提取文本并分段" width="520">
  </picture>
</p>

### 在多轮对话中保留上下文

用 Chatflow 构建能记住上下文的对话应用。客户查询订单后，可以直接追问“什么时候能到？”，无需再次提供订单号。 [Chatflow 指南](https://docs.dify.ai/zh/self-host/use-dify/build/workflow-chatflow)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Chatflow@2x.png">
    <img src="../../web/public/screenshots/light/Chatflow@2x.png" alt="带有实时对话预览的 Chatflow 画布" width="520">
  </picture>
</p>

### 比较模型和提示词

用同一条翻译提示词测试不同模型。将原文和目标语言设为变量，比较托管模型或自部署模型给出的译文。 [模型供应商](https://docs.dify.ai/zh/self-host/use-dify/workspace/model-providers)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/TextGenerator@2x.png">
    <img src="../../web/public/screenshots/light/TextGenerator@2x.png" alt="提示词编辑器中的变量和翻译预览" width="520">
  </picture>
</p>

### 发布和监控应用

- 发布 Web 应用，在网站中嵌入聊天机器人，或通过 [API](https://docs.dify.ai/zh/api-reference/guides/workflow) 调用工作流。
- 查看运行日志、延迟和 Token 用量，找出耗时较长的步骤。使用 [Opik](https://docs.dify.ai/zh/self-host/use-dify/monitor/integrations/integrate-opik)、[Langfuse](https://docs.dify.ai/zh/self-host/use-dify/monitor/integrations/integrate-langfuse) 或 [Arize Phoenix](https://docs.dify.ai/zh/self-host/use-dify/monitor/integrations/integrate-phoenix) 追踪请求。

## 使用 Docker Compose 自托管

至少需要 2 个 CPU 核心和 4 GiB 内存。请确保 [Docker](https://docs.docker.com/get-docker/) 守护进程正在运行，并安装 Docker Compose v2.35.0 或更高版本以及 OpenSSL。

**全新安装**时，请在仓库根目录运行以下命令。如果要升级现有部署，请保留原有的 `.env` 文件，并按照[升级指南](../../docker/README.md#review-configuration-after-an-upgrade)操作。

```bash
cd docker
cp .env.example .env
openssl rand -hex 32
```

在 `.env` 中，将 `DIFY_AGENT_LOCAL_SANDBOX_AUTH_TOKEN` 设为刚生成的值。使用随附的服务时，请保留 `COMPOSE_PROFILES` 的默认值。接着在同一个 `docker` 目录下启动服务并检查其状态。

```bash
docker compose up -d
docker compose ps --all
```

服务就绪后，打开 [http://localhost/install](http://localhost/install) 完成初始设置。`init_permissions` 服务只运行一次，以状态码 `0` 退出表示正常。

[Docker 配置](../../docker/README.md#configure-dify) · [故障排查](../../docker/README.md#troubleshoot-setup-and-configuration) · [高级设置](ADVANCED_SETUP.md) · [从源码运行](https://docs.dify.ai/zh/self-host/deploy/advanced-deployments/local-source-code)

使用 Docker Compose 在自己的基础设施上部署 Dify 社区版。如需单点登录（SSO）、基于角色的访问控制或专属支持，请了解 [Dify Enterprise](https://dify.ai/dify-enterprise)。

## 社区与支持

欢迎在 [GitHub Discussions](https://github.com/langgenius/dify/discussions) 或 [Discord](https://discord.gg/FngNHpbcY7) 提问、分享你的应用。请在 [GitHub Issues](https://github.com/langgenius/dify/issues) 报告可复现的问题。

使用 [Dify Cloud](https://cloud.dify.ai) 即可体验 Dify，无需管理服务器。你可以[比较套餐](https://dify.ai/pricing)或[联系云服务支持团队](mailto:cloud@dify.ai?subject=%5BGitHub%5DDify%20Cloud%20Support)。

[版本说明](https://github.com/langgenius/dify/releases) · [Dify.ai](https://dify.ai) · [Dify Marketplace](https://marketplace.dify.ai)

<p align="center">
  <a href="https://www.star-history.com/langgenius/dify">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/badge?repo=langgenius/dify&amp;type=rank&amp;theme=dark">
      <img src="https://api.star-history.com/badge?repo=langgenius/dify&amp;type=rank" alt="Star History Rank" width="162" height="48">
    </picture>
  </a>
</p>

<p align="center">
  <a href="https://discord.gg/FngNHpbcY7" title="Discord · Dify"><img src="https://img.shields.io/badge/%20-5865F2?logo=discord&amp;logoColor=white" alt="Discord" width="40" height="32"></a>&nbsp;&nbsp;
  <a href="https://reddit.com/r/difyai" title="Reddit · r/difyai"><img src="https://img.shields.io/badge/%20-D93A00?logo=reddit&amp;logoColor=white" alt="Reddit" width="40" height="32"></a>&nbsp;&nbsp;
  <a href="https://x.com/dify_ai" title="X · @dify_ai"><img src="https://img.shields.io/badge/%20-18181B?logo=x&amp;logoColor=white" alt="X" width="40" height="32"></a>&nbsp;&nbsp;
  <a href="https://www.linkedin.com/company/langgenius/" title="LinkedIn · LangGenius"><img src="https://custom-icon-badges.demolab.com/badge/%20-0A66C2?logo=linkedin-white&amp;logoColor=fff" alt="LinkedIn" width="40" height="32"></a>
</p>

## 参与贡献

阅读[贡献指南](CONTRIBUTING.md)，浏览[适合新手的议题](https://github.com/langgenius/dify/issues?q=is%3Aissue%20state%3Aopen%20label%3A%22good%20first%20issue%22)。如需添加或更新翻译，请参阅[国际化指南](../../web/i18n/README.md)。

<a href="https://github.com/langgenius/dify/graphs/contributors">
  <img alt="Dify 贡献者" src="https://contrib.rocks/image?repo=langgenius/dify" />
</a>

## 安全

请通过 GitHub Security Advisories 私下报告漏洞。遵循我们的[安全政策](../../SECURITY.md)，不要在公开的议题、讨论或拉取请求中披露漏洞细节。

## 许可证

[Dify 开源许可证](../../LICENSE) 在 Apache 2.0 的基础上增加了附加条款。
