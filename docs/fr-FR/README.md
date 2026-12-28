<h1 align="center">Créez des agents d’IA et des workflows avec Dify</h1>

<p align="center">Dify est une plateforme open source qui relie modèles, outils et données dans un éditeur visuel. Publiez votre application sur le Web ou appelez-la via une API.</p>

<p align="center">
  <strong><a href="https://cloud.dify.ai">Essayer Dify Cloud</a></strong> ·
  <strong><a href="#auto-hébergement-avec-docker-compose">Auto-hébergement avec Docker</a></strong> ·
  <a href="https://docs.dify.ai/en/home">Documentation</a>
</p>

<p align="center">
  <a href="https://cloud.dify.ai"><img src="../../images/GitHub_README_if.png" alt="Essayer Dify Cloud" width="500"></a>
</p>

<p align="center">
  <sub>
    <a href="../../README.md">English</a> ·
    <a href="../zh-TW/README.md">繁體中文</a> ·
    <a href="../zh-CN/README.md">简体中文</a> ·
    <a href="../ja-JP/README.md">日本語</a> ·
    <a href="../es-ES/README.md">Español</a> ·
    <strong>Français</strong> ·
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

## Démarrage rapide

[Créez votre premier workflow](https://docs.dify.ai/en/quick-start). Transformez un document en publications pour différents réseaux sociaux. Suivez le tutoriel sur [Dify Cloud](https://cloud.dify.ai) ou sur [votre propre serveur](#auto-hébergement-avec-docker-compose).

## Ce que vous pouvez créer avec Dify

[Workflows](#automatisez-des-tâches-avec-des-workflows) · [Agents](#connectez-vos-agents-à-des-outils) · [Connaissances et RAG](#répondez-aux-questions-à-partir-de-vos-documents-rag) · [Chatflows](#conservez-le-contexte-au-fil-des-messages) · [Modèles](#comparez-les-modèles-et-les-prompts) · [Publication](#publiez-et-surveillez-votre-application)

### Automatisez des tâches avec des workflows

Préparez une réponse à une demande d’assistance. Le workflow classe la demande, choisit la branche appropriée et attend qu’une personne relise le brouillon. Vous pouvez planifier son exécution ou le déclencher par webhook. [Guide des workflows](https://docs.dify.ai/en/self-host/use-dify/build/workflow-chatflow)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Workflow@2x.png">
    <img src="../../web/public/screenshots/light/Workflow@2x.png" alt="Éditeur de workflows avec sélecteur de nœuds et détails d’un test" width="520">
  </picture>
</p>

### Connectez vos agents à des outils

Demandez à un agent de comparer des offres de voyage et d’enregistrer un rapport. Ajoutez des compétences, des serveurs MCP ou vos propres API. L’agent peut exécuter des commandes et manipuler des fichiers dans son environnement isolé. Utilisez-le dans une application de chat ou à une étape d’un workflow. [Dify Agent](https://docs.dify.ai/en/self-host/use-dify/build/new-agent/overview) · [Dify Marketplace](https://marketplace.dify.ai/?category=tool)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Agent@2x.png">
    <img src="../../web/public/screenshots/light/Agent@2x.png" alt="Éditeur d’agents avec liste des outils et aperçu de la conversation" width="520">
  </picture>
</p>

### Répondez aux questions à partir de vos documents (RAG)

Créez un assistant qui répond aux questions des utilisateurs à partir de vos manuels. Importez des fichiers ou des pages web, choisissez comment les découper et les indexer, puis vérifiez quels passages la recherche renvoie pour une question donnée. [Guide des bases de connaissances](https://docs.dify.ai/en/self-host/use-dify/knowledge/knowledge-pipeline/readme)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Pipeline@2x.png">
    <img src="../../web/public/screenshots/light/Pipeline@2x.png" alt="Pipeline de traitement de fichiers et de pages web avec extraction et découpage du texte" width="520">
  </picture>
</p>

### Conservez le contexte au fil des messages

Créez un flux de conversation qui garde en mémoire les messages précédents. Un client peut se renseigner sur une commande, puis demander « Quand arrivera-t-elle ? » sans répéter son numéro. [Guide des flux de conversation](https://docs.dify.ai/en/self-host/use-dify/build/workflow-chatflow)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Chatflow@2x.png">
    <img src="../../web/public/screenshots/light/Chatflow@2x.png" alt="Éditeur de flux de conversation avec aperçu des échanges en temps réel" width="520">
  </picture>
</p>

### Comparez les modèles et les prompts

Testez le même prompt de traduction avec différents modèles. Utilisez des variables pour le texte source et la langue cible, puis comparez les résultats des modèles que vous hébergez et de ceux proposés par des prestataires. [Fournisseurs de modèles](https://docs.dify.ai/en/self-host/use-dify/workspace/model-providers)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/TextGenerator@2x.png">
    <img src="../../web/public/screenshots/light/TextGenerator@2x.png" alt="Éditeur de prompts avec variables et aperçu d’une traduction" width="520">
  </picture>
</p>

### Publiez et surveillez votre application

- Publiez une application web, intégrez un chatbot à votre site ou appelez un workflow via l’[API](https://docs.dify.ai/en/api-reference/guides/workflow).
- Examinez les journaux d’exécution, la latence et la consommation de tokens pour repérer les étapes les plus lentes. Suivez le parcours des requêtes avec [Opik](https://docs.dify.ai/en/self-host/use-dify/monitor/integrations/integrate-opik), [Langfuse](https://docs.dify.ai/en/self-host/use-dify/monitor/integrations/integrate-langfuse) ou [Arize Phoenix](https://docs.dify.ai/en/self-host/use-dify/monitor/integrations/integrate-phoenix).

## Auto-hébergement avec Docker Compose

Prévoyez au moins 2 cœurs de processeur et 4 GiB de RAM. Vous aurez également besoin du démon [Docker](https://docs.docker.com/get-docker/) en cours d’exécution, de Docker Compose v2.35.0 ou version ultérieure et d’OpenSSL.

Pour une **nouvelle installation**, exécutez ces commandes à la racine du dépôt. Pour une mise à niveau, conservez votre fichier `.env` et suivez le [guide de mise à niveau](../../docker/README.md#review-configuration-after-an-upgrade).

```bash
cd docker
cp .env.example .env
openssl rand -hex 32
```

Attribuez la valeur générée à `DIFY_AGENT_LOCAL_SANDBOX_AUTH_TOKEN` dans le fichier `.env`. Conservez la valeur par défaut de `COMPOSE_PROFILES` pour les services inclus. Depuis le même répertoire `docker`, démarrez les services et vérifiez leur état.

```bash
docker compose up -d
docker compose ps --all
```

Une fois les services prêts, ouvrez [http://localhost/install](http://localhost/install) pour terminer la configuration. Le service `init_permissions` ne s’exécute qu’une fois et doit se terminer avec le code `0`.

[Configuration de Docker](../../docker/README.md#configure-dify) · [Dépannage](../../docker/README.md#troubleshoot-setup-and-configuration) · [Configuration avancée](ADVANCED_SETUP.md) · [Exécution à partir du code source](https://docs.dify.ai/en/self-host/deploy/advanced-deployments/local-source-code)

Déployez Dify Community Edition sur votre propre infrastructure avec Docker Compose. Pour bénéficier de l’authentification unique (SSO), du contrôle d’accès par rôle et d’une assistance dédiée, consultez [Dify Enterprise](https://dify.ai/dify-enterprise).

## Communauté et assistance

Posez vos questions et partagez vos applications sur [GitHub Discussions](https://github.com/langgenius/dify/discussions) ou sur [Discord](https://discord.gg/FngNHpbcY7). Signalez les bogues reproductibles dans [GitHub Issues](https://github.com/langgenius/dify/issues).

Essayez [Dify Cloud](https://cloud.dify.ai) sans avoir à gérer de serveur. [Comparez les offres](https://dify.ai/pricing) ou [contactez l’assistance Dify Cloud](mailto:cloud@dify.ai?subject=%5BGitHub%5DDify%20Cloud%20Support).

[Notes de version](https://github.com/langgenius/dify/releases) · [Dify.ai](https://dify.ai) · [Dify Marketplace](https://marketplace.dify.ai)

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

## Contribuer

Lisez le [guide de contribution](CONTRIBUTING.md) et parcourez les [issues pour débuter](https://github.com/langgenius/dify/issues?q=is%3Aissue%20state%3Aopen%20label%3A%22good%20first%20issue%22). Pour ajouter ou mettre à jour une traduction, consultez le [guide d’internationalisation](../../web/i18n/README.md).

<a href="https://github.com/langgenius/dify/graphs/contributors">
  <img alt="Contributeurs de Dify" src="https://contrib.rocks/image?repo=langgenius/dify" />
</a>

## Sécurité

Signalez les vulnérabilités en privé via GitHub Security Advisories. Suivez notre [politique de sécurité](../../SECURITY.md) et ne divulguez aucun détail dans les issues, discussions ou pull requests publiques.

## Licence

La [licence open source de Dify](../../LICENSE) repose sur la licence Apache 2.0 et comporte des conditions supplémentaires.
