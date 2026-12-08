import { readFileSync } from 'node:fs'
import { dirname, extname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { parse as parseJavaScript } from '@babel/parser'
import { parse as parseView } from '@vue/compiler-sfc'

const sourceRoot = fileURLToPath(new URL('../', import.meta.url))

/**
 * Read the shipped view and its imported business domains. Domain text remains
 * unchanged, including context qualifiers; appending it as an HTML comment keeps
 * compiler-sfc checks targeted at the real view's setup and template.
 */
export function readPageContractSource(url) {
  const filename = fileURLToPath(url)
  const view = readFileSync(filename, 'utf8')
  if (extname(filename) !== '.vue') return view

  const visited = new Set()
  const domains = []
  function visit(source, parentFilename) {
    for (const match of source.matchAll(/\bfrom\s+['"]([^'"]+)['"]/g)) {
      const importPath = match[1]
      const importedDomain = importPath.startsWith('@/composables/')
        ? resolve(sourceRoot, importPath.slice(2))
        : parentFilename.includes('composables') && importPath.startsWith('.')
          ? resolve(dirname(parentFilename), importPath)
          : null
      if (!importedDomain) continue
      const domainFilename = extname(importedDomain) ? importedDomain : `${importedDomain}.js`
      if (visited.has(domainFilename)) continue
      visited.add(domainFilename)
      const domain = readFileSync(domainFilename, 'utf8')
      domains.push(`<!-- Business contract source: ${domainFilename}\n${domain}\n-->`)
      visit(domain, domainFilename)
    }
  }
  visit(view, filename)
  return [view, ...domains].join('\n')
}

/** Return an actual AST declaration/statement rather than an adjacent-file slice. */
export function contractDeclaration(source, marker) {
  const modules = Array.from(source.matchAll(/<!-- Business contract source: [^\n]+\n([\s\S]*?)\n-->/g), match => match[1])
  if (source.trimStart().startsWith('<')) {
    const { descriptor } = parseView(source)
    modules.unshift(descriptor.scriptSetup?.content || descriptor.script?.content || '')
  } else modules.unshift(source)
  for (const module of modules) {
    if (!module.includes(marker)) continue
    let found
    function visit(node) {
      if (!node || found || typeof node !== 'object') return
      if (node.start != null && module.slice(node.start, node.end).startsWith(marker)) {
        found = module.slice(node.start, node.end)
        return
      }
      for (const [key, value] of Object.entries(node)) {
        if (['loc', 'leadingComments', 'trailingComments', 'innerComments'].includes(key)) continue
        if (Array.isArray(value)) value.forEach(visit)
        else if (value && typeof value === 'object') visit(value)
      }
    }
    visit(parseJavaScript(module, { sourceType: 'module' }).program)
    if (found) return found
  }
  throw new Error(`Missing business declaration: ${marker}`)
}
