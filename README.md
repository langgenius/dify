<h1 align="center">Build AI agents and workflows with Dify</h1>

<p align="center">Use Dify’s open-source visual editor to connect models, tools, and data. Publish a web app or API.</p>

<p align="center">
  <strong><a href="https://cloud.dify.ai">Try Dify Cloud</a></strong> ·
  <strong><a href="#self-host-with-docker-compose">Self-host with Docker</a></strong> ·
  <a href="https://docs.dify.ai/en/home">Documentation</a>
</p>

<p align="center">
  <a href="https://cloud.dify.ai"><img src="./images/GitHub_README_if.png" alt="Try Dify Cloud" width="500"></a>
</p>

<p align="center">
  <sub>
    <strong>English</strong> ·
    <a href="docs/zh-TW/README.md">繁體中文</a> ·
    <a href="docs/zh-CN/README.md">简体中文</a> ·
    <a href="docs/ja-JP/README.md">日本語</a> ·
    <a href="docs/es-ES/README.md">Español</a> ·
    <a href="docs/fr-FR/README.md">Français</a> ·
    <a href="docs/ko-KR/README.md">한국어</a> ·
    <a href="docs/ar-SA/README.md">العربية</a> ·
    <a href="docs/tr-TR/README.md">Türkçe</a> ·
    <a href="docs/vi-VN/README.md">Tiếng&nbsp;Việt</a><br>
    <a href="docs/de-DE/README.md">Deutsch</a> ·
    <a href="docs/it-IT/README.md">Italiano</a> ·
    <a href="docs/pt-BR/README.md">Português&nbsp;(Brasil)</a> ·
    <a href="docs/sl-SI/README.md">Slovenščina</a> ·
    <a href="docs/bn-BD/README.md">বাংলা</a> ·
    <a href="docs/hi-IN/README.md">हिन्दी</a> ·
    <a href="docs/id-ID/README.md">Bahasa&nbsp;Indonesia</a> ·
    <a href="docs/tlh/README.md">tlhIngan&nbsp;Hol</a>
  </sub>
</p>

## Quick start

