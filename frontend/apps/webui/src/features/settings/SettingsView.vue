<script setup lang="ts">
import { AlertCircle, Eye, EyeOff, KeyRound, LogOut } from 'lucide-vue-next'
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'
import { LButton, LInput, LStatusBadge } from '@lunia/ui'
import { isMockMode } from '@/config/runtimeMode'
import { useAuthStore } from '@/stores/authStore'
import { useRuntimeStore } from '@/stores/runtimeStore'
import { useSystemStore } from '@/stores/systemStore'
import { useWorkspaceStore } from '@/stores/workspaceStore'

const router = useRouter()
const auth = useAuthStore()
const system = useSystemStore()
const runtime = useRuntimeStore()
const workspace = useWorkspaceStore()

const currentPassword = ref('')
const newPassword = ref('')
const confirmPassword = ref('')
const showCurrent = ref(false)
const showNew = ref(false)
const showConfirm = ref(false)

const formError = ref<string | null>(null)
const fieldError = ref<{ field: 'currentPassword' | 'newPassword' | 'confirmPassword'; message: string } | null>(null)

function clearErrors() {
  formError.value = null
  fieldError.value = null
}

function wipePasswordInputs() {
  currentPassword.value = ''
  newPassword.value = ''
  confirmPassword.value = ''
  showCurrent.value = false
  showNew.value = false
  showConfirm.value = false
}

const canChangePassword = computed(() => isMockMode || (system.isConnected && system.capabilities.auth))

const capabilityRows = computed(() => [
  { key: 'auth', label: '管理认证与会话', ready: system.capabilities.auth },
  { key: 'runtime_status', label: '角色运行状态', ready: system.capabilities.runtime_status },
  { key: 'runtime_control', label: '角色启停与重启控制', ready: system.capabilities.runtime_control },
  { key: 'config_read', label: '配置读取与校验', ready: system.capabilities.config_read },
  { key: 'config_write', label: '配置原子保存', ready: system.capabilities.config_write },
  { key: 'secrets', label: '本机密钥管理', ready: system.capabilities.secrets },
  { key: 'provider_test', label: '服务商连通探测', ready: system.capabilities.provider_test },
  { key: 'prompts', label: '四文件提示词读写', ready: system.capabilities.prompts },
  { key: 'logs', label: '实时运行日志流', ready: system.capabilities.logs },
  { key: 'turn_trace', label: '调用轮次追踪', ready: system.capabilities.turn_trace },
])

async function onChangePassword() {
  clearErrors()
  if (!currentPassword.value) {
    fieldError.value = { field: 'currentPassword', message: '请输入当前管理密码' }
    return
  }
  if (!newPassword.value) {
    fieldError.value = { field: 'newPassword', message: '请输入新管理密码' }
    return
  }
  if (newPassword.value.length < 8) {
    fieldError.value = { field: 'newPassword', message: '新密码长度至少为 8 位' }
    return
  }
  if (newPassword.value !== confirmPassword.value) {
    fieldError.value = { field: 'confirmPassword', message: '两次输入的新密码不一致' }
    return
  }

  const res = await auth.changePassword({
    currentPassword: currentPassword.value,
    newPassword: newPassword.value,
  })

  if (!res.ok) {
    if (res.field === 'currentPassword' || res.field === 'newPassword') {
      fieldError.value = { field: res.field, message: res.message ?? '修改失败' }
    } else {
      formError.value = res.message ?? '修改管理密码失败'
    }
    return
  }

  wipePasswordInputs()
  runtime.reset()
  workspace.resetSessionState()
  void router.replace('/login')
}

async function onLogout() {
  wipePasswordInputs()
  await auth.logout()
  runtime.reset()
  workspace.resetSessionState()
  void router.replace('/login')
}
</script>

