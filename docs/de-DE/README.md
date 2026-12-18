<h1 align="center">KI-Agenten und Workflows mit Dify erstellen</h1>

<p align="center">Dify ist eine Open-Source-Plattform mit einem visuellen Editor, in dem Sie Modelle, Werkzeuge und eigene Daten verbinden. Veröffentlichen Sie Ihre App im Web oder rufen Sie sie über eine API auf.</p>

<p align="center">
  <strong><a href="https://cloud.dify.ai">Dify Cloud testen</a></strong> ·
  <strong><a href="#selbst-hosten-mit-docker-compose">Mit Docker selbst hosten</a></strong> ·
  <a href="https://docs.dify.ai/en/home">Dokumentation</a>
</p>

<p align="center">
  <a href="https://cloud.dify.ai"><img src="../../images/GitHub_README_if.png" alt="Dify Cloud testen" width="500"></a>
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
    <a href="../vi-VN/README.md">Tiếng&nbsp;Việt</a><br>
    <strong>Deutsch</strong> ·
    <a href="../it-IT/README.md">Italiano</a> ·
    <a href="../pt-BR/README.md">Português&nbsp;(Brasil)</a> ·
    <a href="../sl-SI/README.md">Slovenščina</a> ·
    <a href="../bn-BD/README.md">বাংলা</a> ·
    <a href="../hi-IN/README.md">हिन्दी</a> ·
    <a href="../id-ID/README.md">Bahasa&nbsp;Indonesia</a> ·
    <a href="../tlh/README.md">tlhIngan&nbsp;Hol</a>
  </sub>
</p>

## Schnellstart

