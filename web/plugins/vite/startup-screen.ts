import type { Plugin } from 'vite'
import fs from 'node:fs'
import path from 'node:path'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { runnerImport } from 'vite'

type StartupScreenModule = typeof import('../../app/components/base/startup-screen/index.tsx')

const COMPONENT_PATH = 'app/components/base/startup-screen/index.tsx'
const STYLES_URL = new URL(
  '../../app/components/base/startup-screen/startup-screen.css',
  import.meta.url,
)
const MARKUP_PLACEHOLDER = '<!-- startup-screen -->'
const STYLES_PLACEHOLDER = '/* startup-screen.css */'

/** The app cannot translate anything when its own files fail to load. */
function readErrorMessages(localesDir: string, locales: string[]) {
  const read = (locale: string, namespace: string): Record<string, string> =>
    JSON.parse(fs.readFileSync(path.join(localesDir, locale, `${namespace}.json`), 'utf8'))
  return Object.fromEntries(
    locales.map((locale) => [
      locale,
      [
        read(locale, 'request-errors')['generic.network'],
        read(locale, 'common')['operation.retry'],
      ],
    ]),
  )
}

/** Renders the `StartupScreen` component into `index.html`, where it needs no script to show. */
export function startupScreenPlugin(projectRoot: string, locales: string[]): Plugin {
  return {
    name: 'dify-startup-screen',
    transformIndexHtml: {
      order: 'pre',
      async handler(html) {
        const { module } = await runnerImport<StartupScreenModule>(
          path.join(projectRoot, COMPONENT_PATH),
          { configFile: false, root: projectRoot, logLevel: 'error' },
        )
        const markup = renderToStaticMarkup(createElement(module.StartupScreen))
        const styles = fs.readFileSync(STYLES_URL, 'utf8')
        const messages = JSON.stringify(
          readErrorMessages(path.join(projectRoot, 'i18n/locales'), locales),
        ).replaceAll('<', '\\u003c')
        for (const placeholder of [MARKUP_PLACEHOLDER, STYLES_PLACEHOLDER]) {
          if (!html.includes(placeholder))
            throw new Error(`index.html has no "${placeholder}" to put the startup screen in`)
        }
        return html
          .replace(STYLES_PLACEHOLDER, () => styles)
          .replace(
            MARKUP_PLACEHOLDER,
            () =>
              `${markup}\n    <script type="application/json" id="startup-messages">${messages}</script>`,
          )
      },
    },
  }
}
