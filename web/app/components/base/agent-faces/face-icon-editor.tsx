import type { Ref } from 'react'
import type { AgentFaceEntry, AgentFaceId } from './faces'
import type { FacePaletteId, FacePalettePair, FaceSurface, FaceSurfaceId } from './palette'
import type { FaceIconDraft } from './selection'
import { cn } from '@langgenius/dify-ui/cn'
import { RadioGroup, RadioItem } from '@langgenius/dify-ui/radio-group'
import { useId, useImperativeHandle, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { AgentFaceArt } from './art'
import { formatAgentFaceIcon, getAgentFaceById, parseAgentFaceIcon } from './faces'
import {
  DEFAULT_FACE_SURFACE,
  FACE_INK,
  FACE_PALETTES,
  FACE_SURFACES,
  faceSurfaceVars,
  formatFaceSurfaceBackground,
  resolveFacePalette,
  resolveFaceStyle,
  resolveFaceSurface,
} from './palette'
import { getCuratedAgentFaces, pickAntiCollisionAgentFace } from './selection'

export type FaceIconEditorActions = {
  /** Shuffles to an unused face with a different accent and gray surface, pinning slot 0. */
  shuffle: () => void
}

type FaceStyleOverride = {
  readonly paletteId?: FacePaletteId
  readonly surfaceId?: FaceSurfaceId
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
  const parsedSelected = parseAgentFaceIcon(value.icon)!
  const selectedFace = parsedSelected.face
  const { palette: activePalette, surface: activeSurface } = resolveFaceStyle(
    selectedFace.defaultPalette,
    parsedSelected.palette,
    value.background,
  )

  // Session-stable slot anchor so clicking between gallery tiles never shifts the 4×5 grid.
  const [pinnedFaceId, setPinnedFaceId] = useState<AgentFaceId>(() => selectedFace.id)
  // Per-face style overrides chosen during this mounted session so comparing faces keeps edits.
  const [styleByFaceId, setStyleByFaceId] = useState<FaceStyles>(() => ({
    [selectedFace.id]: {
      paletteId: activePalette.id,
      surfaceId: resolveFaceSurface(value.background)?.id,
    },
  }))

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
        [next.face.id]: { paletteId: next.paletteId, surfaceId: next.surfaceId },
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

  const resolveTileStyle = (
    face: AgentFaceEntry,
  ): { palette: FacePalettePair; surface: FaceSurface } => {
    const override = styleByFaceId[face.id]
    return {
      palette: resolveFacePalette(override?.paletteId) ?? face.defaultPalette,
      surface: resolveFaceSurface(override?.surfaceId) ?? DEFAULT_FACE_SURFACE,
    }
  }

  const handleFaceChange = (nextFaceId: AgentFaceId) => {
    const nextFace = getAgentFaceById(nextFaceId)
    if (!nextFace) return
    const { palette, surface } = resolveTileStyle(nextFace)
    onValueChange({
      icon: formatAgentFaceIcon(nextFace.id, palette.id),
      background: formatFaceSurfaceBackground(surface.id),
    })
  }

  const handlePaletteChange = (paletteId: FacePaletteId) => {
    setStyleByFaceId((current) => ({
      ...current,
      [selectedFace.id]: { paletteId, surfaceId: activeSurface.id },
    }))
    onValueChange({
      icon: formatAgentFaceIcon(selectedFace.id, paletteId),
      background: formatFaceSurfaceBackground(activeSurface.id),
    })
  }

  const handleSurfaceChange = (surfaceId: FaceSurfaceId) => {
    setStyleByFaceId((current) => ({
      ...current,
      [selectedFace.id]: { paletteId: activePalette.id, surfaceId },
    }))
    onValueChange({
      icon: formatAgentFaceIcon(selectedFace.id, activePalette.id),
      background: formatFaceSurfaceBackground(surfaceId),
    })
  }

  const formatAccessibleName = (
    face: AgentFaceEntry,
    palette: FacePalettePair,
    surface: FaceSurface,
  ) =>
    [
      t(($) => $[`iconPicker.agentFace.eyes.${face.attrs.eyes}`], { ns: 'app' }),
      t(($) => $[`iconPicker.agentFace.top.${face.attrs.top}`], { ns: 'app' }),
      t(($) => $[palette.colorKey], { ns: 'app' }),
      t(($) => $[surface.labelKey], { ns: 'app' }),
    ].join(', ')

  const selectedAccessibleName = formatAccessibleName(selectedFace, activePalette, activeSurface)

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <output className="sr-only" aria-live="polite" aria-atomic="true">
        {t(($) => $['iconPicker.agentFace.currentFace'], {
          ns: 'app',
          face: selectedAccessibleName,
        })}
      </output>

      <div className="min-h-0 flex-1 scroll-py-1 overflow-y-auto px-3 py-1">
        <RadioGroup<AgentFaceId>
          aria-label={t(($) => $['iconPicker.agentFace.chooseFace'], { ns: 'app' })}
          value={selectedFace.id}
          onValueChange={handleFaceChange}
          className="grid grid-cols-4 content-start justify-items-center gap-1"
        >
          {orderedFaces.map((face) => {
            const isSelected = selectedFace.id === face.id
            const { palette, surface } = isSelected
              ? { palette: activePalette, surface: activeSurface }
              : resolveTileStyle(face)
            return (
              <RadioItem<AgentFaceId>
                key={face.id}
                ref={isSelected ? firstItemRef : undefined}
                value={face.id}
                aria-label={formatAccessibleName(face, palette, surface)}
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
                    palette={palette}
                    background={surface.light}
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
        <RadioGroup<FacePaletteId>
          aria-labelledby={accentLabelId}
          value={activePalette.id}
          onValueChange={handlePaletteChange}
          className="grid grid-cols-[repeat(8,1.75rem)] justify-items-center gap-0.5"
        >
          {FACE_PALETTES.map((pair) => (
            <RadioItem<FacePaletteId>
              key={pair.id}
              value={pair.id}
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
