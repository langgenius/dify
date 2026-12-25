import { IconButton } from '@langgenius/dify-ui/icon-button'
import {
  Menu,
  MenuContent,
  MenuGroup,
  MenuGroupLabel,
  MenuItem,
  MenuSeparator,
  MenuTrigger,
} from '@langgenius/dify-ui/menu'
import { skipToken, useQuery } from '@tanstack/react-query'
import { toJpeg, toPng, toSvg } from 'html-to-image'
import { useAtomValue } from 'jotai'
import { memo, useCallback, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { getNodesBounds, useReactFlow } from 'reactflow'
import { Lightbox, LightboxContent } from '@/app/components/base/lightbox'
import { editorAppIdAtom } from '@/app/components/workflow/editor-resource/state'
import { useStore } from '@/app/components/workflow/store/workflow'
import { consoleQuery } from '@/service/console'
import { downloadUrl } from '@/utils/download'
import { runWithCleanup } from '@/utils/run-with-cleanup'
import { useNodesReadOnly } from '../hooks/use-workflow'
import TipPopup from './tip-popup'

const transparentPixel =
  'data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7'
const iconTimeoutMs = 3000

async function captureWorkflow(
  viewport: HTMLElement,
  format: 'png' | 'jpeg' | 'svg',
  options?: Parameters<typeof toPng>[1],
) {
  const pending = Array.from(viewport.querySelectorAll('img')).filter((image) => !image.complete)
  if (pending.length) {
    let timer: ReturnType<typeof setTimeout> | undefined
    try {
      await Promise.race([
        Promise.allSettled(
          pending.map((image) => {
            image.loading = 'eager'
            return image.decode()
          }),
        ),
        new Promise<void>((resolve) => {
          timer = setTimeout(resolve, iconTimeoutMs)
        }),
      ])
    } finally {
      clearTimeout(timer)
    }
  }
  const render = { png: toPng, jpeg: toJpeg, svg: toSvg }[format]
  return render(viewport, {
    ...options,
    filter: (node) =>
      !(node instanceof HTMLImageElement) || (node.complete && node.naturalHeight > 0),
    // A cross-origin image can display on the canvas even when its bytes cannot be embedded.
    imagePlaceholder: transparentPixel,
    fetchRequestInit: {
      // Each image gets its own deadline after the workflow DOM has been cloned.
      get signal() {
        return AbortSignal.timeout(iconTimeoutMs)
      },
    },
    includeQueryParams: true,
    onImageErrorHandler: (event) => {
      if (event instanceof Event && event.target instanceof HTMLImageElement)
        event.target.src = transparentPixel
    },
  })
}

const ExportImage = memo(() => {
  const { t } = useTranslation(['workflow'] as const)
  const { nodesReadOnly, getNodesReadOnly } = useNodesReadOnly()
  const reactFlow = useReactFlow()

  const [preview, setPreview] = useState({ src: '', name: '' })
  const [isPreviewOpen, setIsPreviewOpen] = useState(false)
  const knowledgeName = useStore((s) => s.knowledgeName)
  const appId = useAtomValue(editorAppIdAtom)
  const { data: appName } = useQuery(
    consoleQuery.apps.byAppId.get.queryOptions({
      input: appId ? { params: { app_id: appId } } : skipToken,
      select: (app) => app.name,
    }),
  )

  const handleExportImage = useCallback(
    async (type: 'png' | 'jpeg' | 'svg', currentWorkflow = false) => {
      if (!appName && !knowledgeName) return

      if (getNodesReadOnly()) return

      const flowElement = document.querySelector('.react-flow__viewport') as HTMLElement
      if (!flowElement) return

      try {
        let filename = appName || knowledgeName
        let dataUrl

        if (currentWorkflow) {
          const nodes = reactFlow.getNodes()
          const nodesBounds = getNodesBounds(nodes)

          const currentViewport = reactFlow.getViewport()

          const viewportWidth = window.innerWidth
          const viewportHeight = window.innerHeight
          const zoom = Math.min(
            viewportWidth / (nodesBounds.width + 100),
            viewportHeight / (nodesBounds.height + 100),
            1,
          )

          const centerX = nodesBounds.x + nodesBounds.width / 2
          const centerY = nodesBounds.y + nodesBounds.height / 2

          reactFlow.setViewport({
            x: viewportWidth / 2 - centerX * zoom,
            y: viewportHeight / 2 - centerY * zoom,
            zoom,
          })

          dataUrl = await runWithCleanup(
            async () => {
              await new Promise((resolve) => setTimeout(resolve, 300))

              const padding = 50
              const contentWidth = nodesBounds.width + padding * 2
              const contentHeight = nodesBounds.height + padding * 2

              const exportOptions = {
                backgroundColor: '#1a1a1a',
                pixelRatio: 2,
                width: contentWidth,
                height: contentHeight,
                style: {
                  width: `${contentWidth}px`,
                  height: `${contentHeight}px`,
                  transform: `translate(${padding - nodesBounds.x}px, ${padding - nodesBounds.y}px)`,
                  transformOrigin: 'top left',
                },
              }

              return await captureWorkflow(
                flowElement,
                type,
                type === 'svg' ? undefined : exportOptions,
              )
            },
            () => {
              reactFlow.setViewport(currentViewport)
            },
          )
          filename += '-whole-workflow'
        } else {
          dataUrl = await captureWorkflow(flowElement, type)
        }

        const fileName = `${filename}.${type}`

        if (currentWorkflow) {
          setPreview({ src: dataUrl, name: fileName })
          setIsPreviewOpen(true)
        }

        downloadUrl({ url: dataUrl, fileName })
      } catch (error) {
        console.error('Export image failed:', error)
      }
    },
    [getNodesReadOnly, appName, reactFlow, knowledgeName],
  )

  return (
    <>
      <Menu disabled={nodesReadOnly}>
        <TipPopup title={t(($) => $['common.exportImage'], { ns: 'workflow' })}>
          {/* Tooltip also sets data-popup-open; Menu alone sets data-pressed for its open state. */}
          <MenuTrigger
            render={
              <IconButton
                size="lg"
                aria-label={t(($) => $['common.exportImage'], { ns: 'workflow' })}
                focusableWhenDisabled
                className="rounded-md data-pressed:bg-state-base-hover data-pressed:text-text-secondary"
              >
                <span aria-hidden className="i-ri-export-line size-4" />
              </IconButton>
            }
          />
        </TipPopup>
        <MenuContent side="right" className="min-w-45">
          <MenuGroup>
            <MenuGroupLabel>{t(($) => $['common.currentView'], { ns: 'workflow' })}</MenuGroupLabel>
            <MenuItem className="system-md-regular" onClick={() => handleExportImage('png')}>
              {t(($) => $['common.exportPNG'], { ns: 'workflow' })}
            </MenuItem>
            <MenuItem className="system-md-regular" onClick={() => handleExportImage('jpeg')}>
              {t(($) => $['common.exportJPEG'], { ns: 'workflow' })}
            </MenuItem>
            <MenuItem className="system-md-regular" onClick={() => handleExportImage('svg')}>
              {t(($) => $['common.exportSVG'], { ns: 'workflow' })}
            </MenuItem>
          </MenuGroup>
          <MenuSeparator className="mx-2" />

          <MenuGroup>
            <MenuGroupLabel>
              {t(($) => $['common.currentWorkflow'], { ns: 'workflow' })}
            </MenuGroupLabel>
            <MenuItem className="system-md-regular" onClick={() => handleExportImage('png', true)}>
              {t(($) => $['common.exportPNG'], { ns: 'workflow' })}
            </MenuItem>
            <MenuItem className="system-md-regular" onClick={() => handleExportImage('jpeg', true)}>
              {t(($) => $['common.exportJPEG'], { ns: 'workflow' })}
            </MenuItem>
            <MenuItem className="system-md-regular" onClick={() => handleExportImage('svg', true)}>
              {t(($) => $['common.exportSVG'], { ns: 'workflow' })}
            </MenuItem>
          </MenuGroup>
        </MenuContent>
      </Menu>

      <Lightbox
        items={[{ value: 'workflow', ...preview }]}
        open={isPreviewOpen}
        onOpenChange={setIsPreviewOpen}
        onOpenChangeComplete={(open) => {
          if (!open) setPreview({ src: '', name: '' })
        }}
      >
        <LightboxContent />
      </Lightbox>
    </>
  )
})

export { ExportImage }
