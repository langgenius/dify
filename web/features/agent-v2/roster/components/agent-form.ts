import type {
  AgentAppCreatePayload,
  AgentAppPartial,
} from '@dify/contracts/api/console/agent/types.gen'
import type { AgentComposerAgentResponse } from '@dify/contracts/api/console/apps/types.gen'
import type { AutoAvatarButtonProps } from '@/app/components/base/auto-avatar/auto-avatar-button'
import type { ResolvedAutoAvatarPayload } from '@/app/components/base/auto-avatar/use-auto-avatar'
import type { IconPickerInputValue, IconPickerValue } from '@/app/components/base/icon-picker'
import { useEffect, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import {
  toManualIconPayload,
  useAutoAvatar,
} from '@/app/components/base/auto-avatar/use-auto-avatar'
import { toast } from '@/app/notifications'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import { runWithCleanup } from '@/utils/run-with-cleanup'

type AgentFormField = 'description' | 'name' | 'role'

export type AgentFormValues = {
  [Field in AgentFormField]-?: NonNullable<AgentAppCreatePayload[Field]>
}

export type AgentFormSource = Pick<
  AgentAppPartial,
  'description' | 'icon' | 'icon_background' | 'icon_type' | 'icon_url' | 'id' | 'name' | 'role'
>

export type AgentIconSelection =
  | IconPickerValue
  | {
      type: 'link'
      icon: string
      url: string
    }

export type AgentAutoAvatarAction = Pick<
  AutoAvatarButtonProps,
  'isAutoActive' | 'isGenerating' | 'disabled' | 'onClick'
>

export const defaultAgentIcon = {
  type: 'emoji',
  icon: '🧸',
  background: '#F5F3FF',
} satisfies IconPickerValue

type AgentIconSource =
  | Pick<AgentAppPartial, 'icon' | 'icon_background' | 'icon_type' | 'icon_url'>
  | Pick<AgentComposerAgentResponse, 'icon' | 'icon_background' | 'icon_type'>

export const createAgentIconSelection = (agent: AgentIconSource): AgentIconSelection => {
  if (agent.icon_type === 'image' && agent.icon) {
    return {
      type: 'image',
      fileId: agent.icon,
      url: ('icon_url' in agent ? agent.icon_url : undefined) ?? agent.icon,
    }
  }

  if (agent.icon_type === 'link' && agent.icon) {
    return {
      type: 'link',
      icon: agent.icon,
      url: agent.icon,
    }
  }

  return {
    type: 'emoji',
    icon: agent.icon || defaultAgentIcon.icon,
    background: agent.icon_background || defaultAgentIcon.background,
  }
}

export const getAgentIconKey = (icon: AgentIconSelection) => {
  if (icon.type === 'emoji') return `${icon.type}:${icon.icon}:${icon.background}`

  if (icon.type === 'image') return `${icon.type}:${icon.fileId}`

  return `${icon.type}:${icon.icon}`
}

export const readAgentFormValues = (form: HTMLFormElement): AgentFormValues => {
  const formValues = new FormData(form)
  const readField = (key: string) => {
    const value = formValues.get(key)
    return typeof value === 'string' ? value : ''
  }
  return {
    name: readField('name'),
    role: readField('role'),
    description: readField('description'),
  }
}

export const toAgentIconFields = (icon: ResolvedAutoAvatarPayload) => ({
  icon_type: icon.icon_type ?? undefined,
  icon: icon.icon ?? undefined,
  icon_background: icon.icon_background ?? undefined,
})

/**
 * Shared auto-avatar wiring for Agent form dialogs.
 *
 * Keeps manual submissions synchronous, guards against rapid double-submit and
 * unmounted post-upload callbacks, reports preparing state to parent dialog
 * dismissal guards, and surfaces upload failures via error toast.
 */
export function useAgentFormAutoAvatar<TManual extends IconPickerInputValue | undefined>({
  defaultAuto,
  initialIcon,
  fields,
  pending,
  onPreparingChange,
}: {
  defaultAuto: boolean
  initialIcon: TManual
  fields: AgentFormValues
  pending: boolean
  onPreparingChange?: (preparing: boolean) => void
}) {
  const { t: tCommon } = useTranslation(['common'])
  const describeRequestError = useRequestErrorDescriber()
  const autoAvatar = useAutoAvatar({
    defaultAuto,
    initialIcon,
    name: fields.name,
    role: fields.role,
    description: fields.description,
    fileName: 'agent-avatar.png',
    emptySeedName: 'agent',
  })

  const mountedRef = useRef(true)
  const submittingRef = useRef(false)
  const onPreparingChangeRef = useRef(onPreparingChange)

  useEffect(() => {
    onPreparingChangeRef.current = onPreparingChange
  }, [onPreparingChange])

  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
      if (submittingRef.current) {
        submittingRef.current = false
        onPreparingChangeRef.current?.(false)
      }
    }
  }, [])

  const busy = pending || autoAvatar.isUploading

  const autoAvatarAction: AgentAutoAvatarAction | undefined = autoAvatar.canAutoGenerate
    ? {
        isAutoActive: autoAvatar.isAutoActive,
        isGenerating: autoAvatar.isGenerating,
        disabled: busy,
        onClick: autoAvatar.regenerate,
      }
    : undefined

  const submitWithIcon = (
    formValues: AgentFormValues,
    onResolved: (icon: ResolvedAutoAvatarPayload) => void,
  ) => {
    if (busy || submittingRef.current) return
    if (!autoAvatar.canAutoGenerate || autoAvatar.mode === 'manual') {
      onResolved(toManualIconPayload(autoAvatar.manualIcon))
      return
    }

    submittingRef.current = true
    onPreparingChange?.(true)
    void (async () => {
      return await runWithCleanup(
        async () => {
          try {
            const resolved = await autoAvatar.resolveForSubmit(formValues)
            if (!mountedRef.current) return
            onResolved(resolved)
          } catch (error) {
            if (!mountedRef.current) return
            toast.error(
              describeRequestError(
                error,
                tCommon(($) => $['imageUploader.uploadFromComputerUploadError']),
              ),
            )
          }
        },
        () => {
          submittingRef.current = false
          onPreparingChangeRef.current?.(false)
        },
      )
    })()
  }

  return {
    autoAvatar,
    autoAvatarAction,
    busy,
    submitWithIcon,
  }
}
