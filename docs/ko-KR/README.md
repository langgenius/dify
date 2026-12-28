<h1 align="center">Dify로 AI 에이전트와 워크플로우 만들기</h1>

<p align="center">Dify는 시각적 편집기에서 모델과 도구, 보유한 데이터를 연결하는 오픈 소스 플랫폼입니다. 완성한 앱을 웹에 배포하거나 API로 호출할 수 있습니다.</p>

<p align="center">
  <strong><a href="https://cloud.dify.ai">Dify Cloud 사용해 보기</a></strong> ·
  <strong><a href="#docker-compose로-직접-호스팅하기">Docker로 직접 호스팅하기</a></strong> ·
  <a href="https://docs.dify.ai/en/home">문서</a>
</p>

<p align="center">
  <a href="https://cloud.dify.ai"><img src="../../images/GitHub_README_if.png" alt="Dify Cloud 사용해 보기" width="500"></a>
</p>

<p align="center">
  <sub>
    <a href="../../README.md">English</a> ·
    <a href="../zh-TW/README.md">繁體中文</a> ·
    <a href="../zh-CN/README.md">简体中文</a> ·
    <a href="../ja-JP/README.md">日本語</a> ·
    <a href="../es-ES/README.md">Español</a> ·
    <a href="../fr-FR/README.md">Français</a> ·
    <strong>한국어</strong> ·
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

## 빠른 시작

