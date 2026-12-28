/**
 * Pages where a person approves an agent or client. A signed-out visit shows the page's own
 * sign-in prompt, which saves the return URL, and no page may frame them.
 */
export const CONSENT_PAGE_PATHS = [
  '/device',
  '/account/knowledge-agent/authorize',
  '/account/mcp/authorize',
  '/account/oauth/authorize',
]
