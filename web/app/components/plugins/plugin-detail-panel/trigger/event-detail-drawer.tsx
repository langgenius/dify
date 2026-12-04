'use client'

import type { TFunction } from 'i18next'
import type { FC } from 'react'
import type { TriggerEvent } from '@/app/components/plugins/types'
import type { TriggerProviderApiEntity } from '@/app/components/workflow/block-selector/types'
import { cn } from '@langgenius/dify-ui/cn'
import {
  Drawer,
  DrawerBackdrop,
  DrawerContent,
  DrawerPopup,
  DrawerPortal,
  DrawerViewport,
} from '@langgenius/dify-ui/drawer'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Separator } from '@langgenius/dify-ui/separator'
import { RiArrowLeftLine, RiCloseLine } from '@remixicon/react'
import { useTranslation } from 'react-i18next'
import { useLanguage } from '@/app/components/header/account-setting/model-provider-page/hooks'
import Icon from '@/app/components/plugins/card/base/card-icon'
import Description from '@/app/components/plugins/card/base/description'
import OrgInfo from '@/app/components/plugins/card/base/org-info'
import { triggerEventParametersToFormSchemas } from '@/app/components/tools/utils/to-form-schema'
import Field from '@/app/components/workflow/nodes/_base/components/variable/object-child-tree-panel/show/field'

type EventDetailDrawerProps = {
  open?: boolean
  eventInfo: TriggerEvent
  providerInfo: TriggerProviderApiEntity
  onClose: () => void
}

const getType = (type: string, t: TFunction<['tools']>) => {
  if (type === 'number-input') return t(($) => $['setBuiltInTools.number'], { ns: 'tools' })
  if (type === 'text-input') return t(($) => $['setBuiltInTools.string'], { ns: 'tools' })
  if (type === 'checkbox') return 'boolean'
  if (type === 'file') return t(($) => $['setBuiltInTools.file'], { ns: 'tools' })
  return type
}

// Convert JSON Schema to StructuredOutput format
const convertSchemaToField = (schema: any): any => {
  const field: any = {
    type: Array.isArray(schema.type) ? schema.type[0] : schema.type || 'string',
  }

  if (schema.description) field.description = schema.description

  if (schema.properties) {
    field.properties = Object.entries(schema.properties).reduce(
      (acc, [key, value]: [string, any]) => ({
        ...acc,
        [key]: convertSchemaToField(value),
      }),
      {},
    )
  }

  if (schema.required) field.required = schema.required

  if (schema.items) field.items = convertSchemaToField(schema.items)

  if (schema.enum) field.enum = schema.enum

  return field
}

export const EventDetailDrawer: FC<EventDetailDrawerProps> = (props) => {
  const { open = true, eventInfo, providerInfo, onClose } = props
  const language = useLanguage()
  const { t } = useTranslation(['tools', 'common', 'plugin', 'pluginTrigger'])
  const parametersSchemas = triggerEventParametersToFormSchemas(eventInfo.parameters)

  // Convert output_schema properties to array for direct rendering
  const outputFields = eventInfo.output_schema?.properties
    ? Object.entries(eventInfo.output_schema.properties).map(([name, schema]: [string, any]) => ({
        name,
        field: convertSchemaToField(schema),
        required: eventInfo.output_schema.required?.includes(name) || false,
      }))
    : []

  return (
    <Drawer
      open={open}
      modal
      swipeDirection="right"
      onOpenChange={(nextOpen) => {
        if (!nextOpen) onClose()
      }}
    >
      <DrawerPortal>
        <DrawerBackdrop className="bg-transparent" />
        <DrawerViewport>
          <DrawerPopup
            className={cn(
              'justify-start bg-components-panel-bg! p-0! shadow-xl data-[swipe-direction=right]:top-2 data-[swipe-direction=right]:right-2 data-[swipe-direction=right]:bottom-2 data-[swipe-direction=right]:h-[calc(100dvh-16px)] data-[swipe-direction=right]:w-100 data-[swipe-direction=right]:max-w-[calc(100vw-1rem)] data-[swipe-direction=right]:rounded-2xl',
            )}
          >
            <DrawerContent>
              <div className="relative border-b border-divider-subtle p-4 pb-3">
                <div className="absolute inset-e-3 top-3">
                  <IconButton
                    aria-label={t(($) => $['operation.close'], { ns: 'common' })}
                    onClick={onClose}
                  >
                    <RiCloseLine aria-hidden="true" className="size-4" />
                  </IconButton>
                </div>
                <button
                  type="button"
                  className="mb-2 flex items-center gap-1 rounded-sm system-xs-semibold-uppercase text-text-accent-secondary outline-hidden focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
                  onClick={onClose}
                >
                  <RiArrowLeftLine aria-hidden="true" className="size-4" />
                  {t(($) => $['detailPanel.operation.back'], { ns: 'plugin' })}
                </button>
                <div className="flex items-center gap-1">
                  <Icon
                    size="tiny"
                    src={providerInfo.icon}
                    darkSrc={providerInfo.icon_dark}
                    category="trigger"
                  />
                  <OrgInfo
                    packageNameClassName="w-auto"
                    orgName={providerInfo.author}
                    packageName={providerInfo.name.split('/').pop() || ''}
                  />
                </div>
                <div className="mt-1 system-md-semibold text-text-primary">
                  {eventInfo?.identity?.label[language]}
                </div>
                <Description
                  className="mt-3 mb-2 h-auto"
                  text={eventInfo.description[language]!}
                  descriptionLineRows={2}
                ></Description>
              </div>
              <div className="flex h-full flex-col gap-2 overflow-y-auto px-4 pt-4 pb-2">
                <div className="system-sm-semibold-uppercase text-text-secondary">
                  {t(($) => $['setBuiltInTools.parameters'], { ns: 'tools' })}
                </div>
                {parametersSchemas.length > 0 ? (
                  parametersSchemas.map((item, index) => (
                    <div key={index} className="py-1">
                      <div className="flex items-center gap-2">
                        <div className="code-sm-semibold text-text-secondary">
                          {item.label[language]}
                        </div>
                        <div className="system-xs-regular text-text-tertiary">
                          {getType(item.type, t)}
                        </div>
                        {item.required && (
                          <div className="system-xs-medium text-text-warning-secondary">
                            {t(($) => $['setBuiltInTools.required'], { ns: 'tools' })}
                          </div>
                        )}
                      </div>
                      {item.description && (
                        <div className="mt-0.5 system-xs-regular text-text-tertiary">
                          {item.description?.[language]}
                        </div>
                      )}
                    </div>
                  ))
                ) : (
                  <div className="system-xs-regular text-text-tertiary">
                    {t(($) => $['events.item.noParameters'], { ns: 'pluginTrigger' })}
                  </div>
                )}
                <Separator className="mt-1 mb-2" />
                <div className="flex flex-col gap-2">
                  <div className="system-sm-semibold-uppercase text-text-secondary">
                    {t(($) => $['events.output'], { ns: 'pluginTrigger' })}
                  </div>
                  <div className="relative -inset-s-1.75">
                    {outputFields.map((item) => (
                      <Field
                        key={item.name}
                        name={item.name}
                        payload={item.field}
                        required={item.required}
                        rootClassName="code-sm-semibold text-text-secondary"
                      />
                    ))}
                  </div>
                </div>
              </div>
            </DrawerContent>
          </DrawerPopup>
        </DrawerViewport>
      </DrawerPortal>
    </Drawer>
  )
}
