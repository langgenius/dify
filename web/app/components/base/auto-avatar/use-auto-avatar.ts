import type { AutoAvatarResult } from './spec'
import type { IconPickerInputValue, IconPickerValue } from '@/app/components/base/icon-picker'
import { useMutation } from '@tanstack/react-query'
import { useDebouncedValue } from 'foxact/use-debounced-value'
import { useCallback, useEffect, useRef, useState } from 'react'
import { DISABLE_UPLOAD_IMAGE_AS_ICON } from '@/config'
import { consoleQuery } from '@/service/console'
import { runWithCleanup } from '@/utils/run-with-cleanup'
import { renderAutoAvatarDataUrl, renderAutoAvatarPngFile } from './render'
import { getAutoAvatarGenerator } from './runtime'
import { buildAvatarDesc } from './spec'

export type ResolvedAutoAvatarPayload = {
  icon_type: 'emoji' | 'image' | 'link' | null
  icon: string | null
  icon_background?: string | null
}

type GeneratedAvatarPreview = {
  requestKey: string
  avatar: AutoAvatarResult
  previewUrl: string
}

type SettledGeneration = {
  requestKey: string
  preview: GeneratedAvatarPreview | null
}

type UseAutoAvatarOptions<TManual extends IconPickerInputValue | undefined> = {
  /**
   * Initial generation mode (captured once on mount).
   * Pass `true` for blank create dialogs and `false` for edit/duplicate/template flows.
   * Callers that reuse a dialog must remount the form session when reopening.
   */
  defaultAuto: boolean
  /**
   * Initial/fallback manual icon (captured once on mount) displayed before an
   * auto-generated avatar is produced or when generation is unavailable.
   */
  initialIcon: TManual
  /** Current entity name driving the avatar seed and classifier. */
  name: string
  /** Optional agent role combined with description for semantic traits. */
  role?: string
  /** Optional entity description for semantic traits. */
  description?: string
  /** `File.name` used when uploading the rendered PNG on submit (defaults to `'agent-avatar.png'`). */
  fileName?: string
  /** Fallback seed name when the user clicks Generate before entering any text. */
  emptySeedName?: string
  /** Debounce delay in ms for typing-triggered generation. */
  debounceMs?: number
}

const DEFAULT_DEBOUNCE_MS = 250

function makeRequestKey(seedName: string, desc: string, variant: number): string {
  return `${seedName}\0${desc}\0${variant}`
}

/** Convert a manual `IconPickerInputValue` into the API icon payload shape. */
export function toManualIconPayload(
  icon: IconPickerInputValue | undefined,
): ResolvedAutoAvatarPayload {
  if (!icon) {
    return {
      icon_type: null,
      icon: null,
      icon_background: null,
    }
  }
  if (icon.type === 'emoji') {
    return {
      icon_type: 'emoji',
      icon: icon.icon,
      icon_background: icon.background ?? undefined,
    }
  }
  if (icon.type === 'image') {
    return {
      icon_type: 'image',
      icon: icon.fileId,
      icon_background: undefined,
    }
  }
  return {
    icon_type: 'link',
    icon: icon.url,
    icon_background: undefined,
  }
}

/**
 * Manages live Agent Faces auto-generation alongside manual IconPicker overrides.
 *
 * Caller contracts:
 * - `defaultAuto` and `initialIcon` are mount-only; remount the owning form session to reset.
 * - `mode` reflects user preference (`'auto' | 'manual'`), while `isAutoActive` is `true` only
 *   when auto mode is active and currently displaying or generating a face (use `isAutoActive`
 *   for `AutoAvatarButton` shuffle/generate affordances and dirty-icon checks).
 * - Typing name/role/description updates the preview after `debounceMs` while in `'auto'` mode.
 * - Picking an emoji or image in `IconPicker` switches to `'manual'` mode so subsequent text
 *   edits never overwrite the user's explicit selection.
 * - Clicking Generate/Shuffle (`regenerate`) returns to `'auto'` mode or advances `variant`
 *   immediately; when all text fields are empty, `regenerate` assigns `variant = 1` on the
 *   empty text key so `emptySeedName` stays active until the user types.
 * - `resolveForSubmit` uploads the rendered 320px PNG lazily with `meta: { errorToast: false }`,
 *   rethrows upload errors so the calling form owns error UI, falls back silently to
 *   `toManualIconPayload(manualIcon)` if generation/canvas is unavailable, deduplicates
 *   concurrent in-flight uploads by request key, and caches the uploaded `fileId` so retrying
 *   a failed parent submit reuses the same uploaded file.
 */
