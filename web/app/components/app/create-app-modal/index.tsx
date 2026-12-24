import type { DialogProps } from '@langgenius/dify-ui/dialog'
import type { HotkeyChord } from '@tanstack/react-hotkeys'
import type { AppType } from '@/app/components/apps/app-type'
import type { IconPickerValue } from '@/app/components/base/icon-picker'
import { zPostAppsBody } from '@dify/contracts/api/console/apps/zod.gen'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { DialogClose } from '@langgenius/dify-ui/dialog'
import { Field } from '@langgenius/dify-ui/field'
import { Fieldset, FieldsetLegend } from '@langgenius/dify-ui/fieldset'
import { Input } from '@langgenius/dify-ui/input'
import { Kbd, KbdGroup } from '@langgenius/dify-ui/kbd'
import { Separator } from '@langgenius/dify-ui/separator'
import { Textarea } from '@langgenius/dify-ui/textarea'
import { useTimeout } from '@langgenius/dify-ui/use-timeout'
import { useFormatForDisplay, useHotkey } from '@tanstack/react-hotkeys'
import { useMutation, useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useCallback, useEffect, useId, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router'
import { AutoAvatarButton } from '@/app/components/base/auto-avatar/auto-avatar-button'
import { useAutoAvatar } from '@/app/components/base/auto-avatar/use-auto-avatar'
import {
  IconPicker,
  IconPickerContent,
  IconPickerIcon,
  IconPickerTrigger,
} from '@/app/components/base/icon-picker'
import AppsFull from '@/app/components/billing/apps-full-in-dialog'
import { getCountQuota, isQuotaReached } from '@/app/components/billing/quota'
import { toast } from '@/app/notifications'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import { CreateAppDialogShell } from '@/features/app-creation/dialog-shell'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { useResolvedTheme } from '@/features/theme/hooks'
import { consoleQuery } from '@/service/console'
import { getRedirectionPath } from '@/utils/app-redirection'
import { trackCreateApp } from '@/utils/create-app-tracking'
import { getErrorMessage } from '@/utils/error-message'
import { hasPermission } from '@/utils/permission'
import { basePath } from '@/utils/var'

type CreateAppProps = {
  onCreateFromTemplate?: () => void
  defaultAppMode?: AppType
}

type CreateAppInnerProps = CreateAppProps & {
  onCreatingChange?: (creating: boolean) => void
}

const CREATE_APP_HOTKEY = 'Mod+Enter' satisfies HotkeyChord
const DEFAULT_APP_ICON = {
  type: 'emoji',
  icon: '🤖',
  background: '#FFEAD5',
} as const satisfies IconPickerValue

const shouldExpandBeginnerAppTypes = (appMode?: AppType) => {
  return appMode === 'chat' || appMode === 'agent-chat' || appMode === 'completion'
}

function CreateApp({
  onCreateFromTemplate,
  defaultAppMode,
  onCreatingChange,
}: CreateAppInnerProps) {
  const formatForDisplay = useFormatForDisplay()
  const { t } = useTranslation(['app'])
  const navigate = useNavigate()
  const descriptionInputId = useId()
  const contentRef = useRef<HTMLDivElement>(null)

  const [appMode, setAppMode] = useState<AppType>(defaultAppMode || 'advanced-chat')
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const autoAvatar = useAutoAvatar({
    defaultAuto: true,
    initialIcon: DEFAULT_APP_ICON,
    name,
    description,
    fileName: 'app-icon.png',
    emptySeedName: 'app',
  })
  const { resolveForSubmit: resolveAppIconForSubmit } = autoAvatar
  const [isAppTypeExpanded, setIsAppTypeExpanded] = useState(() =>
    shouldExpandBeginnerAppTypes(defaultAppMode),
  )

  const { data: systemFeatures } = useSuspenseQuery(systemFeaturesQueryOptions())
  const { data: appQuota } = useQuery(
    consoleQuery.features.get.queryOptions({
      select: (data) => getCountQuota(data.apps),
    }),
  )
  const isAppQuotaUnavailable = appQuota === undefined
  const isAppsFull = appQuota !== undefined && isQuotaReached(appQuota)
  const { data: currentUserId } = useSuspenseQuery({
    ...userProfileQueryOptions(),
    select: (data) => data.profile.id,
  })
  const workspacePermissionKeys = useAtomValue(workspacePermissionKeysAtom)
  const isRbacEnabled = systemFeatures.rbac_enabled
  const canCreateApp = hasPermission(workspacePermissionKeys, 'app.create_and_management')
  const { mutateAsync: createApp } = useMutation(
    consoleQuery.apps.post.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const creatingRef = useRef(false)
  const mountedRef = useRef(true)
  const onCreatingChangeRef = useRef(onCreatingChange)
  const [isCreating, setIsCreating] = useState(false)

  useEffect(() => {
    onCreatingChangeRef.current = onCreatingChange
  }, [onCreatingChange])

  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
      onCreatingChangeRef.current?.(false)
    }
  }, [])

  const onCreate = useCallback(async () => {
    if (isAppQuotaUnavailable || isAppsFull || !canCreateApp) return

    if (!appMode) {
      toast.error(t(($) => $['newApp.appTypeRequired'], { ns: 'app' }))
      return
    }
    const appModeResult = zPostAppsBody.shape.mode.safeParse(appMode)
    if (!appModeResult.success) {
      toast.error(t(($) => $['newApp.appTypeRequired'], { ns: 'app' }))
      return
    }
    if (!name.trim()) {
      toast.error(t(($) => $['newApp.nameNotEmpty'], { ns: 'app' }))
      return
    }
    if (creatingRef.current) return
    creatingRef.current = true
    setIsCreating(true)
    onCreatingChangeRef.current?.(true)
    try {
      const resolvedIcon = await resolveAppIconForSubmit({ name, description })
      if (!mountedRef.current) return
      const app = await createApp({
        body: {
          name,
          description,
          icon_type: resolvedIcon.icon_type ?? DEFAULT_APP_ICON.type,
          icon: resolvedIcon.icon ?? DEFAULT_APP_ICON.icon,
          icon_background: resolvedIcon.icon_background ?? undefined,
          mode: appModeResult.data,
        },
      })

      try {
        await trackCreateApp({ source: 'studio_blank', appMode })
      } catch {
        // Analytics should not turn a successful app creation into a failed flow.
      }

      // Keep the dialog open until the new app replaces this page; closing first
      // shows the list underneath while the new app loads.
      void navigate(
        getRedirectionPath(app, {
          currentUserId,
          resourceMaintainer: app.maintainer,
          workspacePermissionKeys,
          isRbacEnabled,
          isAppDeployEnabled: systemFeatures.enable_app_deploy,
        }),
      )
    } catch (error) {
      // Only a failure re-enables the form; after success it stays busy so it cannot submit twice.
      creatingRef.current = false
      onCreatingChangeRef.current?.(false)
      if (!mountedRef.current) return
      setIsCreating(false)
      toast.error(getErrorMessage(error) ?? t(($) => $['newApp.appCreateFailed'], { ns: 'app' }))
    }
  }, [
    isAppQuotaUnavailable,
    isAppsFull,
    canCreateApp,
    currentUserId,
    name,
    t,
    appMode,
    resolveAppIconForSubmit,
    description,
    navigate,
    workspacePermissionKeys,
    isRbacEnabled,
    systemFeatures.enable_app_deploy,
    createApp,
  ])

  const onCreateRef = useRef(onCreate)
  useEffect(() => {
    onCreateRef.current = onCreate
  }, [onCreate])

  const createAppTimeout = useTimeout()
  const handleCreateApp = () => {
    createAppTimeout.start(300, () => {
      void onCreateRef.current()
    })
  }
  const createDisabled = isAppQuotaUnavailable || isAppsFull || !canCreateApp || !name.trim()
  useHotkey(
    CREATE_APP_HOTKEY,
    (event) => {
      if (event.defaultPrevented || event.isComposing) return
      event.preventDefault()
      event.stopPropagation()
      if (event.repeat) return
      handleCreateApp()
    },
    {
      target: contentRef,
      enabled: !createDisabled && !isCreating,
      ignoreInputs: false,
      preventDefault: false,
      stopPropagation: false,
    },
  )
  return (
    <>
      <div
        ref={contentRef}
        className="flex h-full justify-center overflow-x-hidden overflow-y-auto"
      >
        <div className="flex flex-1 shrink-0 justify-end">
          <div className="px-10">
            <div className="h-6 w-full 2xl:h-34.75" />
            <div className="pt-1 pb-6">
              <span className="title-2xl-semi-bold text-text-primary">
                {t(($) => $['newApp.startFromBlank'], { ns: 'app' })}
              </span>
            </div>
            <div className="mb-2 leading-6">
              <span className="system-sm-semibold text-text-secondary">
                {t(($) => $['newApp.chooseAppType'], { ns: 'app' })}
              </span>
            </div>
            <div className="flex w-165 flex-col gap-4">
              <div>
                <div className="flex flex-row gap-2">
                  <AppTypeCard
                    active={appMode === 'workflow'}
                    title={t(($) => $['types.workflow'], { ns: 'app' })}
                    description={t(($) => $['newApp.workflowShortDescription'], { ns: 'app' })}
                    icon={
                      <div className="flex size-6 items-center justify-center rounded-md bg-components-icon-bg-indigo-solid">
                        <span
                          aria-hidden
                          className="i-ri-exchange-2-fill size-4 text-components-avatar-shape-fill-stop-100"
                        />
                      </div>
                    }
                    onClick={() => {
                      setAppMode('workflow')
                    }}
                  />
                  <AppTypeCard
                    active={appMode === 'advanced-chat'}
                    title={t(($) => $['types.advanced'], { ns: 'app' })}
                    description={t(($) => $['newApp.advancedShortDescription'], { ns: 'app' })}
                    icon={
                      <div className="flex size-6 items-center justify-center rounded-md bg-components-icon-bg-blue-light-solid">
                        <span
                          aria-hidden
                          className="i-custom-vender-solid-communication-bubble-text-mod size-4 text-components-avatar-shape-fill-stop-100"
                        />
                      </div>
                    }
                    onClick={() => {
                      setAppMode('advanced-chat')
                    }}
                  />
                </div>
              </div>
              <div>
                <div className="mb-2 flex items-center">
                  <button
                    type="button"
                    className="flex items-center border-0 bg-transparent p-0 text-start focus-visible:outline-1 focus-visible:outline-offset-0 focus-visible:outline-components-input-border-active focus-visible:outline-solid"
                    onClick={() => setIsAppTypeExpanded(!isAppTypeExpanded)}
                  >
                    <span className="system-2xs-medium-uppercase text-text-tertiary">
                      {t(($) => $['newApp.forBeginners'], { ns: 'app' })}
                    </span>
                    <span
                      aria-hidden
                      className={`ms-1 i-ri-arrow-right-s-line size-4 text-text-tertiary transition-transform ${isAppTypeExpanded ? 'rotate-90' : ''}`}
                    />
                  </button>
                </div>
                {isAppTypeExpanded && (
                  <div className="flex flex-row gap-2">
                    <AppTypeCard
                      active={appMode === 'chat'}
                      title={t(($) => $['types.chatbot'], { ns: 'app' })}
                      description={t(($) => $['newApp.chatbotShortDescription'], { ns: 'app' })}
                      icon={
                        <div className="flex size-6 items-center justify-center rounded-md bg-components-icon-bg-blue-solid">
                          <span
                            aria-hidden
                            className="i-custom-vender-solid-communication-chat-bot size-4 text-components-avatar-shape-fill-stop-100"
                          />
                        </div>
                      }
                      onClick={() => {
                        setAppMode('chat')
                      }}
                    />
                    <AppTypeCard
                      active={appMode === 'agent-chat'}
                      title={t(($) => $['types.agent'], { ns: 'app' })}
                      description={t(($) => $['newApp.agentShortDescription'], { ns: 'app' })}
                      icon={
                        <div className="flex size-6 items-center justify-center rounded-md bg-components-icon-bg-violet-solid">
                          <span
                            aria-hidden
                            className="i-custom-vender-solid-communication-logic size-4 text-components-avatar-shape-fill-stop-100"
                          />
                        </div>
                      }
                      onClick={() => {
                        setAppMode('agent-chat')
                      }}
                    />
                    <AppTypeCard
                      active={appMode === 'completion'}
                      title={t(($) => $['newApp.completeApp'], { ns: 'app' })}
                      description={t(($) => $['newApp.completionShortDescription'], { ns: 'app' })}
                      icon={
                        <div className="flex size-6 items-center justify-center rounded-md bg-components-icon-bg-teal-solid">
                          <span
                            aria-hidden
                            className="i-custom-vender-solid-communication-list-sparkle size-4 text-components-avatar-shape-fill-stop-100"
                          />
                        </div>
                      }
                      onClick={() => {
                        setAppMode('completion')
                      }}
                    />
                  </div>
                )}
              </div>
              <Separator />
              <Fieldset className="flex items-center space-x-3">
                <div className="flex-1">
                  <FieldsetLegend className="mb-1 flex h-6 items-center system-sm-semibold">
                    {t(($) => $['newApp.captionName'], { ns: 'app' })}
                  </FieldsetLegend>
                  <Field name="name">
                    <Input
                      aria-label={t(($) => $['newApp.name'], { ns: 'app' })}
                      value={name}
                      onChange={(e) => setName(e.target.value)}
                      placeholder={t(($) => $['newApp.appNamePlaceholder'], { ns: 'app' })}
                    />
                  </Field>
                </div>
                <div className="relative shrink-0">
                  <IconPicker
                    value={autoAvatar.displayIcon}
                    onValueChange={autoAvatar.selectManualIcon}
                  >
                    <IconPickerTrigger
                      aria-label={t(($) => $['iconPicker.title'], { ns: 'app' })}
                      className="shrink-0 rounded-2xl"
                    >
                      <IconPickerIcon size="xxl" className="rounded-2xl" />
                    </IconPickerTrigger>
                    <IconPickerContent />
                  </IconPicker>
                  {autoAvatar.canAutoGenerate && (
                    <AutoAvatarButton
                      isAutoActive={autoAvatar.isAutoActive}
                      isGenerating={autoAvatar.isGenerating}
                      disabled={isCreating}
                      size="xs"
                      className="absolute -end-1 -bottom-1 rounded-full shadow-xs"
                      onClick={autoAvatar.regenerate}
                    />
                  )}
                </div>
              </Fieldset>
              <div>
                <div className="mb-1 flex h-6 items-center">
                  <label
                    htmlFor={descriptionInputId}
                    className="system-sm-semibold text-text-secondary"
                  >
                    {t(($) => $['newApp.captionDescription'], { ns: 'app' })}
                  </label>
                  <span className="ms-1 system-xs-regular text-text-tertiary">
                    ({t(($) => $['newApp.optional'], { ns: 'app' })})
                  </span>
                </div>
                <Textarea
                  id={descriptionInputId}
                  className="resize-none"
                  placeholder={t(($) => $['newApp.appDescriptionPlaceholder'], { ns: 'app' })}
                  value={description}
                  onValueChange={(value) => setDescription(value)}
                />
              </div>
            </div>
            {isAppsFull && <AppsFull className="mt-4" loc="app-create" />}
            <div className="flex items-center justify-between pt-5 pb-10">
              <button
                type="button"
                disabled={isCreating}
                className="flex items-center gap-1 border-none bg-transparent p-0 text-start system-xs-regular text-text-tertiary focus-visible:outline-1 focus-visible:outline-offset-0 focus-visible:outline-components-input-border-active focus-visible:outline-solid"
                onClick={onCreateFromTemplate}
              >
                <span>{t(($) => $['newApp.noIdeaTip'], { ns: 'app' })}</span>
                <div className="p-px">
                  <span aria-hidden className="i-ri-arrow-right-line size-3.5" />
                </div>
              </button>
              <div className="flex gap-2">
                <DialogClose disabled={isCreating} render={<Button />}>
                  {t(($) => $['newApp.Cancel'], { ns: 'app' })}
                </DialogClose>
                <Button
                  disabled={createDisabled}
                  loading={isCreating}
                  variant="primary"
                  onClick={handleCreateApp}
                >
                  <span>{t(($) => $['newApp.Create'], { ns: 'app' })}</span>
                  <KbdGroup>
                    {formatForDisplay(CREATE_APP_HOTKEY, { parts: true }).map((key) => (
                      <Kbd key={key} color="white">
                        {key}
                      </Kbd>
                    ))}
                  </KbdGroup>
                </Button>
              </div>
            </div>
          </div>
        </div>
        <div className="relative flex h-full flex-1 shrink justify-start overflow-hidden">
          <div className="absolute inset-s-0 inset-e-0 top-0 h-6 border-b border-b-divider-subtle 2xl:h-34.75"></div>
          <div className="max-w-190 border-x border-x-divider-subtle">
            <div className="h-6 2xl:h-34.75" />
            <AppPreview mode={appMode} />
            <div className="absolute inset-x-0 border-b border-b-divider-subtle"></div>
            <div
              className="flex h-112 w-166 items-center justify-center"
              style={{
                background:
                  'repeating-linear-gradient(135deg, transparent, transparent 2px, rgba(16,24,40,0.04) 4px,transparent 3px, transparent 6px)',
              }}
            >
              <AppScreenShot show={appMode === 'chat'} mode={'chat'} />
              <AppScreenShot show={appMode === 'advanced-chat'} mode={'advanced-chat'} />
              <AppScreenShot show={appMode === 'agent-chat'} mode={'agent-chat'} />
              <AppScreenShot show={appMode === 'completion'} mode={'completion'} />
              <AppScreenShot show={appMode === 'workflow'} mode={'workflow'} />
            </div>
            <div className="absolute inset-x-0 border-b border-b-divider-subtle"></div>
          </div>
        </div>
      </div>
    </>
  )
}
type CreateAppDialogProps = CreateAppProps & Pick<DialogProps, 'open' | 'onOpenChange'>
const CreateAppModal = ({
  open,
  onOpenChange,
  onCreateFromTemplate,
  defaultAppMode,
}: CreateAppDialogProps) => {
  const { t } = useTranslation(['app'])
  const creatingRef = useRef(false)
  const handleCreatingChange = useCallback((creating: boolean) => {
    creatingRef.current = creating
  }, [])

  return (
    <CreateAppDialogShell
      open={open}
      onOpenChange={(nextOpen, details) => {
        if (!nextOpen && details.reason !== 'imperative-action' && creatingRef.current) {
          details.cancel()
          return
        }
        onOpenChange?.(nextOpen, details)
      }}
      title={t(($) => $['newApp.startFromBlank'], { ns: 'app' })}
    >
      <CreateApp
        onCreateFromTemplate={onCreateFromTemplate}
        defaultAppMode={defaultAppMode}
        onCreatingChange={handleCreatingChange}
      />
    </CreateAppDialogShell>
  )
}

