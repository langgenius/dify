// @vitest-environment node

import { AGENTS, DIFY_MCP_SERVER, KNOWLEDGE_MCP_SERVER, recogniseAgent } from '../agents'

const MCP_URL = 'https://api.dify.test/mcp/knowledge'

describe('agent registry', () => {
  it.each(AGENTS.map((agent) => [agent.name, agent] as const))(
    '%s is recognised by its own name, never as another agent',
    (_name, agent) => {
      expect(recogniseAgent(agent.name)).toBe(agent)
    },
  )

  it.each(
    AGENTS.flatMap((agent) =>
      [KNOWLEDGE_MCP_SERVER, DIFY_MCP_SERVER].map((server) => [agent.name, server, agent] as const),
    ),
  )('%s connects to the %o server under its name and token variable', (_name, server, agent) => {
    const commands = agent.connectCommands(MCP_URL, server)
    expect(commands.some((command) => command.includes(MCP_URL))).toBe(true)
    expect(commands.every((command) => command.includes(` ${server.name}`))).toBe(true)

    const config = agent.tokenConfig.build(MCP_URL, server)
    expect(config).toContain(MCP_URL)
    expect(config).toContain(server.name)
    expect(config).toContain(server.tokenEnv)
  })

  it('does not guess at a client it does not know', () => {
    expect(recogniseAgent('Some MCP client')).toBeUndefined()
    expect(recogniseAgent(null)).toBeUndefined()
  })
})