export function useAutoAvatar<TManual extends IconPickerInputValue | undefined>({
  defaultAuto,
  initialIcon,
  name,
  role,
  description,
  fileName = 'agent-avatar.png',
  emptySeedName = 'agent',
  debounceMs = DEFAULT_DEBOUNCE_MS,
}: UseAutoAvatarOptions<TManual>) {
  const canAutoGenerate = !DISABLE_UPLOAD_IMAGE_AS_ICON
  const [mode, setMode] = useState<'auto' | 'manual'>(() =>
    defaultAuto && canAutoGenerate ? 'auto' : 'manual',
  )
  const [manualIcon, setManualIcon] = useState<TManual>(initialIcon)
  const [hasManualSelection, setHasManualSelection] = useState(false)

  const trimmedName = name.trim()
  const combinedDesc = buildAvatarDesc({ role, description })
  const textKey = `${trimmedName}\0${combinedDesc}`
  const debouncedTextKey = useDebouncedValue(textKey, debounceMs)

  // Keep variant scoped to its text key so editing text returns to canonical variant 0
  // once debounce settles, without resetting state inside an Effect.
  const [variantState, setVariantState] = useState<{ forTextKey: string; variant: number }>({
    forTextKey: textKey,
    variant: 0,
  })
  const [immediateForTextKey, setImmediateForTextKey] = useState<string | null>(null)
  const [retryCount, setRetryCount] = useState(0)

  const hasCurrentText = Boolean(trimmedName || combinedDesc)
  const currentVariant = variantState.forTextKey === textKey ? variantState.variant : 0
  const hasCurrentSeed = hasCurrentText || currentVariant > 0
  const isImmediate = immediateForTextKey === textKey

  // Typing uses the debounced text key; explicit regenerate clicks apply immediately using current text.
  const activeTextKey = isImmediate ? textKey : debouncedTextKey
  const activeVariant = variantState.forTextKey === activeTextKey ? variantState.variant : 0
  const [activeName = '', activeDesc = ''] = activeTextKey.split('\0')
  const hasActiveText = Boolean(activeName || activeDesc)
  const shouldGenerate =
    canAutoGenerate && mode === 'auto' && hasCurrentSeed && (hasActiveText || activeVariant > 0)
  const seedName = activeName || activeDesc || emptySeedName
  const targetRequestKey = shouldGenerate
    ? makeRequestKey(seedName, activeDesc, activeVariant)
    : null

  const [settled, setSettled] = useState<SettledGeneration | null>(null)
  const [lastPreview, setLastPreview] = useState<GeneratedAvatarPreview | null>(null)

  // Clear stale previews across cleared-text or manual-mode transitions so typing later
  // does not flash an older auto-generated avatar before the new one finishes.
  const shouldKeepPreview = canAutoGenerate && mode === 'auto' && hasCurrentSeed
  const [prevShouldKeepPreview, setPrevShouldKeepPreview] = useState(shouldKeepPreview)
  if (shouldKeepPreview !== prevShouldKeepPreview) {
    setPrevShouldKeepPreview(shouldKeepPreview)
    if (!shouldKeepPreview) {
      if (lastPreview !== null) setLastPreview(null)
      if (settled !== null) setSettled(null)
    }
  }

  const mountedRef = useRef(true)
  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
    }
  }, [])

  const uploadedCacheRef = useRef<{ requestKey: string; fileId: string } | null>(null)
  const inFlightResolveRef = useRef<{
    requestKey: string
    promise: Promise<ResolvedAutoAvatarPayload>
  } | null>(null)
  const consumedRetryRef = useRef(0)
  const [isPreparingSubmit, setIsPreparingSubmit] = useState(false)

  const { mutateAsync: uploadAvatarFile } = useMutation(
    consoleQuery.files.upload.post.mutationOptions({
      meta: { errorToast: false },
    }),
  )

  useEffect(() => {
    if (!targetRequestKey) return
    let cancelled = false
    const shouldRetry = retryCount > consumedRetryRef.current

    void (async () => {
      const generator = await getAutoAvatarGenerator({ retryOnFailure: shouldRetry })
      if (cancelled) return
      consumedRetryRef.current = retryCount
      if (!generator) {
        setSettled({ requestKey: targetRequestKey, preview: null })
        return
      }
      try {
        const avatar = await generator.generate(seedName, {
          desc: activeDesc,
          variant: activeVariant,
        })
        if (cancelled) return
        const previewUrl = renderAutoAvatarDataUrl(avatar)
        const preview = previewUrl ? { requestKey: targetRequestKey, avatar, previewUrl } : null
        if (preview) setLastPreview(preview)
        setSettled({ requestKey: targetRequestKey, preview })
      } catch {
        if (!cancelled) setSettled({ requestKey: targetRequestKey, preview: null })
      }
    })()

    return () => {
      cancelled = true
    }
  }, [targetRequestKey, seedName, activeDesc, activeVariant, retryCount])

  const activePreview =
    targetRequestKey === null
      ? null
      : settled?.requestKey === targetRequestKey
        ? settled.preview
        : lastPreview

  const displayIcon: IconPickerInputValue | undefined = activePreview
    ? { type: 'link', url: activePreview.previewUrl }
    : manualIcon

  const isGenerating = Boolean(targetRequestKey && settled?.requestKey !== targetRequestKey)

  const selectManualIcon = useCallback((nextIcon: IconPickerValue) => {
    setMode('manual')
    setManualIcon(nextIcon as TManual)
    setHasManualSelection(true)
  }, [])

  const regenerate = useCallback(() => {
    if (!canAutoGenerate) return
    setImmediateForTextKey(textKey)
    setRetryCount((count) => count + 1)
    if (mode === 'manual') {
      setMode('auto')
      setVariantState({
        forTextKey: textKey,
        // Empty text uses variant 1 so `hasCurrentSeed` stays active with `emptySeedName`.
        variant: hasCurrentText ? 0 : 1,
      })
      return
    }
    setVariantState((current) => ({
      forTextKey: textKey,
      variant: current.forTextKey === textKey ? current.variant + 1 : 1,
    }))
  }, [canAutoGenerate, hasCurrentText, mode, textKey])

  const resolveForSubmit = useCallback(
    async (submitText?: {
      name: string
      role?: string
      description?: string
    }): Promise<ResolvedAutoAvatarPayload> => {
      if (!canAutoGenerate || mode === 'manual') {
        return toManualIconPayload(manualIcon)
      }

      const finalName = (submitText?.name ?? name).trim()
      const finalDesc = buildAvatarDesc({
        role: submitText?.role ?? role,
        description: submitText?.description ?? description,
      })
      const finalSeedName = finalName || finalDesc || emptySeedName
      const finalVariant =
        variantState.forTextKey === `${finalName}\0${finalDesc}` ? variantState.variant : 0
      const finalKey = makeRequestKey(finalSeedName, finalDesc, finalVariant)

      if (uploadedCacheRef.current?.requestKey === finalKey) {
        return {
          icon_type: 'image',
          icon: uploadedCacheRef.current.fileId,
          icon_background: undefined,
        }
      }

      if (inFlightResolveRef.current?.requestKey === finalKey) {
        return inFlightResolveRef.current.promise
      }

      setIsPreparingSubmit(true)
      const promise = (async (): Promise<ResolvedAutoAvatarPayload> => {
        let avatar: AutoAvatarResult | null =
          lastPreview?.requestKey === finalKey ? lastPreview.avatar : null

        if (!avatar) {
          const generator = await getAutoAvatarGenerator()
          if (!generator) return toManualIconPayload(manualIcon)
          avatar = await generator.generate(finalSeedName, {
            desc: finalDesc,
            variant: finalVariant,
          })
        }

        const pngFile = await renderAutoAvatarPngFile(avatar, fileName)
        if (!pngFile) return toManualIconPayload(manualIcon)

        const uploaded = await uploadAvatarFile({
          body: { file: pngFile },
        })
        uploadedCacheRef.current = {
          requestKey: finalKey,
          fileId: uploaded.id,
        }
        return {
          icon_type: 'image',
          icon: uploaded.id,
          icon_background: undefined,
        }
      })()

      inFlightResolveRef.current = { requestKey: finalKey, promise }
      return await runWithCleanup(
        async () => {
          return await promise
        },
        () => {
          if (inFlightResolveRef.current?.promise === promise) {
            inFlightResolveRef.current = null
            if (mountedRef.current) setIsPreparingSubmit(false)
          }
        },
      )
    },
    [
      canAutoGenerate,
      description,
      emptySeedName,
      fileName,
      lastPreview,
      manualIcon,
      mode,
      name,
      role,
      uploadAvatarFile,
      variantState,
    ],
  )

  return {
    canAutoGenerate,
    mode,
    isAutoActive: canAutoGenerate && mode === 'auto' && Boolean(activePreview || isGenerating),
    isGenerating,
    isUploading: isPreparingSubmit,
    hasManualSelection,
    manualIcon,
    displayIcon,
    selectManualIcon,
    regenerate,
    resolveForSubmit,
  }
}
