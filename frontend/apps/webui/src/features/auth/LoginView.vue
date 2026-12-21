<script setup lang="ts">
import { AlertCircle, ArrowRight, ChevronDown, Eye, EyeOff, RefreshCw } from 'lucide-vue-next'
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { LButton, LFloatingPanel, LInput } from '@lunia/ui'
import { isMockMode } from '@/config/runtimeMode'
import { MOCK_AUTH_DEFAULTS } from '@/mocks/authData'
import { useAuthStore } from '@/stores/authStore'
import { useSystemStore } from '@/stores/systemStore'

const router = useRouter()
const route = useRoute()
const auth = useAuthStore()
const system = useSystemStore()

const password = ref('')
const showPassword = ref(false)
const remember = ref(false)
const helpOpen = ref(false)

const formError = ref<string | null>(null)
const passwordError = ref<string | null>(null)

const isServiceUnreachable = computed(
  () => !isMockMode && system.managementStatus === 'unreachable',
)

function clearErrors() {
  formError.value = null
  passwordError.value = null
}

function resolveSafeRedirect(): string {
  const raw = Array.isArray(route.query.redirect) ? route.query.redirect[0] : route.query.redirect
  if (typeof raw !== 'string' || !raw.startsWith('/') || raw.startsWith('//') || raw === '/login') {
    return '/prompts'
  }
  if (!isMockMode && (raw.startsWith('/plugins') || raw.startsWith('/studio'))) {
    return '/prompts'
  }
  return raw
}

function fillDevPassword() {
  if (!isMockMode) return
  clearErrors()
  password.value = MOCK_AUTH_DEFAULTS.validPassword
}

async function retryManagementCheck() {
  clearErrors()
  const ok = await system.probe()
  if (ok && system.capabilities.auth) {
    const authed = await auth.restoreSession(true)
    if (authed) {
      void router.replace(resolveSafeRedirect())
    }
  }
}

async function onSubmit() {
  clearErrors()
  if (isServiceUnreachable.value) {
    formError.value = system.managementError ?? '无法连接管理服务，请确认后端已启动'
    return
  }

  const res = await auth.login({
    password: password.value,
    remember: remember.value,
  })

  if (!res.ok) {
    if (res.field === 'password') {
      passwordError.value = res.message ?? '管理密码错误'
    } else {
      formError.value = res.message ?? '登录验证失败'
    }
    return
  }

  // Immediately wipe plaintext password from component memory on success
  password.value = ''
  showPassword.value = false
  void router.replace(resolveSafeRedirect())
}

onMounted(() => {
  if (!isMockMode && !system.initialized) {
    void system.probe()
  }
})
</script>

