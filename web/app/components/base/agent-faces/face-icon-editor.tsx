import type { Ref } from 'react'
import type { AgentFaceEntry, AgentFaceIcon, AgentFaceId } from './faces'
import type { FaceBackgroundToken, FacePaletteAccent, FaceSurfaceId } from './palette'
import type { FaceIconDraft } from './selection'
import { cn } from '@langgenius/dify-ui/cn'
import { RadioGroup, RadioItem } from '@langgenius/dify-ui/radio-group'
import { useId, useImperativeHandle, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { AgentFaceArt } from './art'
import { formatAgentFaceIcon, getAgentFaceByIcon, getAgentFaceById } from './faces'
import {
  DEFAULT_FACE_SURFACE,
  FACE_INK,
  FACE_PALETTES,
  FACE_SURFACES,
  faceSurfaceVars,
  formatFaceBackground,
  parseFaceBackground,
  resolveFaceStyle,
} from './palette'
import { getCuratedAgentFaces, pickAntiCollisionAgentFace } from './selection'

export type FaceIconEditorActions = {
  /** Shuffles to an unused face with a different accent and gray surface, pinning slot 0. */
  shuffle: () => void
}

type FaceStyleOverride = {
  readonly accent?: FacePaletteAccent
  readonly surface?: FaceSurfaceId
}

type FaceStyles = Readonly<Partial<Record<AgentFaceId, FaceStyleOverride>>>

type FaceIconEditorProps = {
  value: FaceIconDraft
  onValueChange: (value: FaceIconDraft) => void
  /** Faces to avoid when shuffling via `actionsRef.current.shuffle()`. */
  usedFaceIds?: readonly AgentFaceId[]
  actionsRef?: Ref<FaceIconEditorActions>
  firstItemRef?: Ref<HTMLElement>
}

export function FaceIconEditor({
  value,
  onValueChange,
  usedFaceIds,
  actionsRef,
  firstItemRef,
}: FaceIconEditorProps) {
  const { t } = useTranslation(['app'])
  const accentLabelId = useId()
  const surfaceLabelId = useId()
  const curatedFaces = getCuratedAgentFaces()
  const selectedFace = getAgentFaceByIcon(value.icon)!
  const { palette: activePalette, surface: activeSurface } = resolveFaceStyle(
    selectedFace.defaultPalette,
    value.background,
  )

  // Session-stable slot anchor so clicking between gallery tiles never shifts the 4×5 grid.
  const [pinnedFaceId, setPinnedFaceId] = useState<AgentFaceId>(() => selectedFace.id)
  // Per-face style overrides chosen during this mounted session so comparing faces keeps edits.
  const [styleByFaceId, setStyleByFaceId] = useState<FaceStyles>(() => {
    const stored = parseFaceBackground(value.background)
    return {
      [selectedFace.id]: {
        accent: stored.palette?.accent,
        surface: stored.surface?.id,
      },
    }
  })

  useImperativeHandle(actionsRef, () => ({
    shuffle: () => {
      const next = pickAntiCollisionAgentFace({
        usedFaceIds,
        avoidAccents: [activePalette.accent],
        avoidSurfaceIds: [activeSurface.id],
        current: selectedFace,
      })
      setPinnedFaceId(next.face.id)
      setStyleByFaceId((current) => ({
        ...current,
        [next.face.id]: { accent: next.accent, surface: next.surfaceId },
      }))
      onValueChange({ icon: next.icon, background: next.background })
    },
  }))

  // A pinned face outside the curated set takes the first slot, so the other tiles never move.
  const pinnedFace = getAgentFaceById(pinnedFaceId)
  const orderedFaces =
    pinnedFace && !curatedFaces.includes(pinnedFace)
      ? [pinnedFace, ...curatedFaces.slice(1)]
      : curatedFaces

  const resolveTileBackground = (face: AgentFaceEntry): FaceBackgroundToken => {
    const override = styleByFaceId[face.id]
    return formatFaceBackground(
      override?.accent ?? face.defaultPalette.accent,
      override?.surface ?? DEFAULT_FACE_SURFACE.id,
    )
  }

  const handleFaceChange = (nextIcon: AgentFaceIcon) => {
    const nextFace = getAgentFaceByIcon(nextIcon)
    if (!nextFace) return
    onValueChange({
      icon: formatAgentFaceIcon(nextFace.id),
      background: resolveTileBackground(nextFace),
    })
  }

  const handleAccentChange = (accent: FacePaletteAccent) => {
    setStyleByFaceId((current) => ({
      ...current,
      [selectedFace.id]: { accent, surface: activeSurface.id },
    }))
    onValueChange({
      icon: value.icon,
      background: formatFaceBackground(accent, activeSurface.id),
    })
  }

  const handleSurfaceChange = (surface: FaceSurfaceId) => {
    setStyleByFaceId((current) => ({
      ...current,
      [selectedFace.id]: { accent: activePalette.accent, surface },
    }))
    onValueChange({
      icon: value.icon,
      background: formatFaceBackground(activePalette.accent, surface),
    })
  }

  const formatAccessibleName = (face: AgentFaceEntry, background?: string) => {
    const { palette, surface } = resolveFaceStyle(face.defaultPalette, background)
    return [
      t(($) => $[`iconPicker.agentFace.eyes.${face.attrs.eyes}`], { ns: 'app' }),
      t(($) => $[`iconPicker.agentFace.top.${face.attrs.top}`], { ns: 'app' }),
      t(($) => $[palette.colorKey], { ns: 'app' }),
      t(($) => $[surface.labelKey], { ns: 'app' }),
    ].join(', ')
  }

  const selectedAccessibleName = formatAccessibleName(selectedFace, value.background)

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <output className="sr-only" aria-live="polite" aria-atomic="true">
        {t(($) => $['iconPicker.agentFace.currentFace'], {
          ns: 'app',
          face: selectedAccessibleName,
        })}
      </output>

      <div className="min-h-0 flex-1 scroll-py-1 overflow-y-auto px-3 py-1">
        <RadioGroup<AgentFaceIcon>
          aria-label={t(($) => $['iconPicker.agentFace.chooseFace'], { ns: 'app' })}
          value={value.icon}
          onValueChange={handleFaceChange}
          className="grid grid-cols-4 content-start justify-items-center gap-1"
        >
          {orderedFaces.map((face) => {
            const faceIcon = formatAgentFaceIcon(face.id)
            const isSelected = value.icon === faceIcon
            const tileBackground = isSelected
              ? formatFaceBackground(activePalette.accent, activeSurface.id)
              : resolveTileBackground(face)
            return (
              <RadioItem<AgentFaceIcon>
                key={face.id}
                ref={isSelected ? firstItemRef : undefined}
                value={faceIcon}
                aria-label={formatAccessibleName(face, tileBackground)}
                className={cn(
                  'flex size-12.5 items-center justify-center rounded-full outline-offset-1 outline-state-accent-solid transition-colors duration-150',
                  'focus-visible:outline-2 focus-visible:outline-solid',
                  '[@media(hover:hover)_and_(pointer:fine)]:hover:bg-state-base-hover',
                  'data-checked:ring-[1.5px] data-checked:ring-components-option-card-option-selected-border data-checked:ring-inset',
                )}
              >
                <span className="relative block size-11 overflow-hidden rounded-full border-[0.5px] border-divider-regular">
                  <AgentFaceArt
                    face={face}
                    background={tileBackground}
                    detail="full"
                    shape="circle"
                  />
                </span>
              </RadioItem>
            )
          })}
        </RadioGroup>
      </div>

      <section className="grid shrink-0 grid-cols-[minmax(0,1fr)_auto] items-center gap-x-2 gap-y-1.5 border-t border-divider-subtle bg-components-panel-bg-blur px-3 py-2.5 backdrop-blur-sm">
        <span id={accentLabelId} className="truncate system-xs-medium text-text-tertiary">
          {t(($) => $['iconPicker.agentFace.color'], { ns: 'app' })}
        </span>
        <RadioGroup<FacePaletteAccent>
          aria-labelledby={accentLabelId}
          value={activePalette.accent}
          onValueChange={handleAccentChange}
          className="grid grid-cols-[repeat(8,1.75rem)] justify-items-center gap-0.5"
        >
          {FACE_PALETTES.map((pair) => (
            <RadioItem<FacePaletteAccent>
              key={pair.accent}
              value={pair.accent}
              aria-label={t(($) => $[pair.colorKey], { ns: 'app' })}
              className={cn(
                'flex size-7 items-center justify-center rounded-full outline-offset-1 outline-state-accent-solid transition-colors duration-150',
                'focus-visible:outline-2 focus-visible:outline-solid',
                '[@media(hover:hover)_and_(pointer:fine)]:hover:bg-state-base-hover',
                'data-checked:ring-[1.5px] data-checked:ring-components-option-card-option-selected-border data-checked:ring-inset',
              )}
            >
              <span
                aria-hidden="true"
                className="relative block size-5.5 overflow-hidden rounded-full ring-1 ring-black/10 forced-color-adjust-none ring-inset dark:ring-white/15"
                style={faceSurfaceVars(activeSurface)}
              >
                <svg viewBox="0 0 26 26" className="block size-full" aria-hidden="true">
                  <rect
                    width="26"
                    height="26"
                    className="fill-(--face-surface-light) dark:fill-(--face-surface-dark)"
                  />
                  <rect x="0" y="16" width="26" height="10" fill={pair.layer} />
                  <g fill={FACE_INK} opacity="0.72">
                    <rect x="5" y="18" width="1.5" height="1.5" rx="0.3" />
                    <rect x="10" y="18" width="1.5" height="1.5" rx="0.3" />
                    <rect x="15" y="18" width="1.5" height="1.5" rx="0.3" />
                    <rect x="20" y="18" width="1.5" height="1.5" rx="0.3" />
                    <rect x="7.5" y="21.5" width="1.5" height="1.5" rx="0.3" />
                    <rect x="12.5" y="21.5" width="1.5" height="1.5" rx="0.3" />
                    <rect x="17.5" y="21.5" width="1.5" height="1.5" rx="0.3" />
                  </g>
                  <circle cx="13" cy="9" r="3.6" fill={pair.accent} />
                </svg>
              </span>
            </RadioItem>
          ))}
        </RadioGroup>

        <span id={surfaceLabelId} className="truncate system-xs-medium text-text-tertiary">
          {t(($) => $['iconPicker.agentFace.background'], { ns: 'app' })}
        </span>
        <div className="grid grid-cols-[repeat(8,1.75rem)] items-center justify-items-center gap-0.5">
          <RadioGroup<FaceSurfaceId>
            aria-labelledby={surfaceLabelId}
            value={activeSurface.id}
            onValueChange={handleSurfaceChange}
            className="col-span-5 grid w-full grid-cols-subgrid justify-items-center gap-0.5"
          >
            {FACE_SURFACES.map((surface) => (
              <RadioItem<FaceSurfaceId>
                key={surface.id}
                value={surface.id}
                aria-label={t(($) => $[surface.labelKey], { ns: 'app' })}
                className={cn(
                  'flex size-7 items-center justify-center rounded-full outline-offset-1 outline-state-accent-solid transition-colors duration-150',
                  'focus-visible:outline-2 focus-visible:outline-solid',
                  '[@media(hover:hover)_and_(pointer:fine)]:hover:bg-state-base-hover',
                  'data-checked:ring-[1.5px] data-checked:ring-components-option-card-option-selected-border data-checked:ring-inset',
                )}
              >
                <span
                  aria-hidden="true"
                  className="block size-5.5 rounded-full bg-(--face-surface-light) ring-1 ring-black/14 forced-color-adjust-none ring-inset dark:bg-(--face-surface-dark) dark:ring-white/20"
                  style={faceSurfaceVars(surface)}
                />
              </RadioItem>
            ))}
          </RadioGroup>
          <span
            aria-hidden="true"
            className="col-span-3 max-w-full justify-self-end truncate pe-0.5 system-2xs-regular text-text-tertiary"
          >
            {t(($) => $[activeSurface.labelKey], { ns: 'app' })}
          </span>
        </div>
      </section>
    </div>
  )
}
