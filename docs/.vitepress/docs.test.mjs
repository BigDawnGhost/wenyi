import assert from 'node:assert/strict'
import { access, readFile } from 'node:fs/promises'
import { join, posix } from 'node:path'
import { test } from 'node:test'
import { fileURLToPath } from 'node:url'
import { createMarkdownRenderer, resolveConfig } from 'vitepress'

const root = fileURLToPath(new URL('..', import.meta.url))
const config = await resolveConfig(root, 'build')
const markdown = await createMarkdownRenderer(config.srcDir, config.markdown, config.site.base)

assert.ok(
  config.pages.includes('index.md') && config.pages.includes('zh/index.md'),
  'Both documentation homepages must be included in the rendering checks',
)

function sidebarLinks(items) {
  return items.flatMap((item) => [
    ...(item.link ? [item.link] : []),
    ...sidebarLinks(item.items ?? []),
  ])
}

test('the favicon uses the Wenyi emblem under the GitHub Pages base path', async () => {
  const icons = config.site.head.filter(([tag, attributes]) => (
    tag === 'link' && attributes.rel === 'icon'
  ))
  assert.equal(icons.length, 1)
  const [, attributes] = icons[0]
  assert.equal(attributes.type, 'image/png')
  assert.equal(attributes.href, `${config.site.base}wenyi-emblem.png`)
  await access(join(config.vite.publicDir, 'wenyi-emblem.png'))
})

for (const [locale, prefix] of [['root', ''], ['zh', 'zh/']]) {
  test(`${locale}: the homepage has only documentation and repository actions`, async () => {
    const page = `${prefix}index.md`
    const env = { relativePath: page }
    markdown.render(await readFile(join(config.srcDir, page), 'utf8'), env)
    assert.deepEqual(
      env.frontmatter.hero.actions.map((action) => action.link),
      [`/${prefix}guide/`, 'https://github.com/BigDawnGhost/wenyi'],
    )
    assert.equal(env.frontmatter.hero.image.alt, '', 'The background emblem is decorative')
    assert.equal(env.frontmatter.features, undefined)
    assert.equal(env.content.trim(), '')
  })

  test(`${locale}: each topic belongs to one header tab and its sidebar`, () => {
    const { nav, sidebar } = config.site.locales[locale].themeConfig
    // The paths behind each tab: one reader per tab, whatever the kind of page.
    const tabs = [['guide', 'reference'], ['sdk'], ['development']].map((names) => (
      names.map((name) => `/${prefix}${name}/`)
    ))
    const routes = config.pages
      .filter((page) => page.startsWith('zh/') === (locale === 'zh') && page !== `${prefix}index.md`)
      .map((page) => `/${page.replace(/\/index\.md$/, '/').replace(/\.md$/, '')}`)
    assert.deepEqual(nav.map(({ text }) => text), locale === 'zh'
      ? ['应用', 'Python SDK', '参与开发']
      : ['Applications', 'Python SDK', 'Development'])

    for (const [i, sections] of tabs.entries()) {
      const pages = routes.filter((route) => sections.some((path) => route.startsWith(path))).sort()
      for (const section of sections) {
        const links = sidebarLinks(sidebar[section]).filter((link) => link.startsWith('/'))
        assert.deepEqual(links.sort(), pages, `${section} must list every page of its tab`)
        assert.ok(links.includes(nav[i].link), `${nav[i].text} must open a page in its own sidebar`)
      }
    }
    for (const route of routes) {
      const active = nav.filter(({ activeMatch }) => new RegExp(activeMatch).test(route))
      const tab = tabs.findIndex((sections) => sections.some((path) => route.startsWith(path)))
      assert.notEqual(tab, -1, `No tab for ${route}`)
      assert.deepEqual(active, [nav[tab]], `Wrong active tab for ${route}`)
    }
  })
}

