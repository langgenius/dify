import type { RenderedSurface, Surface } from './render.ts'

/**
 * The name of an export in the file with every type of a surface. Editors offer to import only names
 * that are identifiers, so they suggest the public modules and never this file.
 */
export const internalName = (name: string) => `'#${name}'`

/**
 * Declares every module of a surface under its public specifier. TypeScript prefers these ambient
 * modules to the file that `package.json` names for all of them, so each offers only its own names.
 */
export function renderDeclarations(
  surface: Surface,
  { exports }: Pick<RenderedSurface, 'exports'>,
) {
  const directory = surface.startsWith('enterprise') ? surface : `api/${surface}`
  return Object.entries(exports)
    .map(([module, { names, declarations }]) => {
      const body = [
        names.length
          ? `export { ${names
              .map((name) => `${internalName(name)} as ${name}`)
              .join(', ')} } from '#surfaces/${surface}'`
          : 'export {}',
        ...(declarations
          ? [`import type * as surface from '#surfaces/${surface}'`, declarations]
          : []),
      ]
      return `declare module '@dify/contracts/${directory}/${module}' {\n${body.join('\n')}\n}\n`
    })
    .join('')
}