[Erstellen Sie Ihren ersten Workflow](https://docs.dify.ai/en/quick-start). Verwandeln Sie ein Dokument in Beiträge für verschiedene soziale Netzwerke. Folgen Sie der Anleitung in [Dify Cloud](https://cloud.dify.ai) oder auf [Ihrem eigenen Server](#selbst-hosten-mit-docker-compose).

## Was Sie mit Dify entwickeln können

[Workflows](#aufgaben-mit-workflows-automatisieren) · [Agenten](#agenten-mit-werkzeugen-verbinden) · [Wissen & RAG](#fragen-anhand-eigener-dokumente-beantworten-rag) · [Chatflows](#den-gesprächskontext-im-chat-bewahren) · [Modelle](#modelle-und-prompts-vergleichen) · [Veröffentlichung](#ihre-app-veröffentlichen-und-überwachen)

### Aufgaben mit Workflows automatisieren

Erstellen Sie zu einem Supportticket einen Antwortentwurf. Lassen Sie den Workflow die Anfrage einordnen, den passenden Zweig wählen und warten, bis jemand den Entwurf geprüft hat. Starten Sie Workflows nach Zeitplan oder per Webhook. [Leitfaden für Workflows](https://docs.dify.ai/en/self-host/use-dify/build/workflow-chatflow)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Workflow@2x.png">
    <img src="../../web/public/screenshots/light/Workflow@2x.png" alt="Workflow-Editor mit Knotenauswahl und Details zu einem Testlauf" width="520">
  </picture>
</p>

### Agenten mit Werkzeugen verbinden

Beauftragen Sie einen Agenten damit, Reiseangebote zu vergleichen und einen Bericht zu speichern. Binden Sie Skills, MCP-Server oder eigene APIs ein. In seiner Sandbox kann der Agent Befehle ausführen und Dateien bearbeiten. Nutzen Sie den Agenten als Chat-App oder als Schritt in einem Workflow. [Dify Agent](https://docs.dify.ai/en/self-host/use-dify/build/new-agent/overview) · [Dify Marketplace](https://marketplace.dify.ai/?category=tool)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Agent@2x.png">
    <img src="../../web/public/screenshots/light/Agent@2x.png" alt="Agenten-Editor mit Werkzeugliste und Chatvorschau" width="520">
  </picture>
</p>

### Fragen anhand eigener Dokumente beantworten (RAG)

Erstellen Sie einen Supportassistenten, der Fragen anhand Ihrer Handbücher beantwortet. Importieren Sie Dateien oder Webseiten, legen Sie die Aufteilung und Indexierung fest und testen Sie, welche Textstellen die Suche zu einer Frage findet. [Leitfaden für Wissensdatenbanken](https://docs.dify.ai/en/self-host/use-dify/knowledge/knowledge-pipeline/readme)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Pipeline@2x.png">
    <img src="../../web/public/screenshots/light/Pipeline@2x.png" alt="Wissenspipeline mit Dateien und Webseiten als Quellen, Textextraktion und Aufteilung in Abschnitte" width="520">
  </picture>
</p>

### Den Gesprächskontext im Chat bewahren

Erstellen Sie einen Chatflow, der frühere Nachrichten berücksichtigt. Wer sich nach einer Bestellung erkundigt, kann anschließend „Wann kommt sie an?“ fragen, ohne die Bestellnummer zu wiederholen. [Leitfaden für Chatflows](https://docs.dify.ai/en/self-host/use-dify/build/workflow-chatflow)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Chatflow@2x.png">
    <img src="../../web/public/screenshots/light/Chatflow@2x.png" alt="Chatflow-Editor mit Live-Vorschau eines Gesprächs" width="520">
  </picture>
</p>

### Modelle und Prompts vergleichen

Testen Sie denselben Übersetzungsprompt mit verschiedenen Modellen. Verwenden Sie Variablen für Ausgangstext und Zielsprache und vergleichen Sie die Ergebnisse von Modellen, die Sie selbst oder externe Anbieter hosten. [Modellanbieter](https://docs.dify.ai/en/self-host/use-dify/workspace/model-providers)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/TextGenerator@2x.png">
    <img src="../../web/public/screenshots/light/TextGenerator@2x.png" alt="Prompt-Editor mit Variablen und Übersetzungsvorschau" width="520">
  </picture>
</p>

### Ihre App veröffentlichen und überwachen

- Veröffentlichen Sie eine Web-App, binden Sie einen Chatbot in Ihre Website ein oder rufen Sie einen Workflow über die [API](https://docs.dify.ai/en/api-reference/guides/workflow) auf.
- Prüfen Sie Ausführungsprotokolle, Latenz und Tokenverbrauch, um langsame Schritte zu erkennen. Verfolgen Sie Anfragen mit [Opik](https://docs.dify.ai/en/self-host/use-dify/monitor/integrations/integrate-opik), [Langfuse](https://docs.dify.ai/en/self-host/use-dify/monitor/integrations/integrate-langfuse) oder [Arize Phoenix](https://docs.dify.ai/en/self-host/use-dify/monitor/integrations/integrate-phoenix).

## Selbst hosten mit Docker Compose

Sie benötigen mindestens 2 CPU-Kerne und 4 GiB RAM, einen laufenden [Docker](https://docs.docker.com/get-docker/)-Daemon, Docker Compose v2.35.0 oder höher und OpenSSL.

Führen Sie für eine **Neuinstallation** die folgenden Befehle im Stammverzeichnis des Repositorys aus. Behalten Sie bei einem Upgrade Ihre vorhandene Datei `.env` und folgen Sie der [Upgrade-Anleitung](../../docker/README.md#review-configuration-after-an-upgrade).

```bash
cd docker
cp .env.example .env
openssl rand -hex 32
```

Setzen Sie `DIFY_AGENT_LOCAL_SANDBOX_AUTH_TOKEN` in `.env` auf den generierten Wert. Behalten Sie für die mitgelieferten Dienste den Standardwert von `COMPOSE_PROFILES` bei. Starten Sie die Dienste im selben Verzeichnis `docker` und prüfen Sie ihren Status.

```bash
docker compose up -d
docker compose ps --all
```

Öffnen Sie [http://localhost/install](http://localhost/install), sobald die Dienste bereit sind, um die Einrichtung abzuschließen. Der Dienst `init_permissions` läuft einmalig und sollte mit dem Exit-Code `0` enden.

[Docker-Konfiguration](../../docker/README.md#configure-dify) · [Fehlerbehebung](../../docker/README.md#troubleshoot-setup-and-configuration) · [Erweiterte Einrichtung](ADVANCED_SETUP.md) · [Aus dem Quellcode starten](https://docs.dify.ai/en/self-host/deploy/advanced-deployments/local-source-code)

Betreiben Sie die Dify Community Edition mit Docker Compose auf Ihrer eigenen Infrastruktur. [Dify Enterprise](https://dify.ai/dify-enterprise) bietet SSO, rollenbasierte Zugriffskontrolle und persönlichen Support.

## Community und Support

Stellen Sie Fragen und teilen Sie Ihre Apps auf [GitHub Discussions](https://github.com/langgenius/dify/discussions) oder [Discord](https://discord.gg/FngNHpbcY7). Melden Sie reproduzierbare Fehler über [GitHub Issues](https://github.com/langgenius/dify/issues).

Probieren Sie [Dify Cloud](https://cloud.dify.ai) aus, ohne einen eigenen Server zu verwalten. [Vergleichen Sie die Tarife](https://dify.ai/pricing) oder [kontaktieren Sie den Cloud-Support](mailto:cloud@dify.ai?subject=%5BGitHub%5DDify%20Cloud%20Support).

[Versionshinweise](https://github.com/langgenius/dify/releases) · [Dify.ai](https://dify.ai) · [Dify Marketplace](https://marketplace.dify.ai)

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

## Mitwirken

Lesen Sie den [Leitfaden für Mitwirkende](CONTRIBUTING.md) und schauen Sie sich die [Aufgaben für den Einstieg](https://github.com/langgenius/dify/issues?q=is%3Aissue%20state%3Aopen%20label%3A%22good%20first%20issue%22) an. Wie Sie eine Übersetzung hinzufügen oder aktualisieren, erfahren Sie im [Leitfaden zur Internationalisierung](../../web/i18n/README.md).

<a href="https://github.com/langgenius/dify/graphs/contributors">
  <img alt="Mitwirkende bei Dify" src="https://contrib.rocks/image?repo=langgenius/dify" />
</a>

## Sicherheit

Melden Sie Sicherheitslücken vertraulich über GitHub Security Advisories. Beachten Sie unsere [Sicherheitsrichtlinie](../../SECURITY.md) und veröffentlichen Sie keine Details in öffentlichen Issues, Diskussionen oder Pull Requests.

## Lizenz

Die [Dify Open Source License](../../LICENSE) basiert auf Apache 2.0 und enthält zusätzliche Bedingungen.
