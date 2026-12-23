'use client'
import type { Collection, Tool } from '@/app/components/tools/types'
import type { ToolWithProvider } from '@/app/components/workflow/types'
import { Button } from '@langgenius/dify-ui/button'
import { Field, FieldLabel } from '@langgenius/dify-ui/field'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { SheetBody, SheetClose, SheetFooter, SheetTitle } from '@langgenius/dify-ui/sheet'
import { Switch } from '@langgenius/dify-ui/switch'
import { Tabs, TabsIndicator, TabsList, TabsPanel, TabsTab } from '@langgenius/dify-ui/tabs'
import { useQuery } from '@tanstack/react-query'
import { Fragment, memo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { FormTypeEnum } from '@/app/components/header/account-setting/model-provider-page/declarations'
import Form from '@/app/components/header/account-setting/model-provider-page/model-modal/Form'
import Icon from '@/app/components/plugins/card/base/card-icon'
import Description from '@/app/components/plugins/card/base/description'
import OrgInfo from '@/app/components/plugins/card/base/org-info'
import PluginAuthInAgent from '@/app/components/plugins/plugin-auth/plugin-auth-in-agent'
import { AuthCategory } from '@/app/components/plugins/plugin-auth/types'
import { ReadmeEntrance } from '@/app/components/plugins/readme-panel/entrance'
import { CollectionType } from '@/app/components/tools/types'
import {
  checkToolSettings,
  isUnsupportedAgentSetting,
  useToolIssueMessage,
} from '@/app/components/tools/utils/agent-settings'
import { selectBuiltinProviderTools } from '@/app/components/tools/utils/query-select'
import {
  addDefaultValue,
  toolParametersToFormSchemas,
} from '@/app/components/tools/utils/to-form-schema'
import { getPluginLanguage } from '@/i18n/metadata'
import { consoleQuery } from '@/service/console'

type SettingBuiltInToolContentProps = {
  showBackButton?: boolean
  collection: Collection | ToolWithProvider
  isBuiltIn?: boolean
  agentV2?: boolean
  toolName: string
  setting?: Record<string, any>
  readonly?: boolean
  showReadOnlySettingDetails?: boolean
  onSave?: (value: Record<string, any>) => void
  credentialId?: string
  onAuthorizationItemClick?: (id: string) => void
}

function SettingBuiltInToolContentImpl({
  showBackButton = false,
  collection,
  isBuiltIn = true,
  agentV2 = false,
  toolName,
  setting = {},
  readonly,
  showReadOnlySettingDetails = false,
  onSave,
  credentialId,
  onAuthorizationItemClick,
}: SettingBuiltInToolContentProps) {
  const getIssueMessage = useToolIssueMessage()
  const locale = useLocale()
  const language = getPluginLanguage(locale)
  const { t } = useTranslation(['common', 'plugin', 'tools'])
  const passedTools = (collection as ToolWithProvider).tools
  const hasPassedTools = passedTools?.length > 0
  const toolSource =
    !collection || hasPassedTools
      ? undefined
      : isBuiltIn
        ? 'builtin'
        : collection.type === CollectionType.workflow
          ? 'workflow'
          : 'api'
  const toolProvider = consoleQuery.workspaces.current.toolProvider
  // Failures leave the list empty, as before, so they are not retried.
  const builtInTools = useQuery(
    toolProvider.builtin.byProvider.tools.get.queryOptions({
      input: { params: { provider: collection?.name } },
      enabled: toolSource === 'builtin',
      select: selectBuiltinProviderTools,
      retry: false,
    }),
  )
  const workflowTools = useQuery(
    toolProvider.workflow.tools.get.queryOptions({
      input: { query: { workflow_tool_id: collection?.id } },
      enabled: toolSource === 'workflow',
      select: selectBuiltinProviderTools,
      retry: false,
    }),
  )
  const customTools = useQuery(
    toolProvider.api.tools.get.queryOptions({
      input: { query: { provider: collection?.name } },
      enabled: toolSource === 'api',
      select: selectBuiltinProviderTools,
      retry: false,
    }),
  )
  const fetchedTools =
    toolSource === 'builtin'
      ? builtInTools
      : toolSource === 'workflow'
        ? workflowTools
        : customTools
  const isLoading = !!toolSource && fetchedTools.isPending
  const tools: Tool[] = hasPassedTools ? passedTools : toolSource ? (fetchedTools.data ?? []) : []
  const currTool = tools.find((tool) => tool.name === toolName)
  const formSchemas = currTool ? toolParametersToFormSchemas(currTool.parameters) : []
  const infoSchemas = formSchemas.filter((item) => item.form === 'llm')
  const research =
    agentV2 && collection.name === 'knowledge_fs' && toolName === 'create_research_task'
  const settingSchemas = formSchemas
    .filter((item) => item.form !== 'llm' && !(research && item.name === 'resource'))
    .map((item) =>
      item.type === FormTypeEnum.select
        ? {
            ...item,
            placeholder: item.placeholder ?? {
              en_US: t(($) => $['placeholder.select'], { ns: 'common' }),
              zh_Hans: t(($) => $['placeholder.select'], { ns: 'common' }),
              [language]: t(($) => $['placeholder.select'], { ns: 'common' }),
            },
          }
        : item,
    )
  const hasSetting = settingSchemas.length > 0
  const showSettingTab = hasSetting && (!readonly || showReadOnlySettingDetails)
  const showSettingAsDetails = readonly && showReadOnlySettingDetails
  const [tempSetting, setTempSetting] = useState(setting)
  const defaultType = !readonly && hasSetting ? 'setting' : 'info'
  const [currType, setCurrType] = useState(defaultType)
  const [prevDefaultType, setPrevDefaultType] = useState(defaultType)
  if (prevDefaultType !== defaultType) {
    setPrevDefaultType(defaultType)
    setCurrType(defaultType)
  }

  const effectiveSetting = addDefaultValue(
    tempSetting,
    settingSchemas.map((item) =>
      tempSetting[item.variable] == null ? item : { ...item, default: undefined },
    ),
  )
  const issues = agentV2
    ? checkToolSettings(currTool?.parameters ?? [], tempSetting, {
        research,
        audio: collection.name === 'audio',
      })
    : []
  const editable = agentV2
    ? settingSchemas.filter((item) => {
        const declaration = currTool?.parameters.find((p) => p.name === item.name)
        return (
          declaration &&
          !isUnsupportedAgentSetting(declaration) &&
          item.show_on.every(
            (condition) => effectiveSetting[condition.variable] === condition.value,
          )
        )
      })
    : settingSchemas
  const isValid = agentV2
    ? !issues.some((issue) => !issue.warning)
    : settingSchemas.every((item) => {
        const value = effectiveSetting[item.name]
        return !item.required || (value !== undefined && value !== null && value !== '')
      })

  const getType = (type: string) => {
    if (type === 'number-input') return t(($) => $['setBuiltInTools.number'], { ns: 'tools' })
    if (type === 'text-input') return t(($) => $['setBuiltInTools.string'], { ns: 'tools' })
    if (type === 'checkbox') return 'boolean'
    if (type === 'file') return t(($) => $['setBuiltInTools.file'], { ns: 'tools' })
    return type
  }

  const renderSchemaDetails = (schemas: typeof formSchemas) => (
    <div className="">
      {schemas.length > 0 && (
        <div className="space-y-1 py-2">
          {schemas.map((item) => (
            <div key={item.name} className="py-1">
              <div className="flex items-center gap-2">
                <div className="code-sm-semibold text-text-secondary">{item.label[language]}</div>
                <div className="system-xs-regular text-text-tertiary">{getType(item.type)}</div>
                {item.required && (
                  <div className="system-xs-medium text-text-warning-secondary">
                    {t(($) => $['setBuiltInTools.required'], { ns: 'tools' })}
                  </div>
                )}
              </div>
              {item.human_description && (
                <div className="mt-0.5 system-xs-regular text-text-tertiary">
                  {item.human_description?.[language]}
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  )
  const infoUI = renderSchemaDetails(infoSchemas)
  const settingDetailsUI = renderSchemaDetails(settingSchemas)

  const settingUI = (
    <Form
      value={effectiveSetting}
      onChange={setTempSetting}
      formSchemas={editable}
      isEditMode={false}
      showOnVariableMap={{}}
      validating={false}
      readonly={readonly}
      className="space-y-3"
      itemClassName="py-0!"
      fieldLabelClassName="mb-1 py-1!"
      override={[
        [FormTypeEnum.checkbox],
        (schema, { value, onChange, readonly: fieldReadonly }) => {
          if (schema.show_on.some((condition) => value[condition.variable] !== condition.value))
            return <Fragment key={schema.variable} />
          const label = schema.label[language] || schema.label.en_US
          const tooltip = schema.tooltip?.[language] || schema.tooltip?.en_US
          return (
            <Field
              key={schema.variable}
              name={schema.variable}
              className="flex min-h-6 items-center justify-between gap-3"
            >
              <div className="flex min-w-0 items-center">
                <FieldLabel className="py-0 system-sm-semibold">{label}</FieldLabel>
                {tooltip && (
                  <Infotip>
                    <InfotipTrigger aria-label={label} className="ms-1" />
                    <InfotipContent aria-label={label} className="w-50">
                      {tooltip}
                    </InfotipContent>
                  </Infotip>
                )}
              </div>
              <Switch
                checked={value[schema.variable] === true}
                disabled={fieldReadonly}
                onCheckedChange={(checked) => onChange({ ...value, [schema.variable]: checked })}
              />
            </Field>
          )
        },
      ]}
    />
  )

  return (
    <>
      {isLoading && <LoadingPlaceholder className="h-full" />}
      {!isLoading && (
        <>
          {/* header */}
          <div className="relative shrink-0 border-b border-divider-subtle p-4 pb-3">
            <div className="absolute inset-e-2.5 top-2.5">
              <SheetClose
                render={
                  <IconButton
                    aria-label={t(($) => $['operation.close'], { ns: 'common' })}
                    size="lg"
                  >
                    <span aria-hidden="true" className="i-ri-close-line size-4" />
                  </IconButton>
                }
              />
            </div>
            {showBackButton && (
              <SheetClose
                render={
                  <button
                    type="button"
                    className="mb-2 flex appearance-none items-center gap-1 rounded-sm border-0 bg-transparent p-0 text-start system-xs-semibold-uppercase text-text-accent-secondary outline-offset-0 outline-state-accent-solid focus-visible:outline-2 focus-visible:outline-solid"
                  >
                    <span aria-hidden="true" className="i-ri-arrow-left-line size-4" />
                    {t(($) => $['detailPanel.operation.back'], { ns: 'plugin' })}
                  </button>
                }
              />
            )}
            <div className="flex items-center gap-1 pe-8">
              <Icon
                size="tiny"
                src={collection.icon}
                darkSrc={collection.icon_dark}
                category={collection.type === CollectionType.mcp ? 'mcp' : 'tool'}
              />
              <OrgInfo
                packageNameClassName="w-auto"
                orgName={collection.author}
                packageName={collection.name.split('/').pop() || ''}
              />
            </div>
            <SheetTitle className="sr-only">{currTool?.label[language]}</SheetTitle>
            <div aria-hidden="true" className="mt-1 system-md-semibold text-text-primary">
              {currTool?.label[language]}
            </div>
            {!!currTool?.description[language] && (
              <Description
                className="mt-3 mb-2 h-auto"
                text={currTool.description[language]}
                descriptionLineRows={2}
              />
            )}
            {collection.allow_delete && collection.type === CollectionType.builtIn && (
              <PluginAuthInAgent
                pluginPayload={{
                  provider: collection.name,
                  category: AuthCategory.tool,
                  providerType: collection.type,
                  detail: collection as any,
                }}
                authorizationLabel={t(($) => $['auth.authorize'], { ns: 'plugin' })}
                credentialId={credentialId}
                onAuthorizationItemClick={onAuthorizationItemClick}
              />
            )}
          </div>
          <form
            noValidate
            className="flex min-h-0 flex-1 flex-col"
            onSubmit={(event) => {
              event.preventDefault()
              if (isValid && !readonly) onSave?.(effectiveSetting)
            }}
          >
            <Tabs
              value={currType}
              onValueChange={setCurrType}
              className="flex min-h-0 flex-1 flex-col"
            >
              {showSettingTab ? (
                <TabsList className="h-9.5 shrink-0 px-4 pt-1">
                  <TabsTab value="info" className="py-2 system-sm-semibold">
                    {t(($) => $['setBuiltInTools.parameters'], { ns: 'tools' })}
                  </TabsTab>
                  <TabsTab value="setting" className="py-2 system-sm-semibold">
                    {t(($) => $['setBuiltInTools.setting'], { ns: 'tools' })}
                  </TabsTab>
                  <TabsIndicator />
                </TabsList>
              ) : (
                <div className="shrink-0 p-4 pb-1 system-sm-semibold-uppercase text-text-primary">
                  {t(($) => $['setBuiltInTools.parameters'], { ns: 'tools' })}
                </div>
              )}
              <SheetBody>
                {showSettingTab ? (
                  <>
                    <TabsPanel value="info">{infoUI}</TabsPanel>
                    <TabsPanel value="setting">
                      {showSettingAsDetails ? settingDetailsUI : settingUI}
                      {issues.map((issue) => (
                        <p
                          key={issue.parameter}
                          className={issue.warning ? 'text-text-warning' : 'text-text-destructive'}
                        >
                          {getIssueMessage(issue)}
                        </p>
                      ))}
                    </TabsPanel>
                  </>
                ) : (
                  infoUI
                )}
              </SheetBody>
            </Tabs>
            <SheetFooter>
              <ReadmeEntrance
                pluginDetail={collection as any}
                showDivider={false}
                className="me-auto min-w-0 p-0"
              />
              {showSettingTab && !readonly && (
                <>
                  <SheetClose render={<Button className="shrink-0" />}>
                    {t(($) => $['operation.cancel'], { ns: 'common' })}
                  </SheetClose>
                  <Button type="submit" variant="primary" disabled={!isValid} className="shrink-0">
                    {t(($) => $['operation.save'], { ns: 'common' })}
                  </Button>
                </>
              )}
            </SheetFooter>
          </form>
        </>
      )}
    </>
  )
}

export const SettingBuiltInToolContent = memo(SettingBuiltInToolContentImpl)