test('line breaks in the source leave no space in Chinese text', () => {
  const rendered = (source) => markdown.renderInline(source)
  for (const [source, expected] of [
    ['名字多得列不完，\n有些要读到才知道', '名字多得列不完，有些要读到才知道'],
    ['翻译\n一批', '翻译一批'],
    ['先建\n**术语表**\n再译', '先建<strong>术语表</strong>再译'],
    ['见\n[术语表](#a)', '见<a href="#a">术语表</a>'],
    ['他说\n“你好”', '他说“你好”'],
    ['使用\nPython', '使用\nPython'],
    ['调用\n`add`', '调用\n<code>add</code>'],
    ['如下：\n`add`', '如下：<code>add</code>'],
    ['two\nwords', 'two\nwords'],
    ['quoted “one”\n“two”', 'quoted “one”\n“two”'],
  ]) {
    assert.equal(rendered(source).replace(/<code[^>]*>/g, '<code>'), expected, source)
  }
})

const anchorCache = new Map()

async function anchors(page) {
  if (!anchorCache.has(page)) {
    const source = await readFile(join(config.srcDir, page), 'utf8')
    const tokens = markdown.parse(source, { relativePath: page })
    anchorCache.set(page, new Set([
      ...tokens.filter((token) => token.type === 'heading_open').map((token) => token.attrGet('id')),
      ...Array.from(source.matchAll(/<a id="([^"]+)"/g), ([, id]) => id),
    ]))
  }
  return anchorCache.get(page)
}

test('both languages have the same pages', () => {
  const pages = (zh) => config.pages
    .filter((page) => page.startsWith('zh/') === zh)
    .map((page) => page.replace(/^zh\//, ''))
    .sort()
  assert.deepEqual(pages(true), pages(false))
})

for (const page of config.pages) {
  test(`${page}: prose renders cleanly and leaves language switching to the site`, async () => {
    const source = await readFile(join(config.srcDir, page), 'utf8')
    const frontmatter = source.match(/^---\r?\n[\s\S]*?\r?\n---(?:\r?\n|$)/)?.[0] ?? ''
    const offset = frontmatter.split('\n').length - 1
    const tokens = markdown.parse(source.slice(frontmatter.length), { relativePath: page })
    const failures = []

    for (const token of tokens) {
      if (token.type !== 'inline') continue
      for (const child of token.children ?? []) {
        // Literal Markdown examples belong in code, not unparsed prose.
        if (child.type === 'text' && /\*\*|__/.test(child.content)) {
          failures.push(`Line ${(token.map?.[0] ?? 0) + offset + 1}: ${child.content}`)
        }
        if (child.type === 'link_open') {
          const href = child.attrGet('href') ?? ''
          if (!href || /^(?:[a-z][a-z\d+.-]*:|\/)/i.test(href)) continue
          const pathname = href.split(/[?#]/, 1)[0]
          const target = pathname ? posix.join(posix.dirname(page), pathname) : page
          const anchor = decodeURIComponent(href.split('#')[1] ?? '')
          if (anchor && config.pages.includes(target) && !(await anchors(target)).has(anchor)) {
            failures.push(`Missing anchor: ${href}`)
          }
          if (config.pages.includes(target) && target.startsWith('zh/') !== page.startsWith('zh/')) {
            failures.push(`Use the site's language switch instead of a prose link to ${target}`)
          }
          try {
            await access(join(config.srcDir, target))
            const lineRange = href.split('#')[1]?.match(/^L(\d+)(?:C\d+)?(?:-L(\d+)(?:C\d+)?)?$/)
            if (lineRange) {
              const linkedSource = await readFile(join(config.srcDir, target), 'utf8')
              const lineCount = linkedSource.split('\n').length - Number(linkedSource.endsWith('\n'))
              const first = Number(lineRange[1])
              const last = Number(lineRange[2] ?? lineRange[1])
              if (first < 1 || last < first || last > lineCount) {
                failures.push(`Source line outside file: ${href}`)
              }
            }
          } catch {
            failures.push(`Missing relative link: ${href}`)
          }
        }
      }
    }

    assert.deepEqual(failures, [], 'Check emphasis, relative links and in-document language links')
  })
}
