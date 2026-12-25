import type { Plugin } from 'vite'
import path from 'node:path'
import { checkExportDocs, checkNavigation } from './navigation-check'

function docsChecks(): Plugin {
  let isServe = false
  let contentDir = ''
  return {
    name: 'dify-ui-docs:checks',
    apply: (_config, { mode }) => mode !== 'test',
    configResolved(config) {
      isServe = config.command === 'serve'
      contentDir = path.resolve(config.root, 'content')
    },
    buildStart() {
      const problems = [...checkNavigation(contentDir), ...checkExportDocs(contentDir)]
      if (problems.length === 0) return
      const message = `[navigation]\n${problems.join('\n')}`
      if (isServe) this.warn(message)
      else this.error(message)
    },
  }
}

export { docsChecks }
