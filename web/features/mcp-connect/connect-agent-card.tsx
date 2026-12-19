'use client'

import type { McpServer } from './agents'
import { cn } from '@langgenius/dify-ui/cn'
import { Tabs, TabsList, TabsPanel, TabsTab } from '@langgenius/dify-ui/tabs'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { CopyFeedback } from '@/app/components/base/copy-feedback'
import { AgentIcon } from './agent-icon'
import { AGENTS } from './agents'
import { CodeBlock, CodeFileName, MCP_TRANSPORT, ServerUrl, TokenUsage } from './connect-agent'

/** The tab for any MCP client this product does not know by name. */
const OTHER_CLIENT = 'other'
/** What generic clients call the choices this server needs, in their add-server forms. */
const CLIENT_CONNECTION_TYPE = 'HTTP'
const CLIENT_AUTHENTICATION = 'OAuth'

const tabClassName =
  'h-7 gap-1.5 rounded-lg border-[0.5px] border-transparent px-2.5 py-0 system-sm-medium text-text-secondary hover:bg-state-base-hover data-active:border-components-segmented-control-item-active-border data-active:bg-components-segmented-control-item-active-bg data-active:text-text-primary data-active:shadow-xs data-active:shadow-shadow-shadow-3'

type ClientSetting = { label: string; value: string; note?: string; copyable?: boolean }

/** The values an MCP client's add-server form asks for. */
function ClientSettings({ mcpUrl, server }: { mcpUrl: string; server: McpServer }) {
  const { t } = useTranslation(['common'])
  const settings: ClientSetting[] = [
    { label: t(($) => $['mcpConnect.serverName']), value: server.name, copyable: true },
    {
      label: t(($) => $['mcpConnect.connectionType']),
      value: CLIENT_CONNECTION_TYPE,
      note: MCP_TRANSPORT,
    },
    { label: t(($) => $['mcpConnect.url']), value: mcpUrl, copyable: true },
    {
      label: t(($) => $['mcpConnect.authentication']),
      value: CLIENT_AUTHENTICATION,
      note: t(($) => $['mcpConnect.oauthNote']),
    },
  ]
  return (
    <dl className="divide-y divide-divider-subtle overflow-hidden rounded-[10px] border border-divider-regular">
      {settings.map(({ label, value, note, copyable }) => (
        <div key={label} className="flex min-h-10 items-center gap-3 py-1.5 ps-3 pe-1.5">
          <dt className="w-36 shrink-0 system-xs-medium text-text-secondary">{label}</dt>
          <dd className="flex min-w-0 flex-1 items-baseline gap-2">
            <span
              className={cn(
                'min-w-0 break-all text-text-primary',
                copyable ? 'font-mono text-xs/4.5' : 'system-xs-medium',
              )}
              translate="no"
            >
              {value}
            </span>
            {note && <span className="system-xs-regular text-text-tertiary">{note}</span>}
          </dd>
          {copyable && <CopyFeedback content={value} />}
        </div>
      ))}
    </dl>
  )
}

/**
 * Connects one agent at a time: the commands for each known agent, the settings for any other
 * client, and, folded away, the personal token route for machines without a browser.
 */
export function ConnectAgentCard({
  mcpUrl,
  server,
  tokenHint,
}: {
  mcpUrl: string
  server: McpServer
  /** Where this page's user gets a personal token. */
  tokenHint: string
}) {
  const { t } = useTranslation(['common'])
  const [client, setClient] = useState<string>(AGENTS[0]?.id ?? OTHER_CLIENT)
  const agent = AGENTS.find(({ id }) => id === client)

  return (
    <div className="overflow-hidden rounded-xl border border-divider-regular bg-components-panel-bg">
      <div className="flex flex-col gap-4 p-4">
        <ServerUrl mcpUrl={mcpUrl} />
        <Tabs
          value={client}
          onValueChange={(value) => setClient(String(value))}
          className="flex flex-col gap-2.5"
        >
          <TabsList className="gap-0.5 self-start rounded-[10px] bg-components-segmented-control-bg-normal p-0.5">
            {AGENTS.map(({ id, name }) => (
              <TabsTab key={id} value={id} className={tabClassName}>
                <AgentIcon name={name} />
                {name}
              </TabsTab>
            ))}
            <TabsTab value={OTHER_CLIENT} className={tabClassName}>
              <AgentIcon />
              {t(($) => $['mcpConnect.otherClient'])}
            </TabsTab>
          </TabsList>
          {AGENTS.map(({ id, connectCommands, connectHint }) => (
            <TabsPanel key={id} value={id} className="flex flex-col gap-2.5">
              <CodeBlock
                header={<CodeFileName file={t(($) => $['mcpConnect.terminal'])} />}
                code={connectCommands(mcpUrl, server).join('\n')}
              />
              {connectHint && (
                <p className="system-xs-regular text-text-tertiary">{connectHint(t, server)}</p>
              )}
            </TabsPanel>
          ))}
          <TabsPanel value={OTHER_CLIENT} className="flex flex-col gap-2.5">
            <p className="system-xs-regular text-text-tertiary">
              {t(($) => $['mcpConnect.otherClientIntro'])}
            </p>
            <ClientSettings mcpUrl={mcpUrl} server={server} />
          </TabsPanel>
        </Tabs>
      </div>
      <details className="group border-t border-divider-subtle bg-background-section">
        <summary className="flex cursor-pointer list-none items-center gap-1.5 px-4 py-3 outline-hidden focus-visible:outline-1 focus-visible:outline-state-accent-solid focus-visible:outline-solid">
          <span
            aria-hidden
            className="i-ri-arrow-right-s-line size-4 shrink-0 text-text-tertiary transition-transform group-open:rotate-90 motion-reduce:transition-none [&:dir(rtl)]:-scale-x-100 [&:dir(rtl)]:group-open:-rotate-90"
          />
          <span className="system-xs-semibold text-text-secondary">
            {t(($) => $['mcpConnect.tokenTitle'])}
          </span>
          <span className="system-xs-regular text-text-tertiary">
            {t(($) => $['mcpConnect.tokenSubtitle'])}
          </span>
        </summary>
        <div className="flex flex-col gap-2.5 px-4 pb-4">
          <p className="system-xs-regular text-text-tertiary">{tokenHint}</p>
          {agent ? (
            <>
              <TokenUsage server={server} />
              <CodeBlock
                header={<CodeFileName file={agent.tokenConfig.file} />}
                code={agent.tokenConfig.build(mcpUrl, server)}
              />
            </>
          ) : (
            <p className="system-xs-regular text-text-tertiary">
              {t(($) => $['mcpConnect.otherClientToken'])}
            </p>
          )}
        </div>
      </details>
    </div>
  )
}
