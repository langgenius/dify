// Browser specs that still log `console.error` from production code, such as React warnings or
// requests that reached the real network. Existing debt only: entries are exact web-relative paths,
// never globs. Fix the cause, then delete the entry instead of adding new ones.
export const consoleErrorAllowlist: readonly string[] = [
  'packages/extensions/new-rag/src/overview/__tests__/page-metrics.browser.spec.tsx',
]
