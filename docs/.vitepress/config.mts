import { posix } from 'node:path'
import { fileURLToPath } from 'node:url'
import { slug } from 'github-slugger'
import { defineConfig, type DefaultTheme } from 'vitepress'

const repository = 'https://github.com/BigDawnGhost/wenyi'
const base = '/wenyi/'

const han = /\p{Script=Han}/u
const sharedPunctuation = /[“”‘’—…]/ // Also used in English.
const fullWidthPunctuation = /[\u3001-\u303f\uff01-\uff0f\uff1a-\uff20\uff3b-\uff40\uff5b-\uff65]/

// Chinese words are written together; Chinese and Latin ones keep their space, and
// full-width punctuation never has one.
function joinsWithoutSpace(before: string, after: string) {
  const left = before.slice(-1)
  const right = after.slice(0, 1)
  return fullWidthPunctuation.test(left) || fullWidthPunctuation.test(right)
    || (han.test(left) && (han.test(right) || sharedPunctuation.test(right)))
    || (sharedPunctuation.test(left) && han.test(right))
}

// The nearest text on one side of a line break, looking past emphasis and link marks.
function visibleText(tokens: { content: string }[], index: number, step: 1 | -1) {
  do index += step
  while (tokens[index] && !tokens[index].content)
  return tokens[index]?.content ?? ''
}

function navigation(locale: 'en' | 'zh') {
  const zh = locale === 'zh'
  const prefix = zh ? '/zh' : ''
  const guide = `${prefix}/guide/`
  const reference = `${prefix}/reference/`
  const sdk = `${prefix}/sdk/`
  const development = `${prefix}/development/`

  // Guides and settings serve one reader: someone who translates with an application.
  const application: DefaultTheme.SidebarItem[] = [
    {
      text: zh ? '开始使用' : 'Getting started',
      items: [
        { text: zh ? '概览' : 'Overview', link: guide },
        { text: zh ? 'Desktop 指南' : 'Desktop guide', link: `${guide}desktop` },
        { text: zh ? 'Desktop 数据与恢复' : 'Desktop data & recovery', link: `${guide}desktop-data` },
        { text: zh ? 'Web 部署' : 'Web deployment', link: `${guide}web` },
        { text: zh ? 'CLI 指南' : 'CLI guide', link: `${guide}cli` },
      ],
    },
    {
      text: zh ? '翻译与校阅' : 'Translation & review',
      items: [
        { text: zh ? '工作台' : 'Workspace', link: `${guide}workspace` },
        { text: zh ? '翻译流程' : 'Translation pipeline', link: `${guide}pipeline` },
      ],
    },
    {
      text: zh ? '设置与格式' : 'Settings & formats',
      items: [
        { text: zh ? '配置项' : 'Configuration', link: `${reference}configuration` },
        { text: zh ? 'CLI 参考' : 'CLI reference', link: `${reference}cli` },
        { text: zh ? '格式与导出' : 'Formats and exports', link: `${reference}formats` },
      ],
    },
  ]
  const start = `${sdk}getting-started/`
  const manual = `${sdk}manual/`
  const api = `${sdk}reference/`

  return {
    nav: [
      { text: zh ? '应用' : 'Applications', link: guide, activeMatch: `^${prefix}/(guide|reference)/` },
      { text: 'Python SDK', link: sdk, activeMatch: `^${sdk}` },
      { text: zh ? '参与开发' : 'Development', link: development, activeMatch: `^${development}` },
    ],
    sidebar: {
      [guide]: application,
      [reference]: application,
      [sdk]: [
        { text: zh ? '概览' : 'Overview', link: sdk },
        {
          text: zh ? '入门' : 'Getting started',
          items: [
            { text: zh ? '核心概念' : 'Key concepts', link: `${start}key-concepts` },
            { text: zh ? '安装与准备' : 'Set up', link: `${start}setup` },
            { text: zh ? '第一个翻译器' : 'Your first translator', link: `${start}first-translator` },
            { text: zh ? '保存进度' : 'Save your progress', link: `${start}save-progress` },
            { text: zh ? '保持译名一致' : 'Keep names consistent', link: `${start}consistent-names` },
            { text: zh ? '变量与斜体' : 'Variables and italics', link: `${start}rich-text` },
            { text: zh ? '第一本书' : 'Your first book', link: `${start}first-book` },
          ],
        },
        {
          text: zh ? '手册' : 'Manual',
          items: [
            { text: zh ? '选择模型' : 'Choose models', link: `${manual}models` },
            { text: zh ? '提示词与上下文' : 'Prompts and context', link: `${manual}prompts` },
            { text: zh ? '编写格式' : 'Write a format', link: `${manual}formats` },
            { text: zh ? '编辑内容' : 'Edit content', link: `${manual}editing` },
            { text: zh ? 'PDF 文件' : 'PDF files', link: `${manual}pdf` },
            { text: zh ? '项目与步骤' : 'Projects and steps', link: `${manual}projects` },
            { text: zh ? '术语表' : 'Glossaries', link: `${manual}glossary` },
            { text: zh ? '日文：读音与称呼' : 'Japanese: readings and address', link: `${manual}japanese` },
            { text: zh ? '润色、审校与修订' : 'Polish, review and correct', link: `${manual}review` },
            { text: zh ? '同时翻译几个批次' : 'Several batches at once', link: `${manual}concurrency` },
            { text: zh ? '改造内置流程' : 'Change the built-in workflow', link: `${manual}built-in-workflow` },
            { text: zh ? '编写自己的流程' : 'Write your own workflow', link: `${manual}own-workflow` },
          ],
        },
        {
          text: zh ? '参考' : 'Reference',
          items: [
            { text: zh ? '全部名称' : 'All names', link: api },
            { text: zh ? '引擎' : 'Engine', link: `${api}engine` },
            { text: zh ? '模型' : 'Models', link: `${api}models` },
            { text: zh ? '项目' : 'Project', link: `${api}project` },
            { text: zh ? '文本与单元' : 'Text and units', link: `${api}text` },
            { text: zh ? '术语' : 'Glossary', link: `${api}glossary` },
            { text: zh ? '读写文件' : 'Reading and writing', link: `${api}documents` },
            { text: zh ? '编辑与版本' : 'Editing and revisions', link: `${api}editing` },
            { text: zh ? '内置流程' : 'Built-in workflow', link: `${api}workflow` },
            { text: zh ? '错误' : 'Errors', link: `${api}errors` },
            { text: zh ? '步骤（进阶）' : 'Steps (advanced)', link: `${api}steps` },
          ],
        },
      ],
      [development]: [
        {
          text: zh ? '架构与契约' : 'Architecture & contracts',
          items: [
            { text: zh ? '开发入口' : 'Overview', link: development },
            { text: zh ? '架构与模块边界' : 'Architecture', link: `${development}architecture` },
            { text: zh ? '版本化工作副本' : 'Versioned workspaces', link: `${development}versioned-workspaces` },
            { text: zh ? '流程开发契约' : 'Pipeline contracts', link: `${development}pipeline` },
          ],
        },
        {
          text: zh ? '平台与界面' : 'Platforms & UI',
          items: [
            { text: zh ? 'Web 开发' : 'Web development', link: `${development}web` },
            { text: zh ? 'Desktop 开发' : 'Desktop development', link: `${development}desktop` },
            { text: zh ? '前端规范' : 'Frontend conventions', link: `${development}frontend` },
            { text: zh ? '设计令牌' : 'Design tokens', link: `${development}design-tokens` },
          ],
        },
        {
          text: zh ? '发布与贡献' : 'Releases & contributing',
          items: [
            { text: zh ? '桌面发布' : 'Desktop releases', link: `${development}releasing` },
            { text: zh ? 'Python 包发布' : 'Python package publishing', link: `${development}publishing` },
            {
              text: zh ? '贡献指南' : 'Contributing',
              link: `${repository}/blob/main/${zh ? 'docs/zh/' : ''}CONTRIBUTING.md`,
            },
          ],
        },
      ],
    },
  } satisfies Pick<DefaultTheme.Config, 'nav' | 'sidebar'>
}

