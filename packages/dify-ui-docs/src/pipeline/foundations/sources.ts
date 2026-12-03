import fs from 'node:fs'
import path from 'node:path'
import { difyUiSourceRoot } from '../api/dify-ui'

type FoundationSources = {
  theme: string
  light: string
  dark: string
  styles: string
  utilities: string
}

const sourceFiles = {
  theme: 'themes/theme.css',
  light: 'themes/light.css',
  dark: 'themes/dark.css',
  styles: 'styles/styles.css',
  utilities: 'styles/utilities.css',
} as const satisfies Record<keyof FoundationSources, string>

function readFoundationSources(): FoundationSources {
  const read = (file: string) => fs.readFileSync(path.join(difyUiSourceRoot, file), 'utf8')
  return {
    theme: read(sourceFiles.theme),
    light: read(sourceFiles.light),
    dark: read(sourceFiles.dark),
    styles: read(sourceFiles.styles),
    utilities: read(sourceFiles.utilities),
  }
}

export { readFoundationSources, sourceFiles }

export type { FoundationSources }
