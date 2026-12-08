import type { DefaultValueForm } from './types'
import type { Node } from '@/app/components/workflow/types'
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import { TextLink } from '@/app/components/base/text-link'
import { hasAgentV2OutputRoutes } from '@/app/components/workflow/nodes/agent-v2/types'
import { useDocLink } from '@/context/i18n'
import { isExternalAgentWorkflowPreviewData } from '@/features/agent-v2/external-agent/workflow-preview/types'
import {
  Collapse,
  CollapseActions,
  CollapseContent,
  CollapseHeader,
  CollapseIndicator,
  CollapseTitle,
  CollapseTrigger,
} from '../collapse'
import DefaultValue from './default-value'
import ErrorHandleTypeSelector from './error-handle-type-selector'
import FailBranchCard from './fail-branch-card'
import { useDefaultValue, useErrorHandle } from './hooks'
import { ErrorHandleTypeEnum } from './types'

type ErrorHandleProps = Pick<Node, 'id' | 'data'>

const ErrorHandle = ({ id, data }: ErrorHandleProps) => {
  const titleId = useId()

  const { t } = useTranslation(['workflow', 'common'])
  const docLink = useDocLink({ product: 'self-host' })
  const isExternalAgent = isExternalAgentWorkflowPreviewData(data)
  const { error_strategy, default_value } = data
  const { collapsed, setCollapsed, handleErrorHandleTypeChange } = useErrorHandle(id, data)
  const { handleFormChange } = useDefaultValue(id)

  const handleTypeChange = (value: ErrorHandleTypeEnum) => {
    handleErrorHandleTypeChange(value, data)
  }

  const handleDefaultValueChange = (value: DefaultValueForm) => {
    handleFormChange(value, data)
  }

  return (
    <div className="py-4">
      <Collapse disabled={!error_strategy} collapsed={collapsed} onCollapse={setCollapsed}>
        <CollapseHeader>
          <CollapseTrigger>
            <CollapseTitle>
              <span id={titleId}>
                {t(($) => $['nodes.common.errorHandle.title'], { ns: 'workflow' })}
              </span>
            </CollapseTitle>
            {!!error_strategy && <CollapseIndicator />}
          </CollapseTrigger>
          <Infotip>
            <InfotipTrigger aria-labelledby={titleId} />
            <InfotipContent aria-labelledby={titleId}>
              {t(($) => $['nodes.common.errorHandle.tip'], { ns: 'workflow' })}
              {isExternalAgent && (
                <>
                  {' '}
                  <TextLink
                    href={docLink('/use-dify/build/predefined-error-handling-logic')}
                    target="_blank"
                  >
                    {t(($) => $['operation.learnMore'], { ns: 'common' })}
                  </TextLink>
                </>
              )}
            </InfotipContent>
          </Infotip>
          <CollapseActions>
            <div className="pe-4">
              <ErrorHandleTypeSelector
                value={error_strategy || ErrorHandleTypeEnum.none}
                onSelected={handleTypeChange}
                allowDefaultValue={!hasAgentV2OutputRoutes(data)}
              />
            </div>
          </CollapseActions>
        </CollapseHeader>
        <CollapseContent>
          {error_strategy === ErrorHandleTypeEnum.failBranch && !collapsed && (
            <FailBranchCard learnMorePlacement={isExternalAgent ? 'hidden' : 'inline'} />
          )}
          {error_strategy === ErrorHandleTypeEnum.defaultValue &&
            !collapsed &&
            !!default_value?.length && (
              <DefaultValue forms={default_value} onFormChange={handleDefaultValueChange} />
            )}
        </CollapseContent>
      </Collapse>
    </div>
  )
}

export default ErrorHandle
