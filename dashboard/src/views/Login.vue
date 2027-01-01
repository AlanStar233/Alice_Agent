<template>
  <v-main class="login-page">
    <v-container class="fill-height" fluid>
      <v-row justify="center" align="center">
        <v-col cols="12" sm="9" md="6" lg="4">
          <v-card class="login-card pa-8" variant="outlined">
            <div class="login-brand">
              <div class="login-logo">
                <img src="/favicon-256.png" alt="Alice Agent" class="login-logo-img" />
              </div>
              <div>
                <h1 class="login-title">Alice Agent</h1>
                <div class="login-subtitle">
                  {{ auth.initialized ? '登录管理控制台' : '首次使用，请设置管理员密码' }}
                </div>
              </div>
            </div>

            <v-alert v-if="error" type="error" variant="tonal" density="compact" class="mb-4">
              {{ error }}
            </v-alert>

            <v-form @submit.prevent="submit">
              <v-text-field
                v-if="auth.initialized"
                v-model="username"
                label="用户名"
                prepend-inner-icon="mdi-account-outline"
                class="mb-2"
                autocomplete="off"
              />
              <v-text-field
                v-model="password"
                type="password"
                label="密码"
                prepend-inner-icon="mdi-lock-outline"
                class="mb-2"
                autocomplete="off"
                @keyup.enter="submit"
              />
              <v-text-field
                v-if="!auth.initialized"
                v-model="confirmPassword"
                type="password"
                label="确认密码"
                prepend-inner-icon="mdi-lock-check-outline"
                class="mb-2"
                autocomplete="off"
                @keyup.enter="submit"
              />
              <v-btn
                color="primary"
                block
                size="large"
                class="mt-4 login-submit"
                :loading="loading"
                type="submit"
              >
                {{ auth.initialized ? '登录' : '设置密码并进入' }}
              </v-btn>
            </v-form>

            <div class="login-footer">多 Adapter · 低延迟流式 Agent · Schema 驱动配置</div>
          </v-card>
        </v-col>
      </v-row>
    </v-container>
  </v-main>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'

const auth = useAuthStore()
const router = useRouter()
const route = useRoute()

const username = ref('admin')
const password = ref('')
const confirmPassword = ref('')
const loading = ref(false)
const error = ref('')

onMounted(async () => {
  try {
    await auth.fetchStatus()
    username.value = auth.username
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  }
})

async function submit() {
  error.value = ''
  if (!password.value) {
    error.value = '请输入密码'
    return
  }
  if (!auth.initialized) {
    if (password.value.length < 6) {
      error.value = '密码至少 6 位'
      return
    }
    if (password.value !== confirmPassword.value) {
      error.value = '两次输入的密码不一致'
      return
    }
  }
  loading.value = true
  try {
    if (auth.initialized) {
      await auth.login(username.value, password.value)
    } else {
      await auth.setup(password.value)
    }
    const redirect = typeof route.query.redirect === 'string' ? route.query.redirect : '/overview'
    router.push(redirect)
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  } finally {
    loading.value = false
  }
}
</script>

<style scoped>
.login-page {
  min-height: 100vh;
  background: rgb(var(--v-theme-containerBg));
}
.login-card {
  border-radius: var(--alice-radius-dialog) !important;
  border-color: var(--alice-border) !important;
  background: rgb(var(--v-theme-surface));
  box-shadow: 0 12px 40px rgba(15, 23, 42, 0.06) !important;
}
.login-brand {
  display: flex;
  align-items: center;
  gap: 14px;
  margin-bottom: 28px;
}
.login-logo {
  display: grid;
  place-items: center;
  width: 48px;
  height: 48px;
  border-radius: 14px;
  background: transparent;
  overflow: hidden;
  box-shadow: 0 6px 18px rgba(55, 210, 230, 0.26);
  flex-shrink: 0;
}
.login-logo-img {
  display: block;
  width: 100%;
  height: 100%;
  border-radius: inherit;
}
.login-title {
  margin: 0;
  font-size: 1.5rem;
  font-weight: 700;
  letter-spacing: -0.02em;
  color: rgb(var(--v-theme-on-surface));
}
.login-subtitle {
  margin-top: 2px;
  color: var(--alice-muted);
  font-size: 0.85rem;
}
.login-submit {
  border-radius: var(--alice-radius-control) !important;
  font-weight: 600;
}
.login-footer {
  margin-top: 24px;
  padding-top: 16px;
  border-top: 1px solid var(--alice-border);
  color: var(--alice-subtle);
  font-size: 12px;
  text-align: center;
}
</style>
