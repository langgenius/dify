'use client'

import type {
  AgentStrategyEntity,
  AgentStrategyProviderIdentity,
} from '@dify/contracts/api/console/workspaces/types.gen'
import { Sheet, SheetContent, SheetTrigger } from '@langgenius/dify-ui/sheet'
import { useId } from 'react'
import { useRenderI18nObject } from '@/hooks/use-i18n'
import StrategyDetailContent from './strategy-detail'

type Props = {
  provider: AgentStrategyProviderIdentity
  tenantId: string
  detail: AgentStrategyEntity
}

const StrategyItem = ({ provider, tenantId, detail }: Props) => {
  const getValueFromI18nObject = useRenderI18nObject()
  const titleId = useId()
  const descriptionId = useId()
  const description = getValueFromI18nObject(detail.description)

  return (
    <Sheet>
      <SheetTrigger
        aria-labelledby={titleId}
        aria-describedby={description ? descriptionId : undefined}
        className="bg-components-panel-item-bg mb-2 w-full rounded-xl border-[0.5px] border-components-panel-border-subtle px-4 py-3 text-start shadow-xs hover:bg-components-panel-on-panel-item-bg-hover"
      >
        <div id={titleId} className="pb-0.5 system-md-semibold text-text-secondary">
          {getValueFromI18nObject(detail.identity.label)}
        </div>
        <div id={descriptionId} className="line-clamp-2 system-xs-regular text-text-tertiary">
          {description}
        </div>
      </SheetTrigger>
      <SheetContent className="w-100">
        <StrategyDetailContent provider={provider} tenantId={tenantId} detail={detail} />
      </SheetContent>
    </Sheet>
  )
}
export default StrategyItem
