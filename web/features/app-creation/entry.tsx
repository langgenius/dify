'use client'

import type { CreateAppPayload } from '@dify/contracts/api/console/apps/types.gen'
import type { DialogActions } from '@langgenius/dify-ui/dialog'
import type { ReactNode, Ref } from 'react'
import type { PromptAppMode } from './prompt-dialog'
import type { CreateAppTypeMenuProps } from './type-menu'
import { Dialog, DialogClose, DialogContent, DialogTitle } from '@langgenius/dify-ui/dialog'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { useMutation, useQuery, useQueryClient, useSuspenseQuery } from '@tanstack/react-query'
import { useAtomValue, useSetAtom } from 'jotai'
import dynamic from 'next/dynamic'
import { useImperativeHandle, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { isWorkflowAppMode } from '@/app/components/apps/app-type'
import AppsFull from '@/app/components/billing/apps-full-in-dialog'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import { pendingBuilderPromptAtom } from '@/features/dify-builder/creation/pending-prompt'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { useRouter } from '@/next/navigation'
import { consoleQuery } from '@/service/console'
import { getRedirection } from '@/utils/app-redirection'
import { trackCreateApp } from '@/utils/create-app-tracking'
import { getErrorMessage } from '@/utils/error-message'
import { hasPermission } from '@/utils/permission'
import { deriveAppName } from './derive-app-name'
import { CreateAppTypeMenu } from './type-menu'

const CreateAppPromptDialog = dynamic(() => import('./prompt-dialog'), { ssr: false })

type BlankAppMetadata = Pick<
  CreateAppPayload,
  'name' | 'description' | 'icon_type' | 'icon' | 'icon_background'
>

type AppCreationFlowProps = {
  children: (controls: {
    onSelectType: (mode: CreateAppPayload['mode']) => void
    onCreateBlank: (mode: CreateAppPayload['mode'], metadata: BlankAppMetadata) => void
    disabled: boolean
    loading: boolean
    error: string
  }) => ReactNode
  onCreateTemplate?: () => void
  loadingRef?: Ref<boolean>
}

export function AppCreationFlow({ children, onCreateTemplate, loadingRef }: AppCreationFlowProps) {
  const { t } = useTranslation(['app', 'billing', 'common'])
  const { push } = useRouter()
  const { data: systemFeatures } = useSuspenseQuery(systemFeaturesQueryOptions())
  const isCloud = systemFeatures.deployment_edition === 'CLOUD'
  const { data: appQuota } = useQuery(
    consoleQuery.features.get.queryOptions({
      enabled: isCloud,
      select: (features) => features.apps,
    }),
  )
  const { data: currentUserId } = useSuspenseQuery({
    ...userProfileQueryOptions(),
    select: (data) => data.profile.id,
  })
  const workspacePermissionKeys = useAtomValue(workspacePermissionKeysAtom)
  const canCreateApp = hasPermission(workspacePermissionKeys, 'app.create_and_management')
  const queryClient = useQueryClient()
  const setPendingCreation = useSetAtom(pendingBuilderPromptAtom)
  const createMutation = useMutation(
    consoleQuery.apps.post.mutationOptions({ meta: { errorToast: false } }),
  )
  const [starter, setStarter] = useState<{ mode: PromptAppMode; open: boolean } | null>(null)
  const starterActionsRef = useRef<DialogActions>(null)
  const [showQuota, setShowQuota] = useState(false)
  const [isRedirecting, setIsRedirecting] = useState(false)
  const isBusy = createMutation.isPending || isRedirecting
  const isMutating = () =>
    isBusy || queryClient.isMutating({ mutationKey: consoleQuery.apps.post.mutationKey() }) > 0
  useImperativeHandle(loadingRef, () => isBusy, [isBusy])
  const error = createMutation.error
    ? getErrorMessage(createMutation.error) || t(($) => $['newApp.appCreateFailed'], { ns: 'app' })
    : ''
  const isAppsFull = isCloud && !!appQuota && appQuota.limit > 0 && appQuota.size >= appQuota.limit
  const unavailable = !canCreateApp
  const isStarterOpen = !!(starter?.open && canCreateApp)

  const create = (
    mode: CreateAppPayload['mode'],
    {
      prompt,
      metadata,
      onCreated,
    }: { prompt?: string; metadata?: BlankAppMetadata; onCreated?: () => void } = {},
  ) => {
    if (unavailable || isAppsFull || isMutating()) return
    const goal = prompt?.trim()
    if (prompt !== undefined && !goal) return
    createMutation.mutate(
      {
        body: {
          mode,
          name: (goal && deriveAppName(goal)) || t(($) => $['newApp.untitled'], { ns: 'app' }),
          description: '',
          icon_type: 'emoji',
          icon: '\u{1F916}',
          icon_background: '#FFEAD5',
          ...metadata,
        },
      },
      {
        onSuccess: (app) => {
          void (async () => {
            if (metadata) setIsRedirecting(true)
            try {
              const tracking = trackCreateApp({ source: 'studio_blank', appMode: mode })
              if (metadata) await tracking
            } catch {
              // Analytics must not prevent navigation after creation succeeds.
            }
            if (goal) setPendingCreation({ appId: app.id, prompt: goal })
            onCreated?.()
            getRedirection(app, push, {
              currentUserId,
              resourceMaintainer: app.maintainer,
              workspacePermissionKeys,
              isRbacEnabled: systemFeatures.rbac_enabled,
            })
          })()
        },
      },
    )
  }

  const onSelectType = (mode: CreateAppPayload['mode']) => {
    if (unavailable || isMutating()) return
    createMutation.reset()
    if (isAppsFull) {
      setShowQuota(true)
      return
    }
    if (isWorkflowAppMode(mode)) {
      setStarter({ mode, open: true })
      return
    }
    create(mode)
  }

  return (
    <>
      {children({
        onSelectType,
        onCreateBlank: (mode, metadata) => create(mode, { metadata }),
        disabled: unavailable,
        loading: isBusy,
        error: isStarterOpen ? '' : error,
      })}
      {starter && (
        <CreateAppPromptDialog
          open={isStarterOpen}
          actionsRef={starterActionsRef}
          onOpenChange={(open, details) => {
            if (open) return
            if (details.reason !== 'imperative-action' && isMutating()) {
              details.cancel()
              return
            }
            createMutation.reset()
            setStarter((current) => current && { ...current, open: false })
          }}
          mode={starter.mode}
          onCreate={(prompt) => {
            create(starter.mode, { prompt, onCreated: () => starterActionsRef.current?.close() })
          }}
          onCreateTemplate={onCreateTemplate}
          isCreating={isBusy}
          disabled={unavailable || isAppsFull}
          isAppsFull={isAppsFull}
          error={error}
        />
      )}
      <Dialog open={showQuota} onOpenChange={setShowQuota}>
        <DialogContent>
          <DialogTitle className="sr-only">
            {t(($) => $['apps.fullTip1'], { ns: 'billing' })}
          </DialogTitle>
          <div className="pt-12">
            <AppsFull loc="app-create" />
          </div>
          <DialogClose
            render={
              <IconButton
                variant="ghost"
                aria-label={t(($) => $['operation.close'], { ns: 'common' })}
                className="absolute inset-e-3 top-3"
              >
                <span aria-hidden className="i-ri-close-line size-4" />
              </IconButton>
            }
          />
        </DialogContent>
      </Dialog>
    </>
  )
}

export function CreateAppEntry(
  props: Omit<CreateAppTypeMenuProps, 'onSelectType' | 'disabled' | 'loading'>,
) {
  return (
    <AppCreationFlow onCreateTemplate={props.onCreateTemplate}>
      {({ onSelectType, disabled, loading, error }) => (
        <div className="flex max-w-full min-w-0 flex-col items-end gap-2">
          <CreateAppTypeMenu
            {...props}
            disabled={disabled}
            loading={loading}
            onSelectType={onSelectType}
          />
          {error && (
            <p role="alert" className="max-w-80 system-sm-regular text-text-destructive">
              {error}
            </p>
          )}
        </div>
      )}
    </AppCreationFlow>
  )
}
