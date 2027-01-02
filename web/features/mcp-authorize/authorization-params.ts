import { zGetMcpAuthorizeQuery } from '@dify/contracts/api/console/mcp/zod.gen'

/** The query names of the OAuth authorization request an agent opens the consent page with. */
export const MCP_AUTHORIZATION_PARAMS = zGetMcpAuthorizeQuery.keyof().options
