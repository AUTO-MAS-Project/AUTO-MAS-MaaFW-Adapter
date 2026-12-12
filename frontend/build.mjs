import { resolve } from 'node:path'
import { rmSync } from 'node:fs'
import vue from '@vitejs/plugin-vue'
import { build } from 'vite'

const outDir = resolve(import.meta.dirname, '../src/maafw_adapter/ui')

// 清理旧的 HTML 与 assets 产物
for (const legacy of ['script.html', 'user.html', 'assets']) {
  rmSync(resolve(outDir, legacy), { recursive: true, force: true })
}

const globals = {
  vue: '__AUTO_MAS_HOST__.vue',
  'vue-i18n': '__AUTO_MAS_HOST__.vueI18n',
  'ant-design-vue': '__AUTO_MAS_HOST__.antd',
  '@ant-design/icons-vue': '__AUTO_MAS_HOST__.icons',
  '@auto-mas/host': '__AUTO_MAS_HOST__.host',
  '@auto-mas/controls': '__AUTO_MAS_HOST__.controls',
  '@auto-mas/ui': '__AUTO_MAS_HOST__.ui',
  '@auto-mas/blocks': '__AUTO_MAS_HOST__.blocks',
  vuedraggable: '__AUTO_MAS_HOST__.vuedraggable',
  dayjs: '__AUTO_MAS_HOST__.dayjs',
}
const external = Object.keys(globals)

// 对共享 CSS 和 SFC 的 :deep 规则统一加边界。Modal 由 Ant 挂到正文外，使用独立的插件弹窗类。
const panelStyles = {
  name: 'maafw-panel-styles',
  enforce: 'post',
  generateBundle(_, bundle) {
    for (const asset of Object.values(bundle)) {
      if (asset.type !== 'asset' || !asset.fileName.endsWith('.css')) continue
      const css = Buffer.from(asset.source).toString('utf8')
      asset.source = `@scope (.mas-plugin-root[data-plugin-id="maafw_adapter"], .mas-plugin-maafw_adapter){${css}}\n`
    }
  },
}

const entries = [
  { name: 'script', entry: resolve(import.meta.dirname, 'src/entries/script.ts') },
  { name: 'user', entry: resolve(import.meta.dirname, 'src/entries/user.ts') },
]

for (const { name, entry } of entries) {
  await build({
    configFile: false,
    root: import.meta.dirname,
    publicDir: false,
    plugins: [vue(), panelStyles],
    define: {
      'process.env.NODE_ENV': JSON.stringify('production'),
    },
    build: {
      outDir,
      emptyOutDir: false,
      assetsInlineLimit: 0,
      cssCodeSplit: false,
      lib: {
        entry,
        name: '__AUTO_MAS_PLUGIN_MODULE__',
        formats: ['umd'],
        fileName: () => `${name}.js`,
      },
      rolldownOptions: {
        external,
        output: {
          exports: 'default',
          globals,
          assetFileNames: assetInfo =>
            assetInfo.names?.some(file => file.endsWith('.css')) ? `${name}.css` : '[name][extname]',
        },
      },
    },
  })
}
