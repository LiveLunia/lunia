import { parse as parseYaml, YAMLParseError } from 'yaml'
import { cloneDeep, formatShortClock } from '@/lib/utils'
import { INITIAL_PLUGINS } from '@/mocks/pluginsData'
import type { PluginApi } from '@/services/api'
import type { PluginItem } from '@/types/plugin'

class MockPluginService implements PluginApi {
  private delay(ms: number) {
    return new Promise((resolve) => setTimeout(resolve, ms))
  }

  async listPlugins(): Promise<PluginItem[]> {
    await this.delay(45)
    return cloneDeep(INITIAL_PLUGINS)
  }

  async togglePlugin(_id: string, enabled: boolean): Promise<{ ok: boolean; state: PluginItem['state'] }> {
    await this.delay(140)
    return { ok: true, state: enabled ? 'active' : 'disabled' }
  }

  async savePluginConfig(_id: string, configYaml: string): Promise<{ ok: boolean; error?: string }> {
    await this.delay(160)
    try {
      const parsed = parseYaml(configYaml)
      if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
        return { ok: false, error: '插件配置必须为合法 YAML 映射对象' }
      }
      return { ok: true }
    } catch (err) {
      const line = err instanceof YAMLParseError ? err.linePos?.[0]?.line ?? 1 : 1
      const clean = err instanceof YAMLParseError ? err.message.split('\n')[0] : String(err)
      return { ok: false, error: `第 ${line} 行：${clean}` }
    }
  }

  async updatePlugin(_id: string, targetVersion: string) {
    await this.delay(520)
    return {
      ok: true,
      version: targetVersion,
      updatedAt: `今天 ${formatShortClock().slice(0, 5)}`,
    }
  }

  async uninstallPlugin(_id: string) {
    await this.delay(240)
    return { ok: true }
  }

  async reloadRuntime() {
    await this.delay(320)
    return { ok: true, reloadedCount: INITIAL_PLUGINS.filter((p) => p.enabled).length }
  }
}

export const pluginService: PluginApi = new MockPluginService()
