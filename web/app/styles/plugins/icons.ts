/*
 * Pre-bound icons plugin used by `web/`. Combines Iconify's logos and
 * remix icon packs with the project's custom public and vendor icons.
 * Wired into Tailwind v4 via `@plugin './plugins/icons.ts';` in tailwind-core.css.
 * The CommonJS entry gives getIconCollections a filesystem path when linting
 * runs from a temporary working directory.
 */
import { readdirSync } from 'node:fs'
import { createRequire } from 'node:module'
import path from 'node:path'
import { icons as customPublicIcons } from '@dify/iconify-collections/custom-public'
import { icons as customVenderIcons } from '@dify/iconify-collections/custom-vender'
import plugin from 'tailwindcss/plugin'

const require = createRequire(import.meta.url)
const { getIconCollections, iconsPlugin } =
  require('@egoist/tailwindcss-icons') as typeof import('@egoist/tailwindcss-icons')

const extraProperties = {
  width: '1rem',
  height: '1rem',
  display: 'block',
  'forced-color-adjust': 'none',
}

/**
 * Every page downloads the stylesheet, so multi-color icons above this size stay separate files. The
 * browser requests one only when an element with its class is rendered.
 */
const MAX_INLINE_LENGTH = 2048

const assetsDir = path.resolve(
  path.dirname(require.resolve('@dify/iconify-collections/custom-public/icons.json')),
  '../assets/public',
)
/** `tracing/weave-icon.svg` is the source of the icon `tracing-weave-icon`. */
const sourceFiles = new Map(
  readdirSync(assetsDir, { recursive: true, encoding: 'utf8' })
    .filter((file) => file.endsWith('.svg'))
    .map((file) => file.replaceAll(path.sep, '/'))
    .map((file) => [file.slice(0, -'.svg'.length).replaceAll('/', '-').toLowerCase(), file]),
)

const inlineIcons: typeof customPublicIcons.icons = {}
const fileIcons: Record<string, Record<string, string>> = {}
for (const [name, icon] of Object.entries(customPublicIcons.icons)) {
  const file = sourceFiles.get(name)
  // Icons with `currentColor` are masks that take the text color.
  if (!file || icon.body.length <= MAX_INLINE_LENGTH || icon.body.includes('currentColor')) {
    inlineIcons[name] = icon
    continue
  }
  fileIcons[`custom-public-${name}`] = {
    // `no-inline` keeps Vite from turning small files back into data URIs.
    'background-image': `url("@dify/iconify-collections/assets/public/${file}?no-inline")`,
    'background-repeat': 'no-repeat',
    'background-size': '100% 100%',
    ...extraProperties,
  }
}

const inlineIconsPlugin = iconsPlugin({
  collections: {
    ...getIconCollections(['logos', 'ri']),
    'custom-public': { ...customPublicIcons, icons: inlineIcons },
    'custom-vender': customVenderIcons,
  },
  extraProperties,
})

export default plugin((api) => {
  inlineIconsPlugin.handler(api)
  api.matchComponents(
    { i: (name) => fileIcons[name] ?? {} },
    { values: Object.fromEntries(Object.keys(fileIcons).map((name) => [name, name])) },
  )
})
