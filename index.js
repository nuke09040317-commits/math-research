import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

export const name = 'math-research'
export const inject = ['skills']

const packageDir = fileURLToPath(new URL('.', import.meta.url))

const FALLBACK_DESCRIPTION =
  '面向个人研究者与低算力/有限 Token 预算的 AI 辅助数学研究与数学驱动工程开发工作流，' +
  '附 Lean 4 低内存安全编译、反作弊审计与 Math-to-Code 对拍脚本。'

/** Read a single-line `key: value` frontmatter block; the body keeps everything after it. */
function parseFrontmatter(source) {
  if (!source.startsWith('---')) return { data: {}, body: source }
  const end = source.indexOf('\n---', 3)
  if (end < 0) return { data: {}, body: source }
  const data = {}
  for (const line of source.slice(3, end).split(/\r?\n/)) {
    const match = /^([A-Za-z0-9_-]+):\s*(.*)$/.exec(line)
    if (match) data[match[1]] = match[2].trim().replace(/^(['"])(.*)\1$/, '$2')
  }
  return { data, body: source.slice(end + 4).replace(/^\r?\n/, '') }
}

/**
 * Register the packaged SKILL.md as a runtime skill so the bundle behaves like a
 * bundled skill: the body is in memory, while relative resources resolve against
 * the package directory.
 */
export function apply(ctx) {
  const source = readFileSync(join(packageDir, 'SKILL.md'), 'utf8')
  const { data, body } = parseFrontmatter(source)
  const description =
    typeof data.description === 'string' && data.description !== '>-' && data.description !== '|'
      ? data.description
      : FALLBACK_DESCRIPTION

  ctx.effect(() =>
    ctx.skills.register({
      name: 'math-research',
      description,
      content: body.replace(/^\n+/, ''),
      source: 'runtime',
      path: join(packageDir, 'SKILL.md'),
      resourceBase: { kind: 'directory', path: packageDir },
    }),
  )
}
