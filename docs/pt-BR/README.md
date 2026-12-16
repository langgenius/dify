[![Experimente o Dify Cloud](../../images/GitHub_README_if.png)](https://cloud.dify.ai)

<h1 align="center">Crie aplicativos de IA com o Dify</h1>

<p align="center">O Dify é uma plataforma de código aberto para criar e executar aplicativos de IA. Conecte modelos, seus próprios dados e ferramentas em um editor visual. Depois, publique o aplicativo na web ou faça chamadas a ele pelo seu código.</p>

<p align="center">
  <strong><a href="https://cloud.dify.ai">Experimente o Dify Cloud</a></strong> ·
  <strong><a href="#hospedagem-própria-com-o-docker-compose">Hospedagem própria</a></strong> ·
  <a href="https://docs.dify.ai/en/home">Documentação</a> ·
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
    <a href="../ja-JP/README.md">日本語</a> ·
    <a href="../es-ES/README.md">Español</a> ·
    <a href="../fr-FR/README.md">Français</a> ·
    <a href="../ko-KR/README.md">한국어</a> ·
    <a href="../ar-SA/README.md">العربية</a> ·
    <a href="../tr-TR/README.md">Türkçe</a> ·
    <a href="../vi-VN/README.md">Tiếng Việt</a> ·
    <a href="../de-DE/README.md">Deutsch</a> ·
    <a href="../it-IT/README.md">Italiano</a> ·
    <strong>Português (Brasil)</strong> ·
    <a href="../sl-SI/README.md">Slovenščina</a> ·
    <a href="../bn-BD/README.md">বাংলা</a> ·
    <a href="../hi-IN/README.md">हिन्दी</a> ·
    <a href="../id-ID/README.md">Bahasa Indonesia</a> ·
    <a href="../tlh/README.md">tlhIngan Hol</a>
  </sub>
</p>

## O que você pode criar com o Dify

<table>
<tr>
<td width="50%" valign="middle">

### Fluxos de trabalho visuais

Gere um rascunho de resposta para um chamado de suporte. Configure o fluxo para classificar o pedido, seguir a ramificação adequada e aguardar a revisão de uma pessoa. Você pode agendar a execução do fluxo ou acioná-lo por webhook.

[Guia de fluxos de trabalho](https://docs.dify.ai/en/self-host/use-dify/build/workflow-chatflow)

</td>
<td width="50%">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Workflow@2x.png">
    <img src="../../web/public/screenshots/light/Workflow@2x.png" alt="Editor de fluxos de trabalho com seletor de nós e detalhes de uma execução de teste" width="100%">
  </picture>
</td>
</tr>
<tr>
<td width="50%" valign="middle">

### Agentes e ferramentas

Peça a um agente que compare opções de viagem e salve um relatório. Conecte habilidades, servidores MCP ou suas próprias APIs. O agente pode executar comandos e trabalhar com arquivos em um ambiente isolado. Use o agente como aplicativo de chat ou como etapa de um fluxo de trabalho.

[Dify Agent](https://docs.dify.ai/en/self-host/use-dify/build/new-agent/overview) · [Dify Marketplace](https://marketplace.dify.ai/?category=tool)

</td>
<td width="50%">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Agent@2x.png">
    <img src="../../web/public/screenshots/light/Agent@2x.png" alt="Editor de agentes com lista de ferramentas e prévia da conversa" width="100%">
  </picture>
</td>
</tr>
<tr>
<td width="50%" valign="middle">

### Bases de conhecimento e recuperação de informações (RAG)

Crie um assistente de suporte que responda a perguntas com base nos seus manuais. Importe arquivos ou páginas da web, escolha como dividir e indexar o conteúdo e verifique quais trechos a busca retorna para cada pergunta.

[Guia de bases de conhecimento](https://docs.dify.ai/en/self-host/use-dify/knowledge/knowledge-pipeline/readme)

</td>
<td width="50%">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Pipeline@2x.png">
    <img src="../../web/public/screenshots/light/Pipeline@2x.png" alt="Fluxo de processamento de arquivos e páginas da web com extração e divisão do texto em trechos" width="100%">
  </picture>
</td>
</tr>
<tr>
<td width="50%" valign="middle">

### Aplicativos de conversa

Crie um fluxo de conversa que se lembre das mensagens anteriores. Um cliente pode consultar um pedido e depois perguntar “Quando vai chegar?” sem repetir o número do pedido.

[Guia de fluxos de conversa](https://docs.dify.ai/en/self-host/use-dify/build/workflow-chatflow)

</td>
<td width="50%">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Chatflow@2x.png">
    <img src="../../web/public/screenshots/light/Chatflow@2x.png" alt="Editor de fluxos de conversa com prévia do chat em tempo real" width="100%">
  </picture>
</td>
</tr>
<tr>
<td width="50%" valign="middle">

### Modelos e prompts

Teste o mesmo prompt de tradução com vários modelos. Use variáveis para o texto original e o idioma de destino e compare os resultados dos modelos hospedados por provedores externos ou nos seus próprios servidores.

[Provedores de modelos](https://docs.dify.ai/en/self-host/use-dify/workspace/model-providers)

</td>
<td width="50%">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/TextGenerator@2x.png">
    <img src="../../web/public/screenshots/light/TextGenerator@2x.png" alt="Editor de prompts com variáveis e prévia de uma tradução" width="100%">
  </picture>
</td>
</tr>
</table>

### Publicação e monitoramento

- Publique um aplicativo web, incorpore um chatbot ao seu site ou chame um fluxo de trabalho pela [API](https://docs.dify.ai/en/api-reference/guides/workflow).
- Analise os logs de execução, a latência e o consumo de tokens para identificar as etapas mais lentas. Rastreie as solicitações com [Opik](https://docs.dify.ai/en/self-host/use-dify/monitor/integrations/integrate-opik), [Langfuse](https://docs.dify.ai/en/self-host/use-dify/monitor/integrations/integrate-langfuse) ou [Arize Phoenix](https://docs.dify.ai/en/self-host/use-dify/monitor/integrations/integrate-phoenix).

## Início rápido

Experimente o [Dify Cloud](https://cloud.dify.ai) sem precisar gerenciar um servidor. [Compare os planos](https://dify.ai/pricing) ou [entre em contato com o suporte do Dify Cloud](mailto:cloud@dify.ai?subject=%5BGitHub%5DDify%20Cloud%20Support).

Execute o Dify Community Edition na sua infraestrutura com o Docker Compose. Para usar SSO e controle de acesso por função e contar com suporte dedicado, conheça o [Dify Enterprise](https://dify.ai/dify-enterprise).

### Hospedagem própria com o Docker Compose

Você precisa de pelo menos 2 núcleos de CPU e 4 GiB de RAM, do daemon do [Docker](https://docs.docker.com/get-docker/) em execução, do Docker Compose v2.35.0 ou posterior e do OpenSSL.

Para uma **nova instalação**, execute estes comandos na raiz do repositório. Se estiver atualizando uma instalação existente, mantenha o arquivo `.env` e siga o [guia de atualização](../../docker/README.md#review-configuration-after-an-upgrade).

```bash
cd docker
cp .env.example .env
openssl rand -hex 32
```

Atribua o valor gerado a `DIFY_AGENT_LOCAL_SANDBOX_AUTH_TOKEN` no arquivo `.env`. Mantenha o valor padrão de `COMPOSE_PROFILES` para os serviços incluídos. No mesmo diretório `docker`, inicie os serviços e verifique o estado de cada um.

```bash
docker compose up -d
docker compose ps --all
```

Quando os serviços estiverem prontos, abra [http://localhost/install](http://localhost/install) para concluir a configuração. O serviço `init_permissions` é executado uma única vez e deve terminar com o código `0`.

[Configuração do Docker](../../docker/README.md#configure-dify) · [Solução de problemas](../../docker/README.md#troubleshoot-setup-and-configuration) · [Configuração avançada](ADVANCED_SETUP.md) · [Execução a partir do código-fonte](https://docs.dify.ai/en/self-host/deploy/advanced-deployments/local-source-code)

## Como contribuir

Leia o [guia de contribuição](CONTRIBUTING.md) e confira as [issues para iniciantes](https://github.com/langgenius/dify/issues?q=is%3Aissue%20state%3Aopen%20label%3A%22good%20first%20issue%22). Para adicionar ou atualizar uma tradução, consulte o [guia de internacionalização](../../web/i18n/README.md).

<a href="https://github.com/langgenius/dify/graphs/contributors">
  <img alt="Colaboradores do Dify" src="https://contrib.rocks/image?repo=langgenius/dify" />
</a>

## Comunidade e suporte

Tire dúvidas e compartilhe seus aplicativos no [GitHub Discussions](https://github.com/langgenius/dify/discussions) ou no [Discord](https://discord.gg/FngNHpbcY7). Relate bugs reproduzíveis no [GitHub Issues](https://github.com/langgenius/dify/issues).

[Notas de versão](https://github.com/langgenius/dify/releases) · [X](https://x.com/dify_ai) · [LinkedIn](https://www.linkedin.com/company/langgenius/) · [Reddit](https://reddit.com/r/difyai)

## Segurança

Relate vulnerabilidades de forma privada pelo GitHub Security Advisories. Siga nossa [política de segurança](../../SECURITY.md) e não divulgue detalhes em issues, discussões ou pull requests públicos.

## Licença

A [licença de código aberto do Dify](../../LICENSE) se baseia na licença Apache 2.0 e inclui condições adicionais.
