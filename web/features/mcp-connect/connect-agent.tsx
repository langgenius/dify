'use client'

import type { ReactNode } from 'react'
import type { McpServer } from './agents'
import { Trans, useTranslation } from 'react-i18next'
import { CopyFeedback } from '@/app/components/base/copy-feedback'
import { AgentIcon } from './agent-icon'
import { AGENTS } from './agents'

/** Every Dify MCP server answers one JSON-RPC message per POST, with no SSE stream. */
export const MCP_TRANSPORT = 'Streamable HTTP'

function CopyLine({ value }: { value: string }) {
  return (
    <div className="flex min-w-0 items-center gap-3 rounded-lg bg-background-neutral-subtle py-1.5 ps-3 pe-1.5">
      <code
        className="min-w-0 flex-1 truncate font-mono text-xs/4.5 text-text-primary"
        title={value}
        translate="no"
      >
        {value}
      </code>
      <CopyFeedback content={value} />
    </div>
  )
}

function CommandGroup({ children, title }: { children: ReactNode; title: string }) {
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <span className="flex items-center gap-1.5 system-sm-medium text-text-primary">
        <AgentIcon name={title} />
        {title}
      </span>
      {children}
    </div>
  )
}

/** The server URL and its transport. */
export function ServerUrl({ mcpUrl }: { mcpUrl: string }) {
  const { t } = useTranslation(['common'])
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <div className="flex items-baseline justify-between gap-3">
        <span className="system-xs-medium text-text-primary">
          {t(($) => $['mcpConnect.serverUrl'])}
        </span>
        <span className="system-xs-regular text-text-tertiary">
          {t(($) => $['mcpConnect.transport'], { name: MCP_TRANSPORT })}
        </span>
      </div>
      <CopyLine value={mcpUrl} />
    </div>
  )
}

/** The server URL, its transport, and the commands that add the server to each known agent. */
export function ConnectAgent({ mcpUrl, server }: { mcpUrl: string; server: McpServer }) {
  const { t } = useTranslation(['common'])
  return (
    <div className="flex flex-col gap-4">
      <ServerUrl mcpUrl={mcpUrl} />
      {AGENTS.map(({ id, name, connectCommands, connectHint }) => (
        <CommandGroup key={id} title={name}>
          {connectCommands(mcpUrl, server).map((command) => (
            <CopyLine key={command} value={command} />
          ))}
          {connectHint && (
            <p className="system-xs-regular text-text-tertiary">{connectHint(t, server)}</p>
          )}
        </CommandGroup>
      ))}
    </div>
  )
}

/** A copyable block of code under a header that names it. */
export function CodeBlock({ code, header }: { code: string; header: ReactNode }) {
  const lineNumbers = code
    .split('\n')
    .map((_, index) => String(index + 1).padStart(2, '0'))
    .join('\n')
  return (
    <div className="flex w-full min-w-0 flex-col overflow-hidden rounded-[10px] bg-components-input-bg-normal">
      <div className="flex h-8 shrink-0 items-center justify-between gap-2 border-b border-divider-subtle ps-2 pe-1">
        <span className="flex min-w-0 items-center gap-2">{header}</span>
        <CopyFeedback content={code} />
      </div>
      <div className="flex max-h-40 gap-3 overflow-auto py-2 ps-4 pe-3 font-mono text-xs/[19.5px]">
        <span aria-hidden className="shrink-0 whitespace-pre text-text-tertiary select-none">
          {lineNumbers}
        </span>
        <pre className="text-text-primary" translate="no">
          {code}
        </pre>
      </div>
    </div>
  )
}

/** The file a code block belongs in, or what it is. */
export function CodeFileName({ file }: { file: string }) {
  return (
    <code className="truncate font-mono text-xs text-text-tertiary" title={file} translate="no">
      {file}
    </code>
  )
}

/** Where the personal token goes on the agent's machine. */
export function TokenUsage({ server }: { server: McpServer }) {
  return (
    <p className="system-xs-regular text-text-tertiary">
      <Trans
        i18nKey={($) => $['mcpConnect.tokenUsage']}
        ns="common"
        values={{ name: server.tokenEnv }}
        components={{
          name: <code className="font-mono text-text-primary" translate="no" />,
        }}
      />
    </p>
  )
}

/** Each known agent's config that reads a personal token from an environment variable on the agent's machine. */
export function TokenSnippets({ mcpUrl, server }: { mcpUrl: string; server: McpServer }) {
  return (
    <div className="flex flex-col gap-2.5">
      <TokenUsage server={server} />
      {AGENTS.map(({ id, name, tokenConfig }) => (
        <CodeBlock
          key={id}
          header={
            <>
              <AgentIcon name={name} />
              <span className="shrink-0 system-sm-medium text-text-primary">{name}</span>
              <CodeFileName file={tokenConfig.file} />
            </>
          }
          code={tokenConfig.build(mcpUrl, server)}
        />
      ))}
    </div>
  )
}