[Turn a document into social posts](https://docs.dify.ai/en/quick-start) with your first workflow on [Dify Cloud](https://cloud.dify.ai) or [your own server](#self-host-with-docker-compose).

## What you can build

[Workflows](#automate-tasks-with-workflows) · [Agents](#connect-agents-to-tools) · [Knowledge & RAG](#answer-questions-from-your-documents-rag) · [Chatflows](#keep-context-across-chat-messages) · [Models](#compare-models-and-prompts) · [Publishing](#publish-and-monitor-your-app)

### Automate tasks with workflows

Turn a support ticket into a draft reply. Route each request by topic and pause for a teammate to review the draft. Run workflows on a schedule or trigger them with a webhook. [Workflow guide](https://docs.dify.ai/en/self-host/use-dify/build/workflow-chatflow)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="web/public/screenshots/dark/Workflow@2x.png">
    <img src="web/public/screenshots/light/Workflow@2x.png" alt="Workflow editor with a node picker and test run details" width="520">
  </picture>
</p>

### Connect agents to tools

Ask an agent to compare travel options and save a report. Give it skills and connect MCP servers or your own APIs. It can run commands and work with files in its sandbox. Run the agent as a chat app or as a step in a workflow. [Dify Agent](https://docs.dify.ai/en/self-host/use-dify/build/new-agent/overview) · [Dify Marketplace](https://marketplace.dify.ai/?category=tool)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="web/public/screenshots/dark/Agent@2x.png">
    <img src="web/public/screenshots/light/Agent@2x.png" alt="Agent editor with a tool list and chat preview" width="520">
  </picture>
</p>

### Answer questions from your documents (RAG)

Build a support assistant that answers questions using your manuals. Import files or web pages, choose how to split and index them, then test which passages a search returns. [Knowledge guide](https://docs.dify.ai/en/self-host/use-dify/knowledge/knowledge-pipeline/readme)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="web/public/screenshots/dark/Pipeline@2x.png">
    <img src="web/public/screenshots/light/Pipeline@2x.png" alt="Knowledge pipeline with file and web sources, text extraction, and chunking" width="520">
  </picture>
</p>

### Keep context across chat messages

Build a chatflow that remembers details across messages. A customer can look up an order, then ask “When will it arrive?” without repeating the order number. [Chatflow guide](https://docs.dify.ai/en/self-host/use-dify/build/workflow-chatflow)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="web/public/screenshots/dark/Chatflow@2x.png">
    <img src="web/public/screenshots/light/Chatflow@2x.png" alt="Chatflow canvas with a live conversation preview" width="520">
  </picture>
</p>

### Compare models and prompts

Test a translation prompt with different models. Use variables for the text and target language, then compare translations from hosted models and models you run yourself. [Model providers](https://docs.dify.ai/en/self-host/use-dify/workspace/model-providers)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="web/public/screenshots/dark/TextGenerator@2x.png">
    <img src="web/public/screenshots/light/TextGenerator@2x.png" alt="Prompt editor with variables and a translation preview" width="520">
  </picture>
</p>

### Publish and monitor your app

- Publish a web app, embed a chatbot on your site, or call a workflow through the [API](https://docs.dify.ai/en/api-reference/guides/workflow).
- Use run logs to spot slow steps and check token usage. Trace requests with [Opik](https://docs.dify.ai/en/self-host/use-dify/monitor/integrations/integrate-opik), [Langfuse](https://docs.dify.ai/en/self-host/use-dify/monitor/integrations/integrate-langfuse), or [Arize Phoenix](https://docs.dify.ai/en/self-host/use-dify/monitor/integrations/integrate-phoenix).

## Self-host with Docker Compose

You need at least 2 CPU cores and 4 GiB of RAM, a running [Docker](https://docs.docker.com/get-docker/) daemon, Docker Compose v2.35.0 or later, and OpenSSL.

For a **new installation**, run these commands from the repository root. If you're upgrading, keep your existing `.env` and follow the [upgrade guide](docker/README.md#review-configuration-after-an-upgrade).

```bash
cd docker
cp .env.example .env
openssl rand -hex 32
```

Set `DIFY_AGENT_LOCAL_SANDBOX_AUTH_TOKEN` in `.env` to the generated value. Keep the default `COMPOSE_PROFILES` for the bundled services. From the same `docker` directory, start the services and check their status.

```bash
docker compose up -d
docker compose ps --all
```

Once the services are ready, open [http://localhost/install](http://localhost/install) to finish setup. The one-time `init_permissions` service should exit with code `0`.

[Docker configuration](docker/README.md#configure-dify) · [Troubleshooting](docker/README.md#troubleshoot-setup-and-configuration) · [Advanced setup](docs/ADVANCED_SETUP.md) · [Run from source](https://docs.dify.ai/en/self-host/deploy/advanced-deployments/local-source-code)

Run Dify Community Edition on your own infrastructure with Docker Compose. For SSO, role-based access, and dedicated support, see [Dify Enterprise](https://dify.ai/dify-enterprise).

## Community and support

Ask questions and share your apps in [GitHub Discussions](https://github.com/langgenius/dify/discussions) or on [Discord](https://discord.gg/FngNHpbcY7). Report reproducible bugs in [GitHub Issues](https://github.com/langgenius/dify/issues).

Try [Dify Cloud](https://cloud.dify.ai) without managing a server. [Compare plans](https://dify.ai/pricing) or [contact Cloud support](mailto:cloud@dify.ai?subject=%5BGitHub%5DDify%20Cloud%20Support).

[Release notes](https://github.com/langgenius/dify/releases) · [Dify.ai](https://dify.ai) · [Dify Marketplace](https://marketplace.dify.ai)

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

## Contributing

Read the [contribution guide](CONTRIBUTING.md) and browse [good first issues](https://github.com/langgenius/dify/issues?q=is%3Aissue%20state%3Aopen%20label%3A%22good%20first%20issue%22). To add or update a translation, see the [internationalization guide](web/i18n/README.md).

<a href="https://github.com/langgenius/dify/graphs/contributors">
  <img alt="Dify contributors" src="https://contrib.rocks/image?repo=langgenius/dify" />
</a>

## Security

Report vulnerabilities privately through GitHub Security Advisories. Follow our [security policy](SECURITY.md) and keep the details out of public issues, discussions, and pull requests.

## License

The [Dify Open Source License](LICENSE) is based on Apache 2.0 with additional conditions.
