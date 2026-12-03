import type { ApiAttribute, ApiPart, ApiProp } from '../../data/api-reference'
import { markdownTable } from 'fumadocs-core/mdx-plugins/stringifier'
import { richTextToMarkdown } from '../rich-text'

function code(text: string) {
  return text.includes('`') ? `\`\` ${text} \`\`` : `\`${text}\``
}

function cell(markdown: string) {
  return markdown.replaceAll('|', '\\|') || '—'
}

function propsTable(props: ApiProp[]) {
  return markdownTable([
    ['Prop', 'Type', 'Default', 'Description'],
    ...props.map((prop) =>
      [
        code(`${prop.name}${prop.required ? '' : '?'}`),
        code(prop.type),
        prop.default ? code(prop.default) : '',
        `${prop.deprecated ? '**Deprecated.** ' : ''}${richTextToMarkdown(prop.description, ' ')}`,
      ].map(cell),
    ),
  ])
}

function attributesTable(header: string, attributes: ApiAttribute[], withType: boolean) {
  return markdownTable([
    withType ? [header, 'Type', 'Description'] : [header, 'Description'],
    ...attributes.map((attribute) =>
      [
        code(attribute.name),
        ...(withType ? [attribute.type ? code(attribute.type) : ''] : []),
        richTextToMarkdown(attribute.description, ' '),
      ].map(cell),
    ),
  ])
}

function apiPartToMarkdown(part: ApiPart) {
  const blocks = [`### ${part.name}`]
  if (part.description.length > 0) blocks.push(richTextToMarkdown(part.description))
  if (part.props.length > 0) blocks.push('**Props**', propsTable(part.props))
  if (part.combinations.length > 0) {
    blocks.push(
      'Valid prop combinations:',
      part.combinations
        .map(
          (combination) =>
            `- ${combination.props
              .map((prop) => code(`${prop.name}${prop.required ? '' : '?'}: ${prop.type}`))
              .join(', ')}`,
        )
        .join('\n'),
    )
  }
  if (part.inherited) {
    blocks.push(
      `Inherits ${part.inherited.props.map((prop) => code(prop.name)).join(', ')} from [Base UI ${part.inherited.part}](${part.inherited.url}).`,
    )
  }
  if (part.props.length === 0 && !part.inherited)
    blocks.push('Accepts the props of the element it renders.')
  if (part.dataAttributes.length > 0)
    blocks.push('**Data attributes**', attributesTable('Attribute', part.dataAttributes, false))
  if (part.cssVariables.length > 0)
    blocks.push('**CSS variables**', attributesTable('Variable', part.cssVariables, true))
  return blocks.join('\n\n')
}

function apiReferenceToMarkdown(parts: ApiPart[]) {
  return parts.map(apiPartToMarkdown).join('\n\n')
}

export { apiReferenceToMarkdown }
