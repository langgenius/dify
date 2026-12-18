import { redirect } from '@/next/navigation'

type Props = {
  searchParams: Promise<Record<string, string | string[] | undefined>>
}

// Agents that registered before the consent page served every MCP server still open this URL.
export default async function KnowledgeAgentAuthorize({ searchParams }: Props) {
  const query = new URLSearchParams()
  for (const [key, value] of Object.entries(await searchParams)) {
    for (const item of [value ?? []].flat()) query.append(key, item)
  }
  redirect(`/account/mcp/authorize?${query.toString()}`)
}
