import type { RunnerTestCase, TestContext } from 'vitest'
import { recordArtifact } from 'vitest'
import { page, server } from 'vitest/browser'

const capturedAttemptsByTask = new WeakMap<RunnerTestCase, Set<string>>()

function normalizeSlashes(value: string): string {
  return value.replaceAll('\\', '/')
}

function getThemeDirectory(projectName: string | undefined): string {
  const baseName = projectName?.replace(/\s*\([^)]*\)$/, '').trim()
  if (baseName === 'storybook-dark') return 'storybook-dark'
  if (!baseName || baseName === 'storybook' || baseName.startsWith('storybook:')) {
    return 'storybook'
  }
  return baseName.replaceAll(/[^\w.-]+/g, '-').replace(/^-+|-+$/g, '')
}

function getPackageRelativeStoryPath(filepath: string, root: string): string {
  const normalizedFile = normalizeSlashes(filepath)
  const normalizedRoot = normalizeSlashes(root).replace(/\/+$/, '')

  if (normalizedRoot && normalizedFile.startsWith(`${normalizedRoot}/`)) {
    return normalizedFile.slice(normalizedRoot.length + 1)
  }

  return normalizedFile.replace(/^[a-z]:/i, '').replace(/^\/+/, '')
}

function getFailureScreenshotFilename(
  task: RunnerTestCase,
  retry: number,
  repeats: number,
): string {
  const baseName = (task.fullTestName || task.name).replaceAll(/\W/g, '-')
  const retryAllowed = typeof task.retry === 'number' ? task.retry : (task.retry?.count ?? 0)

  if (!retryAllowed && !task.repeats) {
    return `${baseName}.png`
  }

  return `${baseName}-${repeats}-${retry}.png`
}

/**
 * Capture and attach a Storybook failure screenshot scoped by theme project and
 * package-relative story path so stories in `index.stories.tsx` or across themes never collide.
 */
export async function captureStoryFailureScreenshot(context: TestContext): Promise<void> {
  if (document.body.clientHeight <= 0) return

  const { task } = context
  const retry = task.result?.retryCount ?? 0
  const repeats = task.result?.repeatCount ?? 0
  const attemptKey = `${retry}:${repeats}`

  let capturedAttempts = capturedAttemptsByTask.get(task)
  if (capturedAttempts?.has(attemptKey)) return

  if (!capturedAttempts) {
    capturedAttempts = new Set()
    capturedAttemptsByTask.set(task, capturedAttempts)
  }
  capturedAttempts.add(attemptKey)

  const attachmentsDir = normalizeSlashes(server.config.attachmentsDir).replace(/\/+$/, '')
  const themeDir = getThemeDirectory(server.config.name)
  const relativeStoryPath = getPackageRelativeStoryPath(task.file.filepath, server.config.root)
  const filename = getFailureScreenshotFilename(task, retry, repeats)
  const targetPath = `${attachmentsDir}/failure-screenshots/${themeDir}/${relativeStoryPath}/${filename}`

  try {
    const screenshotPath = await page.screenshot({
      path: targetPath,
      timeout: server.config.browser.providerOptions?.actionTimeout ?? 5_000,
    })

    await recordArtifact(task, {
      type: 'internal:failureScreenshot',
      attachments: [
        {
          contentType: 'image/png',
          path: screenshotPath,
          originalPath: screenshotPath,
        },
      ],
      retryIndex: retry,
      repeatIndex: repeats,
    })
  } catch (error) {
    console.error('[vitest] Failed to capture story failure screenshot', error)
  }
}
