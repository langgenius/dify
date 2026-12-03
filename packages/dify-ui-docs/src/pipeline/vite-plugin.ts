import type { Plugin } from 'vite'
import path from 'node:path'
import { navigationEntries } from '../site/navigation'
import { compareNavigation, readContentPages } from './navigation-check'

function docsChecks(): Plugin {
  let isServe = false
  return {
    name: 'dify-ui-docs:checks',
    apply: (_config, { mode }) => mode !== 'test',
    configResolved(config) {
      isServe = config.command === 'serve'
    },
    buildStart() {
      const problems = compareNavigation(
        navigationEntries,
        readContentPages(path.resolve('content')),
      )
      if (problems.length === 0) return
      const message = `[navigation]\n${problems.join('\n')}`
      if (isServe) this.warn(message)
      else this.error(message)
    },
  }
}

export { docsChecks }
