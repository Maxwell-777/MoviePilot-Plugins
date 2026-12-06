import path from 'node:path'
import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import federation from '@originjs/vite-plugin-federation'

/**
 * MoviePilot v3 联邦 CSS 隔离过滤器：
 * 移除 Vuetify / MDI 全局样式以及所有 .v-* / .mdi-* 规则，避免污染宿主样式。
 */
function stripHostCssPlugin() {
  return {
    postcssPlugin: 'strip-moviepilot-host-css',
    Once(root) {
      const from = root.source?.input?.file || ''
      if (
        from.includes('node_modules/vuetify') ||
        from.includes('node_modules/@mdi') ||
        from.includes('node_modules\\vuetify') ||
        from.includes('node_modules\\@mdi')
      ) {
        root.removeAll()
        return
      }
      root.walkRules((rule) => {
        if (!rule.selector) return
        if (/(^|[\s>+~,(])\.(v|mdi)-/.test(rule.selector)) {
          rule.remove()
        }
      })
    },
  }
}
stripHostCssPlugin.postcss = true

export default defineConfig({
  plugins: [
    vue(),
    federation({
      name: 'p115batchshare',
      filename: 'remoteEntry.js',
      format: 'esm',
      exposes: {
        './Config': './src/components/Config.vue',
        './Page': './src/components/Page.vue',
      },
      shared: {
        vue: {
          requiredVersion: false,
          generate: false,
        },
        vuetify: {
          requiredVersion: false,
          generate: false,
          singleton: true,
        },
        'vuetify/styles': {
          requiredVersion: false,
          generate: false,
          singleton: true,
        },
      },
    }),
  ],
  css: {
    postcss: {
      plugins: [stripHostCssPlugin()],
    },
  },
  build: {
    outDir: path.resolve(__dirname, '../../plugins.v3/p115batchshare/dist'),
    emptyOutDir: true,
    target: 'esnext',
    minify: 'terser',
    cssCodeSplit: true,
  },
})
