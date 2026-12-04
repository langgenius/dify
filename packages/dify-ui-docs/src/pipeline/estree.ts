import type { Expression, Program } from 'estree-jsx'

type JsonValue = string | number | boolean | null | JsonValue[] | { [key: string]: JsonValue }

function valueToEstree(value: JsonValue): Expression {
  if (Array.isArray(value)) return { type: 'ArrayExpression', elements: value.map(valueToEstree) }
  if (value !== null && typeof value === 'object') {
    return {
      type: 'ObjectExpression',
      properties: Object.entries(value).map(([key, item]) => ({
        type: 'Property',
        kind: 'init',
        method: false,
        shorthand: false,
        computed: false,
        key: { type: 'Literal', value: key },
        value: valueToEstree(item),
      })),
    }
  }
  return { type: 'Literal', value }
}

function expressionProgram(expression: Expression): Program {
  return {
    type: 'Program',
    sourceType: 'module',
    body: [{ type: 'ExpressionStatement', expression }],
  }
}

function constDeclarationProgram(name: string, value: JsonValue): Program {
  return {
    type: 'Program',
    sourceType: 'module',
    body: [
      {
        type: 'VariableDeclaration',
        kind: 'const',
        declarations: [
          {
            type: 'VariableDeclarator',
            id: { type: 'Identifier', name },
            init: valueToEstree(value),
          },
        ],
      },
    ],
  }
}

function namedImportProgram(source: string, imported: string, local: string): Program {
  return {
    type: 'Program',
    sourceType: 'module',
    body: [
      {
        type: 'ImportDeclaration',
        specifiers: [
          {
            type: 'ImportSpecifier',
            imported: { type: 'Identifier', name: imported },
            local: { type: 'Identifier', name: local },
          },
        ],
        source: { type: 'Literal', value: source },
        attributes: [],
      },
    ],
  }
}

export { constDeclarationProgram, expressionProgram, namedImportProgram, valueToEstree }

export type { JsonValue }