<template>
  <div class="lunia-dot-bg flex min-h-screen w-screen items-center justify-center px-5 py-10 text-[var(--text-primary)]">
    <LFloatingPanel as="main" class="w-full max-w-[384px] p-7">
      <div class="flex items-center justify-between">
        <h1 class="lunia-title text-[24px] leading-none tracking-[-0.02em] text-[var(--accent-primary)]">
          Lunia
        </h1>
      </div>

      <div
        v-if="isServiceUnreachable"
        role="alert"
        class="mt-5 space-y-2.5 rounded-[var(--radius-ctrl)] border border-[var(--status-danger-border)] bg-[var(--status-danger-bg)] px-3.5 py-3 text-[length:var(--font-size-sm)] text-[var(--status-danger)]"
      >
        <div class="flex items-start gap-2">
          <AlertCircle class="mt-0.5 h-4 w-4 shrink-0" />
          <span>{{ system.managementError || '无法连接管理服务，请确认后端已启动。' }}</span>
        </div>
        <LButton
          variant="secondary"
          size="sm"
          :loading="system.checking"
          @click="retryManagementCheck"
        >
          <RefreshCw v-if="!system.checking" class="h-3.5 w-3.5" />
          <span>重试连接</span>
        </LButton>
      </div>

      <div
        v-else-if="formError"
        role="alert"
        class="mt-5 flex items-start gap-2 rounded-[var(--radius-ctrl)] border border-[var(--status-danger-border)] bg-[var(--status-danger-bg)] px-3.5 py-2.5 text-[length:var(--font-size-sm)] text-[var(--status-danger)]"
      >
        <AlertCircle class="mt-0.5 h-4 w-4 shrink-0" />
        <span>{{ formError }}</span>
      </div>

      <form class="mt-6 space-y-4" novalidate @submit.prevent="onSubmit">
        <label class="lunia-field block space-y-2">
          <span class="block text-[length:var(--font-size-body)] font-normal text-[var(--text-secondary)]">
            管理密码
          </span>
          <div class="relative">
            <LInput
              v-model="password"
              :type="showPassword ? 'text' : 'password'"
              mono
              autocomplete="current-password"
              placeholder="请输入管理密码"
              :invalid="Boolean(passwordError)"
              :disabled="isServiceUnreachable || auth.submitting"
              class="!pr-10"
              @input="clearErrors"
            />
            <button
              type="button"
              :aria-label="showPassword ? '隐藏管理密码' : '显示管理密码'"
              :aria-pressed="showPassword"
              class="lunia-press absolute top-1/2 right-1.5 flex h-7 w-7 -translate-y-1/2 items-center justify-center rounded-[var(--radius-xs)] text-[var(--text-muted)] hover:bg-[var(--surface-recess)] hover:text-[var(--text-primary)]"
              @click="showPassword = !showPassword"
            >
              <EyeOff v-if="showPassword" class="h-4 w-4" :stroke-width="1.8" />
              <Eye v-else class="h-4 w-4" :stroke-width="1.8" />
            </button>
          </div>
          <p v-if="passwordError" class="text-[length:var(--font-size-sm)] text-[var(--status-danger)]">
            {{ passwordError }}
          </p>
        </label>

        <div class="flex items-center justify-between pt-0.5 text-[length:var(--font-size-sm)]">
          <label class="inline-flex cursor-pointer items-center gap-2 text-[var(--text-secondary)] select-none">
            <input
              v-model="remember"
              type="checkbox"
              :disabled="isServiceUnreachable || auth.submitting"
              class="h-4 w-4 rounded-[var(--radius-xs)] accent-[var(--accent-primary)]"
            />
            <span>保持登录</span>
          </label>

          <button
            v-if="isMockMode"
            type="button"
            class="lunia-ink-tactile text-[length:var(--font-size-sm)] font-medium text-[var(--text-muted)] hover:text-[var(--accent-primary)]"
            @click="fillDevPassword"
          >
            填入开发密码
          </button>
        </div>

        <LButton
          type="submit"
          variant="primary"
          size="lg"
          :loading="auth.submitting"
          :disabled="isServiceUnreachable"
          class="w-full"
        >
          <span>{{ auth.submitting ? '登录中…' : '登录' }}</span>
          <ArrowRight v-if="!auth.submitting" class="h-4 w-4" />
        </LButton>
      </form>

      <div class="mt-5 border-t border-[var(--border-subtle)] pt-4">
        <button
          type="button"
          :aria-expanded="helpOpen"
          class="flex w-full items-center justify-between text-left text-[length:var(--font-size-sm)] text-[var(--text-muted)] transition-colors hover:text-[var(--text-primary)]"
          @click="helpOpen = !helpOpen"
        >
          <span>首次获取密码或忘记密码</span>
          <ChevronDown
            class="h-3.5 w-3.5 shrink-0 transition-transform duration-150"
            :class="helpOpen ? 'rotate-180' : ''"
          />
        </button>

        <div
          v-if="helpOpen"
          class="mt-3 space-y-2 text-[length:var(--font-size-sm)] leading-[var(--leading-body)] text-[var(--text-secondary)]"
        >
          <p>首次启动服务时，随机管理密码仅在终端输出一次。</p>
          <p>
            忘记密码可在终端执行
            <code class="whitespace-nowrap rounded-[var(--radius-xs)] bg-[var(--surface-muted)] px-1.5 py-0.5 font-mono text-[length:var(--font-size-micro)] text-[var(--text-primary)]">
              lunia reset-password
            </code>
            重置。
          </p>
          <p class="text-[var(--text-muted)]">
            若使用自定义 Home（<code class="font-mono text-[var(--text-secondary)]">--home</code> 或
            <code class="font-mono text-[var(--text-secondary)]">LUNIA_HOME</code>），重置密码时请指定相同的工作空间。
          </p>
        </div>
      </div>
    </LFloatingPanel>
  </div>
</template>
