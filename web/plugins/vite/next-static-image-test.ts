import type { Plugin } from 'vite'
import path from 'node:path'
import { normalizeViteModuleId } from './utils.ts'

type StaticImagePluginOptions = {
  projectRoot: string
  isTest?: boolean
}

const STATIC_ASSET_RE = /\.(?:svg|png|jpe?g|gif|webp)$/i
const EXCLUDED_QUERY_RE = /[?&](?:raw|url)\b/

export const nextStaticImageTestPlugin = ({
  projectRoot,
  isTest = true,
}: StaticImagePluginOptions): Plugin => {
  return {
    name: 'dify-static-image',
    enforce: 'pre',
    load(id) {
      if (EXCLUDED_QUERY_RE.test(id)) return null

      const cleanId = normalizeViteModuleId(id)
      if (!cleanId.startsWith(projectRoot) || !STATIC_ASSET_RE.test(cleanId)) return null

      if (isTest) {
        const relativePath = path.relative(projectRoot, cleanId).split(path.sep).join('/')
        const src = `/__static__/${relativePath}`
        return `export default { src: ${JSON.stringify(src)}, toString() { return ${JSON.stringify(src)} } }\n`
      }

      const urlId = `${cleanId}?url`
      return `import assetUrl from ${JSON.stringify(urlId)}\nexport default { src: assetUrl, toString() { return assetUrl } }\n`
    },
  }
}