<template>
  <div class="flex h-full min-h-0 flex-col bg-[var(--surface-panel)]">
    <div class="flex shrink-0 items-center justify-between gap-4 border-b border-[var(--border-subtle)] px-8 py-5">
      <div class="flex items-baseline gap-3">
        <h1 class="lunia-title lunia-heading-tactile text-[length:var(--font-size-h1)] leading-[var(--leading-tight)] text-[var(--text-primary)]">
          管理设置
        </h1>
        <span class="lunia-ink-tactile font-mono text-[length:var(--font-size-sm)] text-[var(--text-muted)]">
          {{ isMockMode ? '开发模拟模式' : '同源管理服务' }}
        </span>
      </div>
    </div>

    <div class="min-h-0 flex-1 overflow-auto px-8 py-6">
      <div class="max-w-[600px] divide-y divide-[var(--border-subtle)]">
        <!-- 1. Change Admin Password -->
        <section class="pb-7">
          <div class="flex items-center gap-2">
            <KeyRound class="h-4 w-4 text-[var(--text-muted)]" :stroke-width="1.8" />
            <h2 class="lunia-title text-[length:var(--font-size-h2)] text-[var(--text-primary)]">
              修改管理密码
            </h2>
          </div>
          <p class="mt-1.5 text-[length:var(--font-size-sm)] text-[var(--text-muted)]">
            修改成功后将撤销所有已登录会话，需使用新密码重新登录。
          </p>

          <div
            v-if="formError"
            role="alert"
            class="mt-4 flex items-start gap-2 rounded-[var(--radius-ctrl)] border border-[var(--status-danger-border)] bg-[var(--status-danger-bg)] px-3.5 py-2.5 text-[length:var(--font-size-sm)] text-[var(--status-danger)]"
          >
            <AlertCircle class="mt-0.5 h-4 w-4 shrink-0" />
            <span>{{ formError }}</span>
          </div>

          <form class="mt-5 space-y-4" novalidate @submit.prevent="onChangePassword">
            <label class="lunia-field block space-y-1.5">
              <span class="block text-[length:var(--font-size-ui)] text-[var(--text-secondary)]">当前密码</span>
              <div class="relative">
                <LInput
                  v-model="currentPassword"
                  :type="showCurrent ? 'text' : 'password'"
                  size="md"
                  mono
                  autocomplete="current-password"
                  placeholder="请输入当前管理密码"
                  :disabled="!canChangePassword || auth.changingPassword"
                  :invalid="fieldError?.field === 'currentPassword'"
                  class="!pr-10"
                  @input="clearErrors"
                />
                <button
                  type="button"
                  :aria-label="showCurrent ? '隐藏当前密码' : '显示当前密码'"
                  class="lunia-press absolute top-1/2 right-1.5 flex h-7 w-7 -translate-y-1/2 items-center justify-center rounded-[var(--radius-xs)] text-[var(--text-muted)] hover:bg-[var(--surface-recess)] hover:text-[var(--text-primary)]"
                  @click="showCurrent = !showCurrent"
                >
                  <EyeOff v-if="showCurrent" class="h-4 w-4" :stroke-width="1.8" />
                  <Eye v-else class="h-4 w-4" :stroke-width="1.8" />
                </button>
              </div>
              <p v-if="fieldError?.field === 'currentPassword'" class="text-[length:var(--font-size-sm)] text-[var(--status-danger)]">
                {{ fieldError.message }}
              </p>
            </label>

            <div class="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <label class="lunia-field block space-y-1.5">
                <span class="block text-[length:var(--font-size-ui)] text-[var(--text-secondary)]">新密码</span>
                <div class="relative">
                  <LInput
                    v-model="newPassword"
                    :type="showNew ? 'text' : 'password'"
                    size="md"
                    mono
                    autocomplete="new-password"
                    placeholder="至少 8 位"
                    :disabled="!canChangePassword || auth.changingPassword"
                    :invalid="fieldError?.field === 'newPassword'"
                    class="!pr-10"
                    @input="clearErrors"
                  />
                  <button
                    type="button"
                    :aria-label="showNew ? '隐藏新密码' : '显示新密码'"
                    class="lunia-press absolute top-1/2 right-1.5 flex h-7 w-7 -translate-y-1/2 items-center justify-center rounded-[var(--radius-xs)] text-[var(--text-muted)] hover:bg-[var(--surface-recess)] hover:text-[var(--text-primary)]"
                    @click="showNew = !showNew"
                  >
                    <EyeOff v-if="showNew" class="h-4 w-4" :stroke-width="1.8" />
                    <Eye v-else class="h-4 w-4" :stroke-width="1.8" />
                  </button>
                </div>
                <p v-if="fieldError?.field === 'newPassword'" class="text-[length:var(--font-size-sm)] text-[var(--status-danger)]">
                  {{ fieldError.message }}
                </p>
              </label>

              <label class="lunia-field block space-y-1.5">
                <span class="block text-[length:var(--font-size-ui)] text-[var(--text-secondary)]">确认新密码</span>
                <div class="relative">
                  <LInput
                    v-model="confirmPassword"
                    :type="showConfirm ? 'text' : 'password'"
                    size="md"
                    mono
                    autocomplete="new-password"
                    placeholder="再次输入新密码"
                    :disabled="!canChangePassword || auth.changingPassword"
                    :invalid="fieldError?.field === 'confirmPassword'"
                    class="!pr-10"
                    @input="clearErrors"
                  />
                  <button
                    type="button"
                    :aria-label="showConfirm ? '隐藏确认密码' : '显示确认密码'"
                    class="lunia-press absolute top-1/2 right-1.5 flex h-7 w-7 -translate-y-1/2 items-center justify-center rounded-[var(--radius-xs)] text-[var(--text-muted)] hover:bg-[var(--surface-recess)] hover:text-[var(--text-primary)]"
                    @click="showConfirm = !showConfirm"
                  >
                    <EyeOff v-if="showConfirm" class="h-4 w-4" :stroke-width="1.8" />
                    <Eye v-else class="h-4 w-4" :stroke-width="1.8" />
                  </button>
                </div>
                <p v-if="fieldError?.field === 'confirmPassword'" class="text-[length:var(--font-size-sm)] text-[var(--status-danger)]">
                  {{ fieldError.message }}
                </p>
              </label>
            </div>

            <div class="flex flex-wrap items-center justify-between gap-3 pt-1">
              <span class="text-[length:var(--font-size-sm)] text-[var(--text-muted)]">
                忘记密码可执行
                <code class="rounded-[var(--radius-xs)] bg-[var(--surface-muted)] px-1.5 py-0.5 font-mono text-[length:var(--font-size-micro)] text-[var(--text-secondary)]">
                  lunia reset-password
                </code>
                （自定义 Home 需指定相同工作空间）
              </span>
              <LButton
                type="submit"
                variant="primary"
                size="sm"
                :loading="auth.changingPassword"
                :disabled="!canChangePassword"
              >
                更新密码
              </LButton>
            </div>
          </form>
        </section>

        <!-- 2. Management Service & Capabilities (Real M0) -->
        <section class="py-7">
          <div>
            <h2 class="lunia-title text-[length:var(--font-size-h2)] text-[var(--text-primary)]">
              管理服务与接口状态
            </h2>
            <p class="mt-1 text-[length:var(--font-size-sm)] text-[var(--text-muted)]">
              <span v-if="system.managementStatus === 'connected'">
                已连接管理服务<span v-if="system.lastCheckedAt"> · 最近探测 {{ system.lastCheckedAt }}</span>
              </span>
              <span v-else-if="system.managementStatus === 'checking'">正在探测管理服务…</span>
              <span v-else class="text-[var(--status-danger)]">
                {{ system.managementError || '管理服务离线' }}
              </span>
            </p>
          </div>

          <div class="mt-4 divide-y divide-[var(--border-subtle)] border-t border-[var(--border-subtle)]">
            <div
              v-for="item in capabilityRows"
              :key="item.key"
              class="flex items-center justify-between gap-3 py-2.5 text-[length:var(--font-size-ui)]"
            >
              <span class="text-[var(--text-secondary)]">{{ item.label }}</span>
              <LStatusBadge :tone="item.ready ? 'accent' : 'neutral'" size="xs">
                {{ item.ready ? '已就绪' : '待开放' }}
              </LStatusBadge>
            </div>
          </div>
        </section>

        <!-- 3. Current Session -->
        <section class="pt-7">
          <div class="flex items-center justify-between gap-4">
            <div>
              <h2 class="lunia-title text-[length:var(--font-size-h2)] text-[var(--text-primary)]">
                当前会话
              </h2>
              <p class="mt-1 text-[length:var(--font-size-sm)] text-[var(--text-muted)]">
                退出后将立即清除浏览器同源会话 Cookie 并返回登录页。
              </p>
            </div>

            <LButton variant="secondary" size="sm" @click="onLogout">
              <LogOut class="h-3.5 w-3.5" />
              <span>退出登录</span>
            </LButton>
          </div>
        </section>
      </div>
    </div>
  </div>
</template>