[첫 워크플로우를 만들어](https://docs.dify.ai/en/quick-start) 문서 하나를 여러 소셜 미디어에 맞는 게시물로 바꿔 보세요. [Dify Cloud](https://cloud.dify.ai) 또는 [자체 서버](#docker-compose로-직접-호스팅하기)에서 튜토리얼을 따라 할 수 있습니다.

## Dify로 만들 수 있는 것

[워크플로우](#워크플로우로-작업-자동화하기) · [에이전트](#에이전트에-도구-연결하기) · [지식 베이스와 RAG](#문서를-바탕으로-질문에-답하기rag) · [챗플로우](#대화-맥락-유지하기) · [모델](#모델과-프롬프트-비교하기) · [배포와 모니터링](#앱-배포-및-모니터링하기)

### 워크플로우로 작업 자동화하기

고객 문의를 분류하고 유형에 따라 처리 경로를 나눠 답변 초안을 작성하세요. 담당자가 답변을 검토할 때까지 워크플로우를 일시 중지할 수 있습니다. 정해진 일정에 맞춰 실행하거나 웹훅으로 시작할 수도 있습니다. [워크플로우 가이드](https://docs.dify.ai/en/self-host/use-dify/build/workflow-chatflow)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Workflow@2x.png">
    <img src="../../web/public/screenshots/light/Workflow@2x.png" alt="노드 선택 메뉴와 테스트 실행 내역이 표시된 워크플로우 편집기" width="520">
  </picture>
</p>

### 에이전트에 도구 연결하기

여러 여행 상품을 비교해 보고서로 작성하고 저장하는 일을 에이전트에게 맡겨 보세요. 스킬을 추가하거나 MCP 서버와 자체 API를 연결할 수 있습니다. 에이전트는 샌드박스에서 명령을 실행하고 파일을 다룰 수 있습니다. 에이전트를 채팅 앱으로 배포하거나 워크플로우의 한 단계로 사용할 수 있습니다. [Dify Agent](https://docs.dify.ai/en/self-host/use-dify/build/new-agent/overview) · [Dify Marketplace](https://marketplace.dify.ai/?category=tool)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Agent@2x.png">
    <img src="../../web/public/screenshots/light/Agent@2x.png" alt="도구 목록과 채팅 미리보기가 표시된 에이전트 편집기" width="520">
  </picture>
</p>

### 문서를 바탕으로 질문에 답하기(RAG)

제품 설명서를 바탕으로 질문에 답하는 고객 지원 도우미를 만들어 보세요. 파일이나 웹 페이지를 가져와 텍스트 분할 방식과 색인 방식을 선택한 뒤, 질문을 입력해 어떤 구절이 검색되는지 확인할 수 있습니다. [지식 베이스 가이드](https://docs.dify.ai/en/self-host/use-dify/knowledge/knowledge-pipeline/readme)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Pipeline@2x.png">
    <img src="../../web/public/screenshots/light/Pipeline@2x.png" alt="파일과 웹 페이지에서 텍스트를 추출하고 분할하는 지식 파이프라인" width="520">
  </picture>
</p>

### 대화 맥락 유지하기

이전 대화 내용을 기억하는 챗플로우를 만들어 보세요. 고객이 주문 내역을 조회한 뒤 주문 번호를 다시 입력하지 않고도 “언제 도착하나요?”라고 이어서 물어볼 수 있습니다. [챗플로우 가이드](https://docs.dify.ai/en/self-host/use-dify/build/workflow-chatflow)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/Chatflow@2x.png">
    <img src="../../web/public/screenshots/light/Chatflow@2x.png" alt="대화를 실시간으로 미리 볼 수 있는 챗플로우 캔버스" width="520">
  </picture>
</p>

### 모델과 프롬프트 비교하기

여러 모델에 같은 번역 프롬프트를 사용해 보세요. 원문과 번역할 언어를 변수로 지정하고 외부 서비스에서 제공하는 모델이나 직접 호스팅하는 모델의 번역 결과를 비교할 수 있습니다. [모델 제공업체](https://docs.dify.ai/en/self-host/use-dify/workspace/model-providers)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../../web/public/screenshots/dark/TextGenerator@2x.png">
    <img src="../../web/public/screenshots/light/TextGenerator@2x.png" alt="변수와 번역 미리보기가 표시된 프롬프트 편집기" width="520">
  </picture>
</p>

### 앱 배포 및 모니터링하기

- 웹 앱을 배포하거나 사이트에 챗봇을 삽입하거나 [API](https://docs.dify.ai/en/api-reference/guides/workflow)로 워크플로우를 호출할 수 있습니다.
- 실행 로그와 응답 지연 시간, 토큰 사용량을 살펴보고 시간이 오래 걸리는 단계를 찾으세요. [Opik](https://docs.dify.ai/en/self-host/use-dify/monitor/integrations/integrate-opik), [Langfuse](https://docs.dify.ai/en/self-host/use-dify/monitor/integrations/integrate-langfuse) 또는 [Arize Phoenix](https://docs.dify.ai/en/self-host/use-dify/monitor/integrations/integrate-phoenix) 등을 사용해 요청을 추적할 수 있습니다.

## Docker Compose로 직접 호스팅하기

CPU 코어 2개 이상과 메모리 4 GiB 이상이 필요합니다. [Docker](https://docs.docker.com/get-docker/) 데몬이 실행 중이고 Docker Compose v2.35.0 이상과 OpenSSL이 설치되어 있는지 확인하세요.

**새로 설치**하는 경우 저장소 루트 디렉터리에서 다음 명령을 실행하세요. 업그레이드하는 경우 기존 `.env` 파일을 유지하고 [업그레이드 가이드](../../docker/README.md#review-configuration-after-an-upgrade)를 따르세요.

```bash
cd docker
cp .env.example .env
openssl rand -hex 32
```

`.env` 파일의 `DIFY_AGENT_LOCAL_SANDBOX_AUTH_TOKEN`에 방금 생성한 값을 입력하세요. 함께 제공되는 서비스를 사용하려면 `COMPOSE_PROFILES`의 기본값을 유지하세요. 같은 `docker` 디렉터리에서 서비스를 시작하고 상태를 확인하세요.

```bash
docker compose up -d
docker compose ps --all
```

서비스가 준비되면 [http://localhost/install](http://localhost/install)을 열어 초기 설정을 마치세요. `init_permissions` 서비스는 한 번만 실행되며 종료 코드가 `0`이면 정상입니다.

[Docker 설정](../../docker/README.md#configure-dify) · [문제 해결](../../docker/README.md#troubleshoot-setup-and-configuration) · [고급 설정](ADVANCED_SETUP.md) · [소스 코드에서 실행](https://docs.dify.ai/en/self-host/deploy/advanced-deployments/local-source-code)

Docker Compose로 자체 인프라에서 Dify Community Edition을 실행할 수 있습니다. 싱글 사인온(SSO), 역할 기반 접근 제어, 전담 지원이 필요하다면 [Dify Enterprise](https://dify.ai/dify-enterprise)를 살펴보세요.

## 커뮤니티 및 지원

[GitHub Discussions](https://github.com/langgenius/dify/discussions)나 [Discord](https://discord.gg/FngNHpbcY7)에서 질문하고 직접 만든 앱을 공유하세요. 재현 가능한 버그는 [GitHub Issues](https://github.com/langgenius/dify/issues)에 신고해 주세요.

[Dify Cloud](https://cloud.dify.ai)에서 서버를 직접 관리할 필요 없이 Dify를 사용해 보세요. [요금제를 비교](https://dify.ai/pricing)하거나 [클라우드 지원팀에 문의](mailto:cloud@dify.ai?subject=%5BGitHub%5DDify%20Cloud%20Support)할 수 있습니다.

[릴리스 노트](https://github.com/langgenius/dify/releases) · [Dify.ai](https://dify.ai) · [Dify Marketplace](https://marketplace.dify.ai)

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

## 기여하기

[기여 가이드](CONTRIBUTING.md)를 읽고 [처음 기여하기 좋은 이슈](https://github.com/langgenius/dify/issues?q=is%3Aissue%20state%3Aopen%20label%3A%22good%20first%20issue%22)를 살펴보세요. 번역을 추가하거나 수정하려면 [국제화 가이드](../../web/i18n/README.md)를 참고하세요.

<a href="https://github.com/langgenius/dify/graphs/contributors">
  <img alt="Dify 기여자" src="https://contrib.rocks/image?repo=langgenius/dify" />
</a>

## 보안

취약점은 GitHub Security Advisories를 통해 비공개로 신고해 주세요. [보안 정책](../../SECURITY.md)에 따라 공개 이슈, 토론, 풀 리퀘스트에는 취약점의 세부 내용을 올리지 마세요.

## 라이선스

[Dify 오픈 소스 라이선스](../../LICENSE)는 Apache 2.0을 기반으로 하며 별도의 추가 조건이 적용됩니다.
