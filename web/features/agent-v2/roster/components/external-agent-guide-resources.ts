type ExternalAgentGuideMedia = {
  mp4: string
  webm: string
  poster: string
}

type ExternalAgentGuideResources = {
  sampleEndpoint: string
  quickStartUrl?: string
  media: readonly [
    ExternalAgentGuideMedia | undefined,
    ExternalAgentGuideMedia | undefined,
    ExternalAgentGuideMedia | undefined,
  ]
}

export const externalAgentGuideResources: ExternalAgentGuideResources = {
  sampleEndpoint: 'https://byoa-template.dify.ai/t/b2b-lead-scoring/.well-known/agent-card.json',
  quickStartUrl: undefined,
  media: [undefined, undefined, undefined],
}
