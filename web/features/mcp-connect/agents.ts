/**
 * The agents this product knows by name. One entry carries everything agent-specific the UI
 * shows: adding another agent is adding an entry here.
 */
import type { TFunction } from 'i18next'

/** An MCP server as agents see it. */
export type McpServer = {
  /** The name agents register the server under. */
  name: string
  /** The environment variable an agent reads a personal token from. */
  tokenEnv: string
}

export const KNOWLEDGE_MCP_SERVER: McpServer = {
  name: 'knowledge',
  tokenEnv: 'KNOWLEDGE_MCP_TOKEN',
}
export const DIFY_MCP_SERVER: McpServer = { name: 'dify', tokenEnv: 'DIFY_TOKEN' }

export type AgentDefinition = {
  id: string
  /** Display name. */
  name: string
  /** Icon and color classes of the agent's mark. */
  icon: string
  /** Recognises the agent in the name a client gives itself. */
  clientName: RegExp
  /** Commands that add the server; the agent then signs in through the browser (OAuth). */
  connectCommands: (mcpUrl: string, server: McpServer) => string[]
  /** What is left to do in the agent once the commands ran, when it does not say so itself. */
  connectHint?: (t: TFunction<['common']>, server: McpServer) => string
  /** For agents that cannot sign in through a browser: the token comes from an environment variable. */
  tokenConfig: { file: string; build: (mcpUrl: string, server: McpServer) => string }
}

export const AGENTS: readonly AgentDefinition[] = [
  {
    id: 'claude-code',
    name: 'Claude Code',
    icon: 'i-ri-claude-fill text-[#D97757]',
    clientName: /claude|anthropic/i,
    connectCommands: (mcpUrl, { name }) => [`claude mcp add --transport http ${name} ${mcpUrl}`],
    connectHint: (t, { name }) => t(($) => $['mcpConnect.claudeCodeHint'], { name }),
    tokenConfig: {
      file: '.mcp.json',
      build: (mcpUrl, { name, tokenEnv }) =>
        JSON.stringify(
          {
            mcpServers: {
              [name]: {
                type: 'http',
                url: mcpUrl,
                headers: { Authorization: `Bearer \${${tokenEnv}}` },
              },
            },
          },
          null,
          2,
        ),
    },
  },
  {
    id: 'codex',
    name: 'Codex',
    icon: 'i-ri-openai-fill text-text-primary',
    clientName: /codex|openai|chatgpt/i,
    connectCommands: (mcpUrl, { name }) => [
      `codex mcp add ${name} --url ${mcpUrl}`,
      `codex mcp login ${name}`,
    ],
    tokenConfig: {
      file: '~/.codex/config.toml',
      build: (mcpUrl, { name, tokenEnv }) =>
        `[mcp_servers.${name}]\nurl = "${mcpUrl}"\nbearer_token_env_var = "${tokenEnv}"`,
    },
  },
]

/**
 * The known agent a client name points at. Clients name themselves, so this is a hint for the
 * eye, never an identity check.
 */
export function recogniseAgent(clientName: string | null | undefined) {
  return clientName ? AGENTS.find((agent) => agent.clientName.test(clientName)) : undefined
}
