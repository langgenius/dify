import type { ExternalAgentConnectionProps } from './connection'
import { cn } from '@langgenius/dify-ui/cn'
import { AgentAbout } from './agent-about'
import { ExternalAgentSkills } from './agent-skills'
import { ExternalAgentConnection } from './connection'
import { ExternalAgentServiceDetails } from './service-details'
import { ExternalAgentUsedInApps } from './used-in-apps'

export function ExternalAgentOverviewContent(props: ExternalAgentConnectionProps) {
  const { overview } = props
  return (
    <div
      className={cn(
        'grid items-start gap-10 px-6 @4xl/external-agent:grid-cols-[minmax(0,1fr)_380px]',
        props.readOnly ? 'pb-12' : 'pb-8',
      )}
    >
      <div className="flex min-w-0 flex-col gap-8 pt-4">
        <AgentAbout
          description={overview.agent.description}
          inputFormats={overview.defaultInputFormats}
          outputFormats={overview.defaultOutputFormats}
        />
        <ExternalAgentSkills skills={overview.skills} />
        <ExternalAgentUsedInApps agentId={overview.asset.id} />
      </div>
      <div
        className={cn(
          'flex min-w-0 flex-col gap-4 @4xl/external-agent:sticky',
          props.readOnly ? 'mt-4 @4xl/external-agent:top-4' : 'mt-6 @4xl/external-agent:top-6',
        )}
      >
        <ExternalAgentConnection
          key={`${overview.asset.tenant_id}:${overview.asset.id}`}
          {...props}
        />
        <ExternalAgentServiceDetails
          provider={overview.provider}
          version={overview.version}
          documentationUrl={overview.documentationUrl}
        />
      </div>
    </div>
  )
}