export default defineConfig({
  title: 'Wenyi',
  description: 'Bringing literature into your language.',
  base,
  head: [
    ['link', { rel: 'icon', type: 'image/png', href: `${base}wenyi-emblem.png` }],
  ],
  // Application development URLs are examples, not documentation pages.
  ignoreDeadLinks: [/^https?:\/\/localhost(?::\d+)?(?:\/|$)/],
  srcExclude: ['**/README.md', '**/CONTRIBUTING.md'],
  vite: {
    publicDir: fileURLToPath(new URL('../images', import.meta.url)),
  },
  markdown: {
    // Preserve the GitHub heading anchors used by the existing guides.
    anchor: { slugify: slug },
    config(md) {
      // Browsers show a line break in the source as a space, which Chinese text does not have.
      md.renderer.rules.softbreak = (tokens, index) => (
        joinsWithoutSpace(visibleText(tokens, index, -1), visibleText(tokens, index, 1)) ? '' : '\n'
      )
      const renderLink = md.renderer.rules.link_open!
      md.renderer.rules.link_open = (tokens, index, options, env, renderer) => {
        const token = tokens[index]
        const href = token.attrGet('href')
        if (href && !/^(?:[a-z][a-z\d+.-]*:|[/#])/i.test(href)) {
          const pathname = href.split(/[?#]/, 1)[0]
          const target = posix.join(posix.dirname(env.relativePath), pathname)
          // Keep repository-only links working without changing the Markdown sources.
          if (
            target.startsWith('../') ||
            /(^|\/)(README|CONTRIBUTING)\.md$/.test(target)
          ) {
            token.attrSet(
              'href',
              `${repository}/blob/main/${posix.join('docs', target)}${href.slice(pathname.length)}`,
            )
          }
        }
        return renderLink(tokens, index, options, env, renderer)
      }
    },
  },
  themeConfig: {
    logo: '/wenyi-emblem.png',
    socialLinks: [{ icon: 'github', link: repository, ariaLabel: 'Wenyi · GitHub' }],
    search: {
      provider: 'local',
      options: {
        miniSearch: {
          options: {
            // Use the same word boundaries when indexing and searching Chinese or English.
            tokenize: (text) =>
              Array.from(new Intl.Segmenter('zh', { granularity: 'word' }).segment(text))
                .filter((part) => part.isWordLike)
                .map((part) => part.segment),
          },
        },
        locales: {
          zh: {
            translations: {
              button: { buttonText: '搜索文档', buttonAriaLabel: '搜索文档' },
              modal: {
                noResultsText: '没有找到相关结果',
                resetButtonTitle: '清除搜索',
                footer: { selectText: '选择', navigateText: '切换', closeText: '关闭' },
              },
            },
          },
        },
      },
    },
  },
  locales: {
    root: {
      label: 'English',
      lang: 'en',
      themeConfig: navigation('en'),
    },
    zh: {
      label: '简体中文',
      lang: 'zh-Hans',
      title: '文译',
      description: '将被语言阻隔的作品，带到读者的语言中。',
      themeConfig: {
        ...navigation('zh'),
        outline: { label: '本页目录' },
        docFooter: { prev: '上一页', next: '下一页' },
        sidebarMenuLabel: '目录',
        returnToTopLabel: '回到顶部',
        darkModeSwitchLabel: '外观',
        langMenuLabel: '切换语言',
      },
    },
  },
})