export default CreateAppModal

type AppTypeCardProps = {
  icon: React.JSX.Element
  title: string
  description: string
  active: boolean
  onClick: () => void
}
function AppTypeCard({ icon, title, description, active, onClick }: AppTypeCardProps) {
  return (
    <button
      type="button"
      className={cn(
        'relative box-content h-21 w-47.75 rounded-xl border-[0.5px] border-components-option-card-option-border bg-components-panel-on-panel-item-bg p-3 text-start shadow-xs outline-hidden hover:shadow-md focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
        active
          ? 'shadow-md outline-[1.5px] outline-components-option-card-option-selected-border outline-solid'
          : '',
      )}
      onClick={onClick}
    >
      {icon}
      <div className="mt-2 mb-0.5 system-sm-semibold text-text-secondary">{title}</div>
      <div className="line-clamp-2 system-xs-regular text-text-tertiary" title={description}>
        {description}
      </div>
    </button>
  )
}

function AppPreview({ mode }: { mode: AppType }) {
  const { t } = useTranslation(['app'])
  const previewInfo = (() => {
    switch (mode) {
      case 'chat':
        return {
          title: t(($) => $['types.chatbot'], { ns: 'app' }),
          description: t(($) => $['newApp.chatbotUserDescription'], { ns: 'app' }),
        }
      case 'advanced-chat':
        return {
          title: t(($) => $['types.advanced'], { ns: 'app' }),
          description: t(($) => $['newApp.advancedUserDescription'], { ns: 'app' }),
        }
      case 'agent-chat':
        return {
          title: t(($) => $['types.agent'], { ns: 'app' }),
          description: t(($) => $['newApp.agentUserDescription'], { ns: 'app' }),
        }
      case 'completion':
        return {
          title: t(($) => $['newApp.completeApp'], { ns: 'app' }),
          description: t(($) => $['newApp.completionUserDescription'], { ns: 'app' }),
        }
      case 'workflow':
        return {
          title: t(($) => $['types.workflow'], { ns: 'app' }),
          description: t(($) => $['newApp.workflowUserDescription'], { ns: 'app' }),
        }
      default:
        return {
          title: t(($) => $['types.workflow'], { ns: 'app' }),
          description: t(($) => $['newApp.workflowUserDescription'], { ns: 'app' }),
        }
    }
  })()
  return (
    <div className="px-8 py-4">
      <h4 className="system-sm-semibold-uppercase text-text-secondary">{previewInfo.title}</h4>
      <div className="mt-1 min-h-8 max-w-96 system-xs-regular text-text-tertiary">
        <span>{previewInfo.description}</span>
      </div>
    </div>
  )
}

function AppScreenShot({ mode, show }: { mode: AppType; show: boolean }) {
  const theme = useResolvedTheme()
  const modeToImageMap = {
    chat: 'Chatbot',
    'advanced-chat': 'Chatflow',
    'agent-chat': 'Agent',
    completion: 'TextGenerator',
    workflow: 'Workflow',
  }
  return (
    <picture>
      <source
        media="(resolution: 1x)"
        srcSet={`${basePath}/screenshots/${theme}/${modeToImageMap[mode]}.png`}
      />
      <source
        media="(resolution: 2x)"
        srcSet={`${basePath}/screenshots/${theme}/${modeToImageMap[mode]}@2x.png`}
      />
      <source
        media="(resolution: 3x)"
        srcSet={`${basePath}/screenshots/${theme}/${modeToImageMap[mode]}@3x.png`}
      />
      <img
        className={show ? '' : 'hidden'}
        src={`${basePath}/screenshots/${theme}/${modeToImageMap[mode]}.png`}
        alt="App Screen Shot"
        width={664}
        height={448}
      />
    </picture>
  )
}
