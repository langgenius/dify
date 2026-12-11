export const importFormats = {
  app: { accept: '.yaml,.yml,.ifpkg', displayName: 'DSL' },
  dsl: { accept: '.yaml,.yml', displayName: 'YAML' },
  pipeline: { accept: '.pipeline', displayName: 'PIPELINE' },
} as const
