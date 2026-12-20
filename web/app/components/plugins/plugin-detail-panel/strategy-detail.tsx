'use client'

import type {
  AgentStrategyEntity,
  AgentStrategyParameterType,
  AgentStrategyProviderIdentity,
} from '@dify/contracts/api/console/workspaces/types.gen'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Separator } from '@langgenius/dify-ui/separator'
import { SheetBody, SheetClose, SheetTitle } from '@langgenius/dify-ui/sheet'
import { useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import Icon from '@/app/components/plugins/card/base/card-icon'
import Description from '@/app/components/plugins/card/base/description'
import { getWorkspacePluginIconUrl } from '@/app/components/plugins/utils'
import { useRenderI18nObject } from '@/hooks/use-i18n'

type Props = {
  provider: AgentStrategyProviderIdentity
  tenantId: string
  detail: AgentStrategyEntity
}

const isSchemaObject = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value)

const getOutputType = (schema: unknown): string => {
  if (!isSchemaObject(schema)) return 'Unknown'
  if (schema.type === 'array') return `Array[${getOutputType(schema.items)}]`
  if (typeof schema.type !== 'string' || !schema.type) return 'Unknown'
  return schema.type.slice(0, 1).toLocaleUpperCase() + schema.type.slice(1)
}

const StrategyDetailContent = ({ provider, tenantId, detail }: Props) => {
  const getValueFromI18nObject = useRenderI18nObject()
  const { t } = useTranslation(['common', 'tools', 'plugin', 'workflow'])
  const title = getValueFromI18nObject(detail.identity.label)

  const outputSchema = useMemo(() => {
    const properties = detail.output_schema?.properties
    if (!isSchemaObject(properties)) return []
    return Object.entries(properties).map(([name, output]) => ({
      name,
      type: getOutputType(output),
      description:
        isSchemaObject(output) && typeof output.description === 'string'
          ? output.description
          : undefined,
    }))
  }, [detail.output_schema])

  const getType = (type: AgentStrategyParameterType) => {
    if (type === 'number') return t(($) => $['setBuiltInTools.number'], { ns: 'tools' })
    if (type === 'string') return t(($) => $['setBuiltInTools.string'], { ns: 'tools' })
    if (type === 'file') return t(($) => $['setBuiltInTools.file'], { ns: 'tools' })
    if (type === 'array[tools]') return 'multiple-tool-select'
    return type
  }

  return (
    <>
      <div className="relative shrink-0 border-b border-divider-subtle p-4 pb-3">
        <div className="absolute inset-e-3 top-3">
          <SheetClose
            render={
              <IconButton aria-label={t(($) => $['operation.close'], { ns: 'common' })}>
                <span aria-hidden="true" className="i-ri-close-line size-4" />
              </IconButton>
            }
          />
        </div>
        <SheetClose className="mb-2 flex min-h-6 items-center gap-1 rounded-sm system-xs-semibold-uppercase text-text-accent-secondary outline-hidden focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid">
          <span aria-hidden="true" className="i-ri-arrow-left-line size-4" />
          {t(($) => $['detailPanel.operation.back'], { ns: 'plugin' })}
        </SheetClose>
        <div className="flex items-center gap-1">
          <Icon
            size="tiny"
            className="size-6"
            src={getWorkspacePluginIconUrl(provider.icon, tenantId)}
            darkSrc={getWorkspacePluginIconUrl(provider.icon_dark, tenantId)}
            category="agent-strategy"
          />
          <div>{getValueFromI18nObject(provider.label)}</div>
        </div>
        <SheetTitle className="sr-only">{title}</SheetTitle>
        <div aria-hidden="true" className="mt-1 system-md-semibold text-text-primary">
          {title}
        </div>
        <Description
          className="mt-3"
          text={getValueFromI18nObject(detail.description)}
          descriptionLineRows={2}
        />
      </div>
      <SheetBody className="flex flex-col">
        <div className="pt-2 pb-1 system-sm-semibold-uppercase text-text-primary">
          {t(($) => $['setBuiltInTools.parameters'], { ns: 'tools' })}
        </div>
        {detail.parameters && detail.parameters.length > 0 && (
          <div className="space-y-1 py-2">
            {detail.parameters.map((item) => (
              <div key={item.name} className="py-1">
                <div className="flex items-center gap-2">
                  <div className="code-sm-semibold text-text-secondary">
                    {getValueFromI18nObject(item.label)}
                  </div>
                  <div className="system-xs-regular text-text-tertiary">{getType(item.type)}</div>
                  {item.required && (
                    <div className="system-xs-medium text-text-warning-secondary">
                      {t(($) => $['setBuiltInTools.required'], { ns: 'tools' })}
                    </div>
                  )}
                </div>
                {item.help && (
                  <div className="mt-0.5 system-xs-regular text-text-tertiary">
                    {getValueFromI18nObject(item.help)}
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
        {detail.output_schema && (
          <>
            <Separator className="my-2 h-[0.5px]" />
            <div className="pt-2 pb-1 system-sm-semibold-uppercase text-text-primary">
              {t(($) => $['common.output'], { ns: 'workflow' })}
            </div>
            {outputSchema.length > 0 && (
              <div className="space-y-1 py-2">
                {outputSchema.map((outputItem) => (
                  <div key={outputItem.name} className="py-1">
                    <div className="flex items-center gap-2">
                      <div className="code-sm-semibold text-text-secondary">{outputItem.name}</div>
                      <div className="system-xs-regular text-text-tertiary">{outputItem.type}</div>
                    </div>
                    {outputItem.description && (
                      <div className="mt-0.5 system-xs-regular text-text-tertiary">
                        {outputItem.description}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}
          </>
        )}
      </SheetBody>
    </>
  )
}
export default StrategyDetailContent
