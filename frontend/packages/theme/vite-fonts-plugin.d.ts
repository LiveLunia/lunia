import type { Plugin } from 'vite'

export interface LuniaFontsPluginOptions {
  emit?: boolean
}

export declare function luniaFontsPlugin(options?: LuniaFontsPluginOptions): Plugin
